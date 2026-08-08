"""
Generate the bcrypt hash for AUTH_PASSWORD_HASH.

    python scripts/make_password_hash.py

Prompts for a password (hidden), prints the .env lines to paste. The plaintext is never
written anywhere — only the hash goes in .env, so leaking that file does not leak the
password itself.
"""

import getpass
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.login_auth import hash_password  # noqa: E402


def main() -> int:
    email = input("Email for the login account: ").strip()
    if not email:
        print("Email is required.")
        return 1

    password = getpass.getpass("Password: ")
    if len(password) < 8:
        print("Use at least 8 characters.")
        return 1
    if password != getpass.getpass("Confirm password: "):
        print("Passwords do not match.")
        return 1

    print("\nAdd these to .env:\n")
    print(f"AUTH_EMAIL={email}")
    print(f"AUTH_PASSWORD_HASH={hash_password(password)}")
    print(f"AUTH_JWT_SECRET={secrets.token_urlsafe(48)}")
    print("AUTH_TOKEN_EXPIRE_HOURS=2")
    print("\nThen: docker compose up -d   (env is read at container creation)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
