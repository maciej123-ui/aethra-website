"""Hosted mail delivery and read-only object storage."""
import hashlib
import http.client
import json
import re
import ssl

from starlette.responses import RedirectResponse

from .core import LOG


class Resend:
    def __init__(self, token, sender):
        if not token or not sender:
            raise ValueError("Mail settings missing")
        self.token, self.sender = token, sender

    def __call__(self, address, kind, code):
        action = "verify your email" if kind == "register" else "reset your password"
        body = json.dumps({
            "from": self.sender, "to": [address],
            "subject": "Aethra account verification",
            "text": f"Use this code to {action} within 15 minutes.\n\n{code}\n\n"
                    "Do not share this code. Ignore this email if you did not request it.",
        }).encode()
        context = ssl.create_default_context()
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        conn = http.client.HTTPSConnection("api.resend.com", context=context, timeout=8)
        try:
            conn.request("POST", "/emails", body=body, headers={
                "User-Agent": "Aethra/1.0", "Content-Type": "application/json",
                "Authorization": "Bearer " + self.token,
                "Idempotency-Key": hashlib.sha256(code.encode()).hexdigest(),
            })
            response = conn.getresponse()
            response.read(8192)
            if not 200 <= response.status < 300:
                LOG.error('{"event":"mail_failed","alert":true,"status":%d}', response.status)
        except (OSError, http.client.HTTPException):
            # Do not log recipient, code, authorization headers or provider body.
            LOG.error('{"event":"mail_failed","alert":true}')
        finally:
            conn.close()


class R2:
    def __init__(self, account, bucket, access, secret):
        if not (re.fullmatch("[0-9a-f]{32}", account)
                and re.fullmatch("[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", bucket)
                and access and secret):
            raise ValueError("Invalid R2 settings")
        from botocore.config import Config
        from botocore.session import get_session

        self.bucket = bucket
        self.client = get_session().create_client(
            "s3", region_name="auto",
            endpoint_url=f"https://{account}.r2.cloudflarestorage.com",
            aws_access_key_id=access, aws_secret_access_key=secret,
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
        )

    def download(self, name, ttl=60):
        if name not in ("client.jar", "manifest", "premium.zip") or not 1 <= ttl <= 60:
            raise ValueError("Invalid download")
        url = self.client.generate_presigned_url(
            "get_object", Params={"Bucket": self.bucket, "Key": name}, ExpiresIn=ttl)
        # 303 changes the proof POST to GET and keeps the body on our origin.
        return RedirectResponse(url, status_code=303, headers={"Cache-Control": "private, no-store"})
