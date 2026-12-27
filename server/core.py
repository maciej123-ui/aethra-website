import json
import logging
import re
import sqlite3
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from fido2.server import Fido2Server, reject_cross_origin
from fido2.webauthn import PublicKeyCredentialRpEntity

from .security import Keys, audit_tag, password_hash, random_id, verify_audit

ROOT = Path(__file__).resolve().parent
LOG = logging.getLogger("aethra.security")
ACCESS = "__Host-aethra"
REFRESH = "__Host-aethra-refresh"
ID = r"[A-Za-z0-9_-]{43}"


class Denied(Exception):
    def __init__(self, status=403, message="Request rejected"):
        self.status, self.message = status, message


def require(condition, status=403, message="Request rejected"):
    if not condition:
        raise Denied(status, message)


def field(data, name, pattern=ID):
    value = data.get(name)
    require(isinstance(value, str) and re.fullmatch(pattern, value), 400, "Invalid " + name)
    return value


def email(data):
    value = field(data, "email", r"[A-Za-z0-9_+.%'-]{1,64}@[A-Za-z0-9.-]{1,189}").lower()
    local, domain = value.split("@")
    require("." in domain and not local.startswith(".") and not local.endswith(".")
            and ".." not in local and all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part)
                                          for part in domain.split(".")), 400, "Invalid email")
    return value


@dataclass(frozen=True)
class Settings:
    database: Path
    origin: str
    keys: Keys
    minimum: int
    admin: str = ""
    max_sessions: int = 1
    cooldown: int = 86400
    releases: Path | None = None

    def __post_init__(self):
        url = urlsplit(self.origin)
        if (url.scheme != "https" or not url.hostname or url.username or url.password
                or self.origin != "https://" + url.netloc or self.minimum < 1
                or not 1 <= self.max_sessions <= 10 or self.cooldown < 1):
            raise ValueError("Invalid security settings")


class Service:
    def __init__(self, settings, mailer, clock=time.time):
        self.config, self.keys, self.mailer, self.clock = settings, settings.keys, mailer, clock
        self.dummy = password_hash(random_id())
        self.fido = Fido2Server(
            PublicKeyCredentialRpEntity(id=urlsplit(settings.origin).hostname, name="Aethra"),
            verify_origin=lambda origin: origin == settings.origin,
            verify_top_origin=reject_cross_origin, timeout=120000,
        )
        with closing(self.connect()) as db:
            db.executescript((ROOT / "schema.sql").read_text())
            verify_audit(db, self.keys)

    def connect(self):
        db = sqlite3.connect(self.config.database, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

    @contextmanager
    def transaction(self, cookies):
        # Serialize check-and-consume, even across simultaneous requests.
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            ctx = Context(self, db, int(self.clock()), cookies)
            try:
                yield ctx
            except Denied:
                # A rejected proof must still burn its nonce. Reuse detection
                # must commit the revocation before returning a denial.
                db.commit()
                raise


class Context:
    def __init__(self, service, db, now, cookies):
        self.service, self.db, self.now, self.cookies = service, db, now, cookies
        self.config, self.keys = service.config, service.keys
        self.mail = None

    def one(self, sql, *args):
        return self.db.execute(sql, args).fetchone()

    def audit(self, event, subject="", target="", alert=False):
        last = self.one("SELECT ordinal,tag FROM audit ORDER BY ordinal DESC LIMIT 1")
        ordinal, previous = (last[0]+1, last[1]) if last else (1, "")
        values = (ordinal, self.now, event, subject, target)
        tag = audit_tag(self.keys, previous, *values)
        self.db.execute("INSERT INTO audit VALUES(?,?,?,?,?,?)", (*values, tag))
        LOG.log(logging.WARNING if alert else logging.INFO, json.dumps({
            "event": event, "subject": subject, "target": target, "at": self.now,
            "ordinal": ordinal, "tag": tag, "alert": alert,
        }))

    def limit(self, name, value, maximum, seconds):
        bucket = self.keys.digest("limit", name + "/" + value)
        row = self.one("SELECT * FROM limits WHERE bucket=?", bucket)
        if not row or row["until"] <= self.now:
            self.db.execute("INSERT OR REPLACE INTO limits VALUES(?,1,?)", (bucket, self.now+seconds))
        elif row["count"] >= maximum:
            if row["count"] == maximum:
                self.audit("rate_limited", bucket, name, alert=True)
                self.db.execute("UPDATE limits SET count=count+1 WHERE bucket=?", (bucket,))
            raise Denied(429, "Too many attempts. Try again later.")
        else:
            self.db.execute("UPDATE limits SET count=count+1 WHERE bucket=?", (bucket,))

    def token_hash(self, raw):
        return self.keys.digest("token", raw)

    def ticket(self, purpose, subject, payload, ttl=300):
        raw = random_id()
        digest = self.token_hash(raw)
        sealed = self.keys.seal(purpose + subject + digest, json.dumps(payload).encode())
        self.db.execute("INSERT INTO tickets VALUES(?,?,?,?,?)",
                        (digest, purpose, subject, sealed, self.now+ttl))
        return raw

    def consume(self, purpose, raw, subject=None):
        digest = self.token_hash(raw)
        row = self.one("DELETE FROM tickets WHERE digest=? AND purpose=? RETURNING *", digest, purpose)
        require(row and row["expires"] > self.now and (subject is None or subject == row["subject"]),
                403, "Invalid or expired code")
        key = purpose + row["subject"] + digest
        return row["subject"], json.loads(self.keys.open(key, row["payload"]))

    def cleanup(self):
        self.db.execute("DELETE FROM tickets WHERE expires<=?", (self.now,))
        self.db.execute("DELETE FROM sessions WHERE expires<=?", (self.now,))
        self.db.execute("DELETE FROM leases WHERE expires<=?", (self.now,))
        self.db.execute("DELETE FROM limits WHERE until<=?", (self.now,))

    def session(self, refresh=False):
        if refresh:
            row = self.one("""SELECT s.*,r.used FROM sessions s JOIN refresh r USING(sid)
                              WHERE r.digest=?""", self.token_hash(self.cookies.get(REFRESH, "")))
            if row and row["used"]:
                self.db.execute("DELETE FROM sessions WHERE sid=?", (row["sid"],))
                self.audit("refresh_reuse", row["uid"], alert=True)
                raise Denied(401, "Session revoked")
        else:
            row = self.one("SELECT * FROM sessions WHERE access=? AND access_until>?",
                           self.token_hash(self.cookies.get(ACCESS, "")), self.now)
        require(row and row["expires"] > self.now, 401, "Sign in again")
        require(bool(row["admin"]) == (row["uid"] == self.config.admin), 401, "Role changed. Sign in again.")
        if row["uid"] == self.config.admin:
            require(row["mfa"] and row["active_at"] + 900 > self.now, 401, "Admin MFA required")
        self.db.execute("UPDATE sessions SET active_at=? WHERE sid=?", (self.now, row["sid"]))
        return row

    def revoke_user(self, uid):
        self.db.execute("DELETE FROM sessions WHERE uid=?", (uid,))
        self.db.execute("DELETE FROM tickets WHERE subject=?", (uid,))
        self.db.execute("DELETE FROM leases WHERE lid IN (SELECT lid FROM licenses WHERE uid=?)", (uid,))
        self.db.execute("DELETE FROM tickets WHERE subject IN (SELECT lid FROM licenses WHERE uid=?)", (uid,))
