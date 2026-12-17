"""Account administration: the only way to create an account (no self-registration).

    python -m reglens.auth.admin add alice@bank.example --name "Alice — Compliance"
    python -m reglens.auth.admin add bob@bank.example --name Bob --generate
    python -m reglens.auth.admin reset-password alice@bank.example
    python -m reglens.auth.admin disable bob@bank.example     # also ends his sessions
    python -m reglens.auth.admin enable bob@bank.example
    python -m reglens.auth.admin list

In Docker: `docker compose exec -it api python -m reglens.auth.admin add ...`.
The password is typed twice (never on the command line, never logged), or generated
with --generate and printed once. The e-mail must also be in the directory
(GROUPS_PATH): that is where the account's groups come from.
"""

from __future__ import annotations

import argparse
import getpass
import secrets
import sys

from reglens.auth.passwords import check_policy, hash_password
from reglens.auth.store import Store


def read_password(min_length: int) -> str:
    while True:
        password = getpass.getpass("Password: ")
        try:
            check_policy(password, min_length)
        except ValueError as e:
            print(e, file=sys.stderr)
            continue
        if getpass.getpass("Repeat: ") == password:
            return password
        print("the passwords differ", file=sys.stderr)


def new_password(generate: bool, min_length: int) -> str:
    if generate:
        password = secrets.token_urlsafe(18)
        print(f"Generated password (shown once): {password}")
        return password
    return read_password(min_length)


def run(args: argparse.Namespace, store: Store, directory_users: set[str], min_length: int) -> int:
    email = getattr(args, "email", "").strip().lower()
    if args.command == "list":
        for a in store.list_accounts():
            flags = [] if a.email in directory_users else ["not in directory: cannot log in"]
            if a.disabled:
                flags.append("disabled")
            print(f"{a.email}\t{a.name}" + (f"\t({', '.join(flags)})" if flags else ""))
        return 0
    if args.command == "add":
        if email not in directory_users:
            print(
                f"{email} is not in the directory (GROUPS_PATH): add it there first, "
                "with its groups.",
                file=sys.stderr,
            )
            return 1
        name = args.name or email
        store.add_account(email, name, hash_password(new_password(args.generate, min_length)))
        print(f"account created: {email}")
        return 0
    if args.command == "reset-password":
        found = store.credentials(email)
        if not found:
            print(f"no account {email}", file=sys.stderr)
            return 1
        store.set_password(email, hash_password(new_password(args.generate, min_length)))
        store.delete_sessions_of(found[0].id)  # a new password ends existing sessions
        print(f"password changed: {email}")
        return 0
    if args.command in ("disable", "enable"):
        found = store.credentials(email)
        if not found:
            print(f"no account {email}", file=sys.stderr)
            return 1
        store.set_disabled(email, args.command == "disable")
        if args.command == "disable":
            store.delete_sessions_of(found[0].id)
        print(f"account {args.command}d: {email}")
        return 0
    return 2


def ensure_default_account(
    store: Store,
    directory_users: set[str],
    email: str,
    name: str,
    password: str | None,
    min_length: int,
) -> str:
    """Create the default account if it does not exist. Never changes an existing one."""
    email = email.strip().lower()
    if not password:
        return "skipped: no DEFAULT_USER_PASSWORD"
    if email not in directory_users:
        return f"skipped: {email} is not in the directory (GROUPS_PATH)"
    if store.credentials(email):
        return f"exists: {email}"
    check_policy(password, min_length)
    store.add_account(email, name, hash_password(password))
    return f"created: {email}"


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="RegLens accounts (administrator only)")
    sub = p.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add", help="create an account")
    add.add_argument("email")
    add.add_argument("--name")
    add.add_argument("--generate", action="store_true", help="generate the password")
    reset = sub.add_parser("reset-password", help="set a new password, end sessions")
    reset.add_argument("email")
    reset.add_argument("--generate", action="store_true")
    for cmd in ("disable", "enable"):
        sub.add_parser(cmd).add_argument("email")
    sub.add_parser("list")
    return p


def main() -> int:
    from reglens.auth.store import PostgresStore
    from reglens.config import get_settings
    from reglens.retrieval.access import load_directory

    settings = get_settings()
    args = parser().parse_args()
    directory = load_directory(settings.groups_path)
    store = PostgresStore(settings.database_url)
    try:
        return run(args, store, set(directory.users), settings.password_min_length)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
