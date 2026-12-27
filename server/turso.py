"""Turso libSQL HTTP pipeline. One connection baton per service transaction."""
import base64
import json
import re
import ssl
from dataclasses import dataclass, field
from http.client import HTTPSConnection

from .postgres import Postgres, Record


def database(env):
    url = env.get("TURSO_DATABASE_URL", "")
    if url or env.get("TURSO_AUTH_TOKEN"):
        if env.get("DATABASE_URL"):
            raise ValueError("Configure only one database")
        return Turso(url, env["TURSO_AUTH_TOKEN"])
    return Postgres(env["DATABASE_URL"])


def bind(value):
    if value is None:
        return {"type": "null"}
    if isinstance(value, int):
        return {"type": "integer", "value": str(int(value))}
    if isinstance(value, str):
        return {"type": "text", "value": value}
    if isinstance(value, (bytes, bytearray, memoryview)):
        return {"type": "blob", "base64": base64.b64encode(value).decode()}
    raise TypeError("Unsupported database parameter")


def unpack(cell):
    kind = cell["type"]
    if kind == "null":
        return None
    if kind == "integer":
        return int(cell["value"])
    if kind == "blob":
        return base64.b64decode(cell["base64"] + "===")
    if kind == "text":
        return cell["value"]
    raise ValueError("Unsupported database value")


@dataclass(frozen=True)
class Turso:
    url: str
    token: str = field(repr=False)

    def __post_init__(self):
        if not re.fullmatch(r"libsql://[a-z0-9-]+(?:[.][a-z0-9-]+)*[.]turso[.]io", self.url):
            raise ValueError("Expected a hosted Turso libsql URL")
        if not self.token or any(c.isspace() for c in self.token):
            raise ValueError("Missing or invalid Turso credentials")

    def connect(self):
        context = ssl.create_default_context()
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        return Connection(HTTPSConnection(self.url.removeprefix("libsql://"),
                                          context=context, timeout=6), self.token)


class Cursor:
    def __init__(self, result):
        names = [col["name"] for col in result["cols"]]
        self.rows = iter(Record(zip(names, map(unpack, row), strict=True))
                         for row in result["rows"])

    def __iter__(self):
        return self.rows

    def fetchone(self):
        return next(self.rows, None)


class Connection:
    def __init__(self, http, token):
        self.http = http
        self.headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
        self.baton = None

    def _send(self, sql, args=(), finish=False):
        requests = [{"type": "execute", "stmt": {"sql": sql, "args": list(map(bind, args))}}]
        if finish:
            requests.append({"type": "close"})
        body = json.dumps({"requests": requests, "baton": self.baton}).encode()
        # Never retry ambiguous writes or forward credentials to redirects.
        self.baton = None
        self.http.request("POST", "/v2/pipeline", body, self.headers)
        response = self.http.getresponse()
        if response.status != 200:
            raise RuntimeError(f"Turso HTTP {response.status}")
        data = json.loads(response.read())
        self.baton = data.get("baton")
        if bool(self.baton) == finish or any(r["type"] != "ok" for r in data["results"]):
            raise RuntimeError("Turso statement or transaction failed")
        return Cursor(data["results"][0]["response"]["result"])

    def __enter__(self):
        self._send("PRAGMA foreign_keys=ON")
        if self.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
            raise RuntimeError("Foreign keys required")
        self.execute("BEGIN IMMEDIATE")
        return self

    def execute(self, sql, args=()):
        if not self.baton:
            raise RuntimeError("No active Turso connection")
        return self._send(sql, args)

    def commit(self):
        if not self.baton:
            raise RuntimeError("Lost Turso transaction")
        self._send("COMMIT", finish=True)

    def __exit__(self, kind, *_):
        if kind is None:
            self.commit()
        elif self.baton:
            self._send("ROLLBACK", finish=True)

    def close(self):
        self.http.close()
