import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from starlette.testclient import TestClient

from api import gateway
from deploy.build_static import build
from server.app import HEADERS, create_app
from server.core import Settings
from server.postgres import Postgres
from server.providers import R2, Resend
from server.security import Keys, random_id

ORIGIN = "https://aethra.example"
FORWARDED = {"x-forwarded-proto": "https", "x-vercel-forwarded-for": "192.0.2.1"}
WEB = {**FORWARDED, "Origin": ORIGIN, "X-Aethra": "1"}


class VercelTest(unittest.TestCase):
    def test_static_build(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            build(out)
            self.assertEqual({p.name for p in out.iterdir()}, {
                "account.html", "account.js", "account.css", "site.js", "effects.css",
                "index.html", "inter.ttf", "OFL.txt", "mark.svg", "uk.svg",
            })
            self.assertIn('href="/account"', (out/"index.html").read_text())
            config = json.loads(Path("vercel.json").read_text())
            headers = {h["key"]:h["value"] for h in config["headers"][0]["headers"]}
            self.assertEqual(headers["Content-Security-Policy"], HEADERS["Content-Security-Policy"])
            (out/"unwanted").touch()
            with self.assertRaises(RuntimeError):
                build(out)

    def test_forwarded_requests_and_rewrites(self):
        with tempfile.TemporaryDirectory() as folder:
            mail = []
            settings = Settings(Path(folder)/"db", ORIGIN, Keys(os.urandom(32), os.urandom(32)), 1)
            app = create_app(settings, lambda *args: mail.append(args), vercel=True)
            with patch.object(gateway, "runtime", return_value=app), TestClient(
                    gateway.app, base_url="http://aethra.example") as client:
                body = {"email":"one@example.org", "purpose":"register"}
                uri = "/api/gateway?route=/api/account/send-code"
                self.assertEqual(client.post(uri, json=body, headers=WEB).status_code, 200)
                self.assertEqual(len(mail), 1)
                for bad in ({"x-forwarded-proto":"http"}, {"host":"bad.example"},
                            {"x-vercel-forwarded-for":"192.0.2.1, 192.0.2.2"}):
                    self.assertEqual(client.post(uri, json=body, headers={**WEB, **bad}).status_code, 400)
                self.assertEqual(client.post("/api/account/me", json={}, headers=WEB).status_code, 401)
                self.assertEqual(client.post("/api/account/me", json={}, headers=FORWARDED).status_code, 403)
                self.assertEqual(client.get("/api/gateway?route=/premium.zip", headers=WEB).status_code, 404)
                self.assertEqual(client.get("/server/schema.sql", headers=WEB).status_code, 404)

    def test_environment_fails_closed(self):
        self.addCleanup(gateway.runtime.cache_clear)
        gateway.runtime.cache_clear()
        with patch.dict(os.environ, {}, clear=True), TestClient(gateway.app, base_url=ORIGIN) as client:
            with self.assertLogs("aethra.security", level="ERROR"):
                self.assertEqual(client.post("/api/account/me", json={}, headers=WEB).status_code, 503)
        with patch.dict(os.environ, {
            "SITE_ORIGIN": ORIGIN, "DATABASE_URL":"postgresql://test@db.example/app",
            "MASTER_KEY":random_id(), "SIGNING_SEED":random_id(), "FIELD_KEY":random_id(),
            "RESEND_API_KEY":random_id(), "MAIL_FROM":"accounts@example.org",
        }, clear=True):
            service = gateway.runtime().state.service
            self.assertTrue(service.postgres)
            self.assertIsNone(service.storage)
            self.assertFalse(service.config.database.local_test)
            self.assertIsInstance(service.mailer, Resend)
        with self.assertRaises(ValueError):
            Postgres("sqlite:///tmp/db")

    @patch("server.providers.http.client.HTTPSConnection")
    def test_resend(self, connection):
        token, code = random_id(), random_id()
        mailer = Resend(token, "accounts@example.org")
        client = connection.return_value
        client.getresponse.return_value.status = 200
        mailer("member@example.org", "register", code)
        self.assertEqual(connection.call_args.args[0], "api.resend.com")
        self.assertEqual(client.request.call_args.args, ("POST","/emails"))
        params = client.request.call_args.kwargs
        self.assertIn(code, json.loads(params["body"])["text"])
        self.assertEqual(params["headers"]["Authorization"], "Bearer " + token)
        client.getresponse.return_value.status = 422
        with self.assertLogs("aethra.security", level="ERROR") as logged:
            mailer("member@example.org", "recover", code)
        self.assertNotIn(code, str(logged.output))
        self.assertNotIn(token, str(logged.output))

    @unittest.skipUnless(importlib.util.find_spec("botocore"), "requires botocore")
    def test_r2_private_redirect(self):
        storage = R2("a"*32, "client-releases", random_id(), random_id())
        response = storage.download("premium.zip", 20)
        url = urlsplit(response.headers["location"])
        self.assertEqual(response.status_code, 303)
        self.assertEqual(url.hostname, "a"*32+".r2.cloudflarestorage.com")
        self.assertEqual(url.path, "/client-releases/premium.zip")
        self.assertIn("X-Amz-Signature", parse_qs(url.query))
        self.assertEqual(parse_qs(url.query)["X-Amz-Expires"], ["20"])
        self.assertIn("no-store", response.headers["cache-control"])
        with self.assertRaises(ValueError):
            storage.download("unrelated-object")
