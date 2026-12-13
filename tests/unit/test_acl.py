"""Drive permission → principal mapping. One test per ACL rule (AGENTS.md §6)."""

from datetime import UTC, datetime

import pytest

from reglens.sources.acl import drive_permission_to_principal, drive_permissions_to_principals
from tests.fake_drive import perm

NOW = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.mark.parametrize(
    "role", ["reader", "commenter", "writer", "fileOrganizer", "organizer", "owner"]
)
def test_every_role_grants_read(role):
    assert drive_permission_to_principal(perm("user", "a@bank.example", role), NOW) == (
        "user:a@bank.example"
    )


def test_user_and_group_emails_are_lowercased():
    assert drive_permission_to_principal(perm("user", " Alice@Bank.Example "), NOW) == (
        "user:alice@bank.example"
    )
    assert drive_permission_to_principal(perm("group", "Risk@Bank.example"), NOW) == (
        "group:risk@bank.example"
    )


def test_discoverable_domain_and_anyone_are_mirrored():
    assert drive_permission_to_principal(
        perm("domain", "Bank.Example", allowFileDiscovery=True), NOW
    ) == ("domain:bank.example")
    assert drive_permission_to_principal(perm("anyone", allowFileDiscovery=True), NOW) == "anyone"


@pytest.mark.parametrize(
    "p",
    [
        perm("anyone", allowFileDiscovery=False),  # anyone with the link
        perm("anyone"),  # field missing = not discoverable
        perm("domain", "bank.example", allowFileDiscovery=False),  # domain with the link
    ],
)
def test_link_only_shares_grant_nothing(p):
    assert drive_permission_to_principal(p, NOW) is None


@pytest.mark.parametrize(
    "p",
    [
        perm("user", "a@bank.example", deleted=True),
        perm("user", "a@bank.example", pendingOwner=True),
        perm("user", "a@bank.example", expirationTime="2025-12-31T23:59:59Z"),
        perm("user", "a@bank.example", role="unknownRole"),
        perm("user", None),  # no email
        perm("user", "not-an-email"),
        perm("domain", None, allowFileDiscovery=True),
        {"type": "mystery", "role": "reader"},
    ],
)
def test_invalid_or_inactive_permissions_grant_nothing(p):
    assert drive_permission_to_principal(p, NOW) is None


def test_future_expiration_still_grants():
    p = perm("user", "a@bank.example", expirationTime="2026-06-01T00:00:00Z")
    assert drive_permission_to_principal(p, NOW) == "user:a@bank.example"


def test_acl_is_sorted_and_deduplicated():
    perms = [
        perm("user", "b@bank.example"),
        perm("user", "B@bank.example", role="writer"),
        perm("group", "risk@bank.example"),
        perm("anyone"),  # link-only: dropped
    ]
    assert drive_permissions_to_principals(perms, NOW) == (
        "group:risk@bank.example",
        "user:b@bank.example",
    )


def test_no_readable_permission_means_empty_acl():
    assert drive_permissions_to_principals([], NOW) == ()
    assert drive_permissions_to_principals([perm("anyone")], NOW) == ()
