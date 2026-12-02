"""Manage the (max 3) dashboard sign-in accounts in env/.env.

    python scripts/dashboard_users.py add someone@example.com      # random strong password
    python scripts/dashboard_users.py add someone@example.com --password-stdin < pw.txt
    python scripts/dashboard_users.py remove someone@example.com
    python scripts/dashboard_users.py list

Only a PBKDF2 hash goes into DASHBOARD_ACCOUNTS. A generated password is
written to env/dashboard-passwords.txt (git- and railway-ignored) for the
owner to hand over; it is never printed. Push the change with
`python scripts/railway_sync_env.py --deploy`.
"""

from __future__ import annotations

import argparse
import re
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api" / "src"))

from newsroom_api.auth import MAX_ACCOUNTS, hash_password, parse_accounts  # noqa: E402

ENV = ROOT / "env" / ".env"
PASSWORDS = ROOT / "env" / "dashboard-passwords.txt"
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def read_env() -> str:
    return ENV.read_text(encoding="utf-8")


def write_accounts(accounts: dict[str, str]) -> None:
    text = read_env()
    line = "DASHBOARD_ACCOUNTS=" + ";".join(f"{e}={h}" for e, h in accounts.items())
    if re.search(r"^DASHBOARD_ACCOUNTS=.*$", text, re.M):
        text = re.sub(r"^DASHBOARD_ACCOUNTS=.*$", line.replace("\\", "\\\\"), text, flags=re.M)
    else:
        text = text.rstrip("\n") + "\n" + line + "\n"
    if not re.search(r"^SESSION_SECRET=.+$", text, re.M):
        secret_line = f"SESSION_SECRET={secrets.token_hex(32)}"
        text = re.sub(r"^SESSION_SECRET=.*$", secret_line, text, flags=re.M) if "SESSION_SECRET=" in text else text.rstrip("\n") + "\n" + secret_line + "\n"
    ENV.write_text(text, encoding="utf-8", newline="\n")


def current() -> dict[str, str]:
    match = re.search(r"^DASHBOARD_ACCOUNTS=(.*)$", read_env(), re.M)
    return parse_accounts(match.group(1)) if match else {}


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    add = sub.add_parser("add")
    add.add_argument("email")
    add.add_argument("--password-stdin", action="store_true")
    rm = sub.add_parser("remove")
    rm.add_argument("email")
    sub.add_parser("list")
    args = parser.parse_args()

    accounts = current()
    if args.cmd == "list":
        for email in accounts:
            print(email)
        print(f"{len(accounts)}/{MAX_ACCOUNTS} accounts")
        return 0
    email = args.email.strip().lower()
    if args.cmd == "remove":
        accounts.pop(email, None)
        write_accounts(accounts)
        print(f"removed {email} ({len(accounts)}/{MAX_ACCOUNTS})")
        return 0
    if not EMAIL.match(email):
        print("not a valid email address")
        return 1
    if email not in accounts and len(accounts) >= MAX_ACCOUNTS:
        print(f"already {MAX_ACCOUNTS} accounts; remove one first")
        return 1
    if args.password_stdin:
        password = sys.stdin.read().strip()
        if len(password) < 12:
            print("password must be at least 12 characters")
            return 1
    else:
        password = "-".join(secrets.token_urlsafe(5) for _ in range(4))
        with PASSWORDS.open("a", encoding="utf-8") as handle:
            handle.write(f"{email}  {password}\n")
    accounts[email] = hash_password(password)
    write_accounts(accounts)
    where = "" if args.password_stdin else f"; password saved in {PASSWORDS.relative_to(ROOT)}"
    print(f"added {email} ({len(accounts)}/{MAX_ACCOUNTS}){where}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
