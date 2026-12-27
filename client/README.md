# Java 21 integration

Compile the three Java files into the launcher or Fabric project under package `aethra.licensing`. The library has no third-party Java dependencies. Its integration test is [Integration.java](../tests/Integration.java).

## Device lifecycle

1. Obtain the service origin, lease-verification public key, offline release public key, and SHA-256 digest of the expected JAR signing certificate from a trusted launcher distribution. The Ed25519 public keys use X.509 SubjectPublicKeyInfo DER. Keep the lease, manifest and JAR signing private keys in separate protected environments. Never accept initial trust pins from an unverified download.
2. Split the pairing code on its first dot to obtain the license ID. Generate an Ed25519 key pair once per device using `KeyPairGenerator`. Prefer a platform-protected nonexportable key. For exportable keys, use `DeviceVault.seal` and `DeviceVault.open` with a random AES-256 key held by the OS credential store. Persist only the encrypted blob and license ID. The OS key storage adapter and stable platform machine ID provider must be implemented in the target launcher. Do not fall back to plaintext or bundle a shared wrapping key.
3. Construct `LicenseClient` with the pinned origin, lease public key, positive numeric build, license ID, device key pair and stable machine identifier. The library sends a per-license SHA-256 digest. The server stores its keyed digest. This is a pseudonymous device binding, not hardware attestation.
4. Call `start(fullPairingCode)` once from a worker thread. Use `start("")` on later launches. Discard the pairing code. The run ID and signed lease stay in memory. Keep the instance alive while the game runs, guard features with `active()` and close on shutdown. If access lapses, disable premium controls and require a successful renewal.
5. Call `premium()` to retrieve the authorized content bundle. Provision a private `premium.zip` in the release directory. Never expose that directory through a second static server. Treat downloaded content as data and do not execute it. The launcher must still wire real game features to protected server operations.

## Hosted downloads

On Vercel, set the origin to the exact HTTPS site named in `SITE_ORIGIN`. The server validates premium access before returning a 303 to a short-lived Cloudflare R2 URL. Rebuild the library with this revision to support that flow. The launcher must also handle a single HTTPS GET redirect for `/manifest` and `/client.jar` to the expected R2 bucket, keeping cookies and credentials on the original origin. Never log signed URLs. The same signature, certificate and rollback checks apply regardless of the download source.

## Release pipeline

Use [proguard.pro](proguard.pro) as a starting configuration after Fabric remapping. Supply the actual classpath, entry points, reflection and mixin keep rules, then smoke-test the obfuscated mod in Minecraft. Keep the mapping private. No production mod was included to obfuscate or test.

Sign the final artifact on an isolated worker with a JDK 21 signing keystore. Inject `KEYSTORE`, `STOREPASS`, `SIGN_ALIAS` and a separate 32-byte base64url `RELEASE_SEED`. Use a keystore supported by jarsigner with the same store and key password. From the repository root run, for example,

```sh
sh client/sign-release.sh /private/obfuscated.jar /private/release-42 42 39
```

This creates a new directory containing the signed `client.jar` and its signed seven-day `manifest`. Refresh the manifest before expiration with `python -m server.release /private/release-42/client.jar 42 39`. Set server `MIN_BUILD` consistently with the release policy. Publish staged files together with a private premium bundle via an atomic directory switch.

Fetch `/manifest` and `/client.jar` over TLS 1.3 from the pinned origin into a private staging directory. Call `UpdateVerifier.verify` with the file, exact ASCII manifest, trusted release key, certificate digest, installed build and highest accepted build. It checks the signature, expiration, version floor, file hash and pinned signer on each payload entry. Persist the returned build in protected monotonic state and install the very same verified file atomically. The host launcher owns downloading, persistence, installation and startup enforcement. Do not allow another process to replace the staged file between verification and installation. Test pin rotation and certificate expiry before release.
