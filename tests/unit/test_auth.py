"""Accounts, passwords and sessions: every access rule has its test."""

import argparse
from datetime import UTC, datetime, timedelta

import pytest

from reglens.auth import admin
from reglens.auth.passwords import check_policy, hash_password, verify_password
from reglens.auth.service import AuthService, LoginFailed, TooManyAttempts, token_hash
from reglens.auth.store import MemoryStore
from reglens.retrieval.access import Directory

PASSWORD = "correct horse battery"
DIRECTORY = Directory.model_validate(
    {"users": {"alice@bank.example": {"name": "Alice"}, "bob@bank.example": {"name": "Bob"}}}
)
T0 = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)


@pytest.fixture
def store():
    s = MemoryStore()
    s.add_account("alice@bank.example", "Alice", hash_password(PASSWORD))
    return s


@pytest.fixture
def auth(store):
    return AuthService(store, DIRECTORY, session_ttl=timedelta(hours=1), max_failures=3)


def test_password_hash_is_salted_and_verifiable():
    a, b = hash_password(PASSWORD), hash_password(PASSWORD)
    assert a != b and a.startswith("scrypt$") and PASSWORD not in a
    assert verify_password(PASSWORD, a) and not verify_password("wrong", a)
    assert not verify_password(PASSWORD, "garbage") and not verify_password(PASSWORD, "md5$x")


def test_password_policy():
    with pytest.raises(ValueError):
        check_policy("short", 12)
    check_policy("long enough pass", 12)


def test_login_gives_a_session_stored_only_as_a_hash(auth, store):
    token, account = auth.login(" Alice@Bank.example ", PASSWORD, now=T0)
    assert account.email == "alice@bank.example"
    assert token not in store._sessions and token_hash(token) in store._sessions
    assert auth.account(token, now=T0).email == "alice@bank.example"


def test_session_expires(auth):
    token, _ = auth.login("alice@bank.example", PASSWORD, now=T0)
    assert auth.account(token, now=T0 + timedelta(minutes=59)) is not None
    assert auth.account(token, now=T0 + timedelta(hours=1)) is None


def test_no_or_unknown_token_is_no_account(auth):
    assert auth.account(None) is None
    assert auth.account("forged-token") is None


def test_wrong_password_unknown_email_fail_alike(auth):
    for email, pw in [("alice@bank.example", "wrong"), ("nobody@bank.example", PASSWORD)]:
        with pytest.raises(LoginFailed):
            auth.login(email, pw, now=T0)


def test_account_outside_the_directory_cannot_log_in(store):
    store.add_account("mallory@bank.example", "Mallory", hash_password(PASSWORD))
    with pytest.raises(LoginFailed):
        AuthService(store, DIRECTORY).login("mallory@bank.example", PASSWORD)


def test_removed_from_directory_ends_the_session(store):
    token, _ = AuthService(store, DIRECTORY).login("alice@bank.example", PASSWORD)
    assert AuthService(store, Directory()).account(token) is None


def test_disabled_account_cannot_log_in_and_loses_its_session(auth, store):
    token, _ = auth.login("alice@bank.example", PASSWORD, now=T0)
    store.set_disabled("alice@bank.example", True)
    assert auth.account(token, now=T0) is None
    with pytest.raises(LoginFailed):
        auth.login("alice@bank.example", PASSWORD, now=T0)


def test_too_many_failures_lock_the_email_for_the_window(auth):
    for _ in range(3):
        with pytest.raises(LoginFailed):
            auth.login("alice@bank.example", "wrong", now=T0)
    with pytest.raises(TooManyAttempts):  # even with the right password
        auth.login("alice@bank.example", PASSWORD, now=T0 + timedelta(minutes=1))
    token, _ = auth.login("alice@bank.example", PASSWORD, now=T0 + timedelta(minutes=16))
    assert token


def test_logout(auth):
    token, _ = auth.login("alice@bank.example", PASSWORD, now=T0)
    auth.logout(token)
    assert auth.account(token, now=T0) is None


def test_conversations_belong_to_their_account(store):
    bob = store.add_account("bob@bank.example", "Bob", hash_password(PASSWORD))
    cid = store.create_conversation(1, "Exit plans")
    store.add_turn(1, cid, "q", "q", {"answer": {"text": "a"}})
    assert store.turns(bob.id, cid) is None and not store.owns(bob.id, cid)
    with pytest.raises(KeyError):
        store.add_turn(bob.id, cid, "q", "q", {})
    assert not store.delete_conversation(bob.id, cid)
    assert len(store.turns(1, cid)) == 1


# --- admin command ----------------------------------------------------------------


def run_admin(store, *argv):
    args = admin.parser().parse_args(list(argv))
    return admin.run(args, store, set(DIRECTORY.users), min_length=12)


def test_admin_adds_only_directory_users(store, capsys):
    assert run_admin(store, "add", "mallory@bank.example", "--generate") == 1
    assert store.credentials("mallory@bank.example") is None
    assert run_admin(store, "add", "Bob@Bank.example", "--name", "Bob", "--generate") == 0
    out = capsys.readouterr().out
    generated = out.split("(shown once): ")[1].split()[0]
    assert verify_password(generated, store.credentials("bob@bank.example")[1])


def test_admin_rejects_a_duplicate(store):
    with pytest.raises(ValueError):
        run_admin(store, "add", "alice@bank.example", "--generate")


def test_admin_disable_and_reset_end_sessions(store, auth):
    token, _ = auth.login("alice@bank.example", PASSWORD)
    assert run_admin(store, "reset-password", "alice@bank.example", "--generate") == 0
    assert auth.account(token) is None  # a new password ends existing sessions
    assert run_admin(store, "disable", "alice@bank.example") == 0
    assert store.credentials("alice@bank.example")[0].disabled
    assert run_admin(store, "enable", "alice@bank.example") == 0
    assert not store.credentials("alice@bank.example")[0].disabled
    assert run_admin(store, "disable", "nobody@bank.example") == 1


def test_admin_typed_password_is_checked_and_repeated(store, monkeypatch):
    answers = iter(["short", "long enough password", "different one", "long enough password",
                    "long enough password"])  # fmt: skip
    monkeypatch.setattr(admin.getpass, "getpass", lambda prompt="": next(answers))
    assert run_admin(store, "add", "bob@bank.example") == 0
    assert verify_password("long enough password", store.credentials("bob@bank.example")[1])


def test_admin_list(store, capsys):
    store.add_account("old@bank.example", "Old", hash_password(PASSWORD))
    assert run_admin(store, "list") == 0
    out = capsys.readouterr().out
    assert "alice@bank.example" in out and "not in directory" in out
    assert isinstance(admin.parser(), argparse.ArgumentParser)


def test_default_account_is_created_once_and_never_overwritten(store):
    users = set(DIRECTORY.users)
    assert admin.ensure_default_account(
        store, users, "Bob@Bank.example", "Bob", None, 12
    ).startswith("skipped")
    assert (
        admin.ensure_default_account(store, users, "bob@bank.example", "Bob", "first password!", 12)
        == "created: bob@bank.example"
    )
    assert (
        admin.ensure_default_account(
            store, users, "bob@bank.example", "Bob", "another password", 12
        )
        == "exists: bob@bank.example"
    )
    assert verify_password("first password!", store.credentials("bob@bank.example")[1])


def test_default_account_needs_the_directory_and_the_policy(store):
    users = set(DIRECTORY.users)
    assert "not in the directory" in admin.ensure_default_account(
        store, users, "berto@bank.example", "Berto", "long enough pass", 12
    )
    with pytest.raises(ValueError):
        admin.ensure_default_account(store, users, "bob@bank.example", "Bob", "short", 12)
