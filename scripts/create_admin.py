#!/usr/bin/env python3
"""
Create or reset an admin user directly in the DB.

Password sources, in priority order:
  1. First CLI argument:       python3 scripts/create_admin.py 'MyPass1'
  2. Env var:                  ZUKO_ADMIN_PASSWORD='MyPass1' python3 scripts/create_admin.py
  3. Interactive getpass:      python3 scripts/create_admin.py

Username sources:
  1. Env var ZUKO_ADMIN_USER (default: "admin")
  2. Interactive prompt when stdin is a TTY, otherwise "admin"

This two-source approach exists because getpass() misbehaves in some
terminals (paste-induced newlines, non-TTY stdin). For deployment
scripts, use the env-var form.
"""
import getpass
import os
import sys
import uuid
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
sys.path.insert(0, str(_ROOT))

from backend.database import SessionLocal
from backend.models import User
from backend.routes.auth import get_password_hash, validate_password_strength
from backend.services.tenant_service import tenant_service
from src.tenancy.context import DEFAULT_TENANT_CODE


def get_password() -> str:
    # 1. CLI argument
    if len(sys.argv) > 1 and sys.argv[1]:
        return sys.argv[1]

    # 2. Environment variable
    env = os.getenv("ZUKO_ADMIN_PASSWORD")
    if env:
        return env

    # 3. Interactive
    password = getpass.getpass("Password: ")
    confirm = getpass.getpass("Confirm:  ")
    if password != confirm:
        print("ERROR: passwords do not match.")
        sys.exit(1)
    return password


def main() -> int:
    # Username: env, else prompt if interactive, else default
    username = os.getenv("ZUKO_ADMIN_USER")
    if not username:
        if sys.stdin.isatty():
            username = input("Username (default: admin): ").strip() or "admin"
        else:
            username = "admin"

    password = get_password()

    try:
        validate_password_strength(password)
    except Exception as e:
        print(f"ERROR: {e}")
        print("Policy: >=8 chars, one uppercase, one lowercase, one digit.")
        return 1

    db = SessionLocal()
    try:
        tenant = (
            tenant_service.get_by_code(db, DEFAULT_TENANT_CODE)
            or tenant_service.ensure_default(db)
        )

        allowed_roles = ("admin", "approver", "commander", "operator")
        role = os.getenv("ZUKO_USER_ROLE", "admin").strip().lower()
        if role not in allowed_roles:
            print(f"ERROR: ZUKO_USER_ROLE must be one of {allowed_roles}")
            return 1

        existing = db.query(User).filter(User.username == username).first()
        if existing:
            if sys.stdin.isatty():
                choice = input(
                    f"'{username}' exists. Overwrite password? (y/N): "
                ).strip().lower()
                if choice != "y":
                    print("Aborted.")
                    return 0
            existing.hashed_password = get_password_hash(password)
            existing.role = role
            existing.is_active = 1
            existing.tenant_id = tenant.id
            db.commit()
            print(f"[ok]  reset password for '{username}' (role={role})")
        else:
            db.add(User(
                id=str(uuid.uuid4()),
                username=username,
                hashed_password=get_password_hash(password),
                role=role,
                is_active=1,
                tenant_id=tenant.id,
            ))
            db.commit()
            print(f"[ok]  created '{username}' (role={role}, tenant={tenant.code})")
    finally:
        db.close()

    return 0


if __name__ == "__main__":
    sys.exit(main())
