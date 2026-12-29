"""One-time admin bootstrap: create chitra_admin and assign existing reports.

Run only AFTER applying migrations 001 and 002, with DB_* configured:
    cd backend
    python scripts/create_admin.py

The script prompts securely for the password (or reads ADMIN_PASSWORD from the
environment). It never prints the password or password hash. Existing snapshot
rows are preserved; only NULL owner_user_id values are assigned to this admin.
"""

from __future__ import annotations

import getpass
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import auth  # noqa: E402
from app.services import user_store  # noqa: E402

ADMIN_USERNAME = "chitra_admin"


def main() -> None:
    password = os.getenv("ADMIN_PASSWORD")
    if password is None:
        password = getpass.getpass(f"Set password for {ADMIN_USERNAME}: ")
    if len(password) < auth.PASSWORD_MIN_LENGTH:
        raise SystemExit(f"Password must be at least {auth.PASSWORD_MIN_LENGTH} characters.")

    user = user_store.update_admin_credentials(ADMIN_USERNAME, auth.hash_password(password))
    assigned = user_store.assign_orphan_snapshots(user["id"])
    print(f"Admin account ready: {ADMIN_USERNAME}. Assigned {assigned} existing report(s) to this account.")


if __name__ == "__main__":
    main()
