"""Accounts, login sessions and saved conversations.

Accounts are created by the administrator only (`python -m reglens.auth.admin`), never
by self-registration. An account works only if its e-mail is also in the directory
(config/groups.yaml), which still gives the groups: deny by default.
"""
