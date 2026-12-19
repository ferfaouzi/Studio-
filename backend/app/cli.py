"""Operator commands: python -m app.cli make-admin <user_id>"""

import argparse
import uuid

from app.db.session import get_sessionmaker
from app.models import User


def main() -> None:
    ap = argparse.ArgumentParser(prog="studio")
    sub = ap.add_subparsers(dest="cmd", required=True)
    mk = sub.add_parser("make-admin", help="grant admin rights to a user (e.g. your device's user)")
    mk.add_argument("user_id", type=uuid.UUID)
    args = ap.parse_args()
    with get_sessionmaker()() as db:
        user = db.get(User, args.user_id)
        if user is None:
            raise SystemExit("user not found")
        user.is_admin = True
        db.commit()
        print(f"user {user.id} is now admin")


if __name__ == "__main__":
    main()
