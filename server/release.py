"""Offline release manifest signing. Run only on the release worker."""
import argparse
import hashlib
import os
import time
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .security import decode, encode


def manifest(path, build, minimum, key):
    if not 1 <= minimum <= build <= 2147483647:
        raise ValueError("Invalid build numbers")
    with path.open("rb") as stream:
        digest = encode(hashlib.file_digest(stream, "sha256").digest())
    expires = int(time.time()) + 7 * 86400
    payload = f"update1.{build}.{minimum}.{expires}.{digest}"
    return payload + "." + encode(key.sign(payload.encode("ascii")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("jar", type=Path)
    parser.add_argument("build", type=int)
    parser.add_argument("minimum", type=int)
    args = parser.parse_args()
    private = Ed25519PrivateKey.from_private_bytes(decode(os.environ["RELEASE_SEED"], 32))
    args.jar.with_name("manifest").write_text(manifest(args.jar, args.build, args.minimum, private))
