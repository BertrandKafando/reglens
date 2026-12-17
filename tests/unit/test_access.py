"""Caller → principals, from the static directory. Deny by default."""

import pytest

from reglens.retrieval.access import (
    Directory,
    UnknownUser,
    caller_principals,
    can_query_register,
    load_directory,
)

DIRECTORY = Directory.model_validate(
    {
        "domains": ["bank.example"],
        "users": {
            "Alice@Bank.example": {"name": "Alice", "groups": ["Risk@bank.example"]},
            "carol@gmail.example": {"name": "Carol"},
        },
    }
)


def test_known_user_gets_user_groups_domain_and_anyone():
    assert caller_principals("alice@bank.example", DIRECTORY) == (
        "anyone",
        "domain:bank.example",
        "group:risk@bank.example",
        "user:alice@bank.example",
    )


def test_domain_only_granted_when_listed():
    assert caller_principals("carol@gmail.example", DIRECTORY) == (
        "anyone",
        "user:carol@gmail.example",
    )


def test_anonymous_caller_only_sees_public_documents():
    assert caller_principals(None, DIRECTORY) == ("anyone",)


def test_unknown_user_is_rejected_not_guessed():
    with pytest.raises(UnknownUser):
        caller_principals("mallory@bank.example", DIRECTORY)


def test_directory_rejects_unknown_keys(tmp_path):
    p = tmp_path / "groups.yaml"
    p.write_text("users:\n  a@b.example:\n    name: A\n    admin: true\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_directory(p)


def test_repo_directory_loads():
    d = load_directory("config/groups.yaml")
    assert d.users


def test_register_access_is_deny_by_default():
    alice = caller_principals("alice@bank.example", DIRECTORY)
    assert not can_query_register(alice, DIRECTORY)  # no register_readers = nobody
    assert not can_query_register(("anyone",), DIRECTORY)


def test_register_readers_from_the_directory():
    directory = DIRECTORY.model_copy(update={"register_readers": ("group:risk@bank.example",)})
    assert can_query_register(caller_principals("alice@bank.example", directory), directory)
    assert not can_query_register(caller_principals("carol@gmail.example", directory), directory)
    assert not can_query_register(caller_principals(None, directory), directory)


def test_repo_directory_lets_compliance_and_it_query_the_register():
    from pathlib import Path

    directory = load_directory(Path(__file__).resolve().parents[2] / "config/groups.yaml")
    allowed = {
        user: can_query_register(caller_principals(user, directory), directory)
        for user in [*directory.users, None]
    }
    assert allowed == {
        "alice.compliance@example.com": True,
        "bob.it@example.com": True,
        "carol.analyst@example.com": False,
        "berto@example.com": True,
        None: False,
    }
