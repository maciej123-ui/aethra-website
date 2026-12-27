"""Generate private Vercel secrets once, locally. Never run this in CI."""
import os
from pathlib import Path
import secrets


def main():
    os.umask(0o077)
    target = Path.home() / ".aethra-vercel.env"
    if target.resolve().is_relative_to(Path(__file__).resolve().parents[1]):
        raise SystemExit("Choose a checkout outside the home directory root.")
    try:
        with target.open("x", encoding="ascii") as output:
            for name in ("MASTER_KEY", "FIELD_KEY", "SIGNING_SEED"):
                output.write(f"{name}={secrets.token_urlsafe(32)}\n")
    except FileExistsError:
        raise SystemExit(f"{target} already exists. Keep using the original keys.")
    print(f"Saved three initial secrets in {target}. Store them in your vault. Never commit or share the file.")


if __name__ == "__main__":
    main()
