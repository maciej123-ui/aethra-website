# Aethra licensing

The original static pages still work as a pricing preview. Running the Python service adds an **Account** link in the footer and serves the account page at `/account`. Checkout remains disabled. An administrator issues license keys manually.

The service is a single-host implementation for review and staging. The Java 21 code is an integration library. This repository does not contain the Fabric mod, a real client release, payment processing, or a production environment.

## Verify locally

Use Python 3.12, a JDK 21 with the JAR signing tools, and OpenSSL. Run from the repository root.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-test.txt
python -m unittest discover -s tests -v
python -m tests.integration
```

The integration test generates temporary TLS, signing and device keys, signs a test JAR, runs a loopback HTTPS service and invokes Java against it. It never uses the production database, mail service or release credentials.

For the Chromium signup, virtual passkey and mobile layout test, install Node.js 24 and run the following in the same environment.

```sh
npm install --ignore-scripts --no-save playwright@1.62.1
node_modules/.bin/playwright install chromium
python -m tests.integration --browser
```

## Operating model

1. A user verifies an email code before setting a password. They can add TOTP and WebAuthn passkeys as second factors. An administrator must have an enrolled factor and complete MFA on each login.
2. An administrator issues a 30-day, 90-day or lifetime key. Copy the key once and record the license ID for revocation. The server stores only an HMAC-SHA256 lookup value. A term begins on redemption.
3. The owner redeems the key in the account page and requests a single-use pairing code. Only the pairing code goes into the client. A reset disconnects the old device and starts a cooldown before another reset.
4. The client proves possession of an Ed25519 device key with a fresh challenge. The server validates binding, build, capacity, expiration and revocation. It signs a lease valid for at most 300 seconds. A new process uses a new session slot. The default limit is one, so a restart may need to wait up to five minutes for an old slot to expire.
5. The Java library renews after 240 seconds to leave a minute for clock and network delays. A failed renewal clears its local lease. Premium downloads require a fresh signature and a current server-side lease. Revocation blocks new server requests immediately. Local checks can lag until renewal or expiry.

See [deployment and security operations](deploy/README.md) and [Java integration and release signing](client/README.md). Security decisions must remain on the server. A modified client can misreport its build or hardware ID, and content already downloaded cannot be recalled.

## Security references

- [Argon2id parameters and test vectors, RFC 9106](https://www.rfc-editor.org/rfc/rfc9106.html)
- [Refresh token rotation and reuse detection, RFC 9700 §4.14](https://www.rfc-editor.org/rfc/rfc9700.html#section-4.14)
- [Yubico FIDO2 server verification](https://developers.yubico.com/python-fido2/API_Documentation/autoapi/fido2/server/index.html)
- [OWASP password recovery guidance](https://cheatsheetseries.owasp.org/cheatsheets/Forgot_Password_Cheat_Sheet.html)
