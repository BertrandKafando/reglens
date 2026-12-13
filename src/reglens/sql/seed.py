"""Seed the synthetic DORA register of information (SYNTHETIC DATA, fixed seed).

    python -m reglens.sql.seed            # = make seed-register

`generate()` is pure and deterministic: same seed → same rows → same fingerprint. The
five critical providers match the internal documents (corpus/internal/): NimbusCloud,
which hosts mobile banking, has an exit plan drafted but not tested, with a 9-month
transition (above the 6-month target); CoreBank Systems was tested in June 2025.

A provider's criticality is the highest criticality of the business functions its
contracts support (critical function → critical provider), as in the ICT policy.

The read-only role `register_ro` (SELECT on this schema only, read-only transactions,
statement timeout) is created or refreshed by the same command.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
from datetime import UTC, date, datetime, timedelta
from importlib.resources import files
from typing import Any

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

SEED = 2025
SCHEMA = "register"
RANK = {"standard": 0, "important": 1, "critical": 2}

FUNCTIONS = [
    # function_id, name, criticality, owner_department, rto_hours
    ("F01", "Core banking", "critical", "IT Operations", 4),
    ("F02", "Payments and transfers", "critical", "Operations", 2),
    ("F03", "Mobile and online banking", "critical", "Digital", 4),
    ("F04", "Card processing", "critical", "Operations", 4),
    ("F05", "Credit scoring and lending", "important", "Credit", 24),
    ("F06", "AML and KYC screening", "important", "Compliance", 24),
    ("F07", "Regulatory reporting", "important", "Finance", 48),
    ("F08", "Data warehouse and analytics", "important", "Data", 48),
    ("F09", "HR and payroll", "standard", "Human Resources", 72),
    ("F10", "Document management", "standard", "Operations", 72),
]

PAYMENT = "payment_infrastructure"

# The critical providers named in the board memo, with fixed values.
CRITICAL = [
    # id, name, country, type, function, exit status, tested on, transition months
    ("P01", "CoreBank Systems", "FR", "software", "F01", "tested", date(2025, 6, 12), 6),
    ("P02", "NimbusCloud", "IE", "cloud", "F03", "drafted", None, 9),
    ("P03", "PayLink Africa", "SN", PAYMENT, "F02", "tested", date(2025, 3, 20), 4),
    ("P04", "CardNet Processing", "MA", PAYMENT, "F04", "tested", date(2025, 5, 15), 5),
    ("P05", "DataVault Hosting", "CI", "data_centre", "F01", "tested", date(2025, 2, 10), 3),
]

OTHER_PROVIDERS = [
    ("SecureOps Africa", "managed_security"),
    ("ScoreLab Analytics", "software"),
    ("KYC Shield", "software"),
    ("RegReport Pro", "software"),
    ("FiberLink Telecom", "network"),
    ("Sahel Group IT Services", "software"),
    ("CloudNine Storage", "cloud"),
    ("PeopleSoft Payroll Services", "software"),
    ("DocuStore", "cloud"),
    ("NetGuard SOC", "managed_security"),
    ("Insight Data Platform", "cloud"),
    ("Atlas Network Services", "network"),
    ("LedgerSoft", "software"),
    ("Teranga Hosting", "data_centre"),
    ("QuickPrint Mail", "software"),
]
COUNTRIES = ["SN", "CI", "FR", "MA", "IE", "DE", "GB", "NG", "US", "BF"]
SERVICES = {
    "cloud": "cloud hosting and storage",
    "software": "software licence with support",
    "data_centre": "data centre hosting",
    "managed_security": "managed security services",
    "network": "network connectivity",
    "payment_infrastructure": "payment processing infrastructure",
}
ROOT_CAUSES = ["provider_outage", "cyberattack", "software_bug", "human_error", "network"]


def _day(rng: random.Random, start: date, end: date) -> date:
    return start + timedelta(days=rng.randrange((end - start).days))


def generate(seed: int = SEED) -> dict[str, list[dict[str, Any]]]:
    rng = random.Random(seed)
    keys = ("function_id", "name", "criticality", "owner_department", "rto_hours")
    functions = [dict(zip(keys, f, strict=True)) for f in FUNCTIONS]
    crit_of = {f["function_id"]: f["criticality"] for f in functions}
    non_critical = [f["function_id"] for f in functions if f["criticality"] != "critical"]

    providers: list[dict[str, Any]] = []
    contracts: list[dict[str, Any]] = []

    def add_contract(provider_id: str, function_id: str, ptype: str, critical: bool) -> None:
        start = _day(rng, date(2019, 1, 1), date(2024, 6, 30))
        contracts.append(
            {
                "contract_id": f"C{len(contracts) + 1:03d}",
                "provider_id": provider_id,
                "function_id": function_id,
                "service": SERVICES[ptype],
                "start_date": start,
                "end_date": None if rng.random() < 0.6 else start + timedelta(days=365 * 5),
                "annual_cost_eur": round(
                    rng.uniform(250_000, 2_000_000) if critical else rng.uniform(15_000, 400_000),
                    2,
                ),
                "data_location": rng.choice(["SN", "CI", "FR", "IE", "DE"]),
                "sub_outsourcing": rng.random() < 0.35,
                # The ICT policy requires audit rights for critical providers.
                "audit_rights": True if critical else rng.random() < 0.7,
                "termination_notice_days": rng.choice([30, 60, 90, 180]),
            }
        )

    for pid, name, country, ptype, fid, status, tested_on, months in CRITICAL:
        providers.append(
            {
                "provider_id": pid,
                "name": name,
                "country": country,
                "provider_type": ptype,
                "criticality": "critical",
                "intra_group": False,
                "exit_plan_status": status,
                "exit_plan_tested_on": tested_on,
                "exit_transition_months": months,
                "last_review_on": _day(rng, date(2025, 1, 1), date(2025, 10, 1)),
            }
        )
        add_contract(pid, fid, ptype, critical=True)
        if rng.random() < 0.5:
            add_contract(pid, rng.choice(non_critical), ptype, critical=False)

    for n, (name, ptype) in enumerate(OTHER_PROVIDERS, start=len(CRITICAL) + 1):
        pid = f"P{n:02d}"
        supported = rng.sample(non_critical, k=rng.choice([1, 1, 2]))
        criticality = max((crit_of[f] for f in supported), key=RANK.__getitem__)
        weights = [0.3, 0.3, 0.4] if criticality == "important" else [0.8, 0.15, 0.05]
        status = rng.choices(["none", "drafted", "tested"], weights=weights)[0]
        providers.append(
            {
                "provider_id": pid,
                "name": name,
                "country": rng.choice(COUNTRIES),
                "provider_type": ptype,
                "criticality": criticality,
                "intra_group": name.startswith("Sahel Group"),
                "exit_plan_status": status,
                "exit_plan_tested_on": (
                    _day(rng, date(2024, 1, 1), date(2025, 9, 30)) if status == "tested" else None
                ),
                "exit_transition_months": None if status == "none" else rng.randint(2, 12),
                "last_review_on": _day(rng, date(2024, 3, 1), date(2025, 10, 1)),
            }
        )
        for fid in supported:
            add_contract(pid, fid, ptype, critical=False)

    by_function: dict[str, list[str]] = {}
    for c in contracts:
        by_function.setdefault(c["function_id"], []).append(c["provider_id"])

    incidents: list[dict[str, Any]] = []
    for i in range(1, 61):
        fid = rng.choice(sorted(by_function))
        cause = rng.choice(ROOT_CAUSES)
        provider = None if cause == "human_error" else rng.choice(by_function[fid])
        severity = rng.choices(["minor", "significant", "major"], weights=[0.7, 0.22, 0.08])[0]
        detected = datetime(2024, 1, 1, tzinfo=UTC) + timedelta(
            minutes=rng.randrange(2 * 365 * 24 * 60)
        )
        hours = {"minor": (0.5, 8), "significant": (2, 24), "major": (4, 72)}[severity]
        clients = {"minor": (0, 200), "significant": (200, 5_000), "major": (5_000, 60_000)}
        incidents.append(
            {
                "incident_id": f"INC-{i:03d}",
                "provider_id": provider,
                "function_id": fid,
                "detected_at": detected,
                "resolved_at": (
                    None
                    if i in (17, 53)  # two incidents still open
                    else detected + timedelta(hours=round(rng.uniform(*hours), 1))
                ),
                "severity": severity,
                "clients_affected": rng.randint(*clients[severity]),
                "reported_to_authority": severity == "major",
                "root_cause": cause,
            }
        )

    return {
        "business_functions": functions,
        "ict_providers": providers,
        "contracts": contracts,
        "incidents": incidents,
    }


def fingerprint(data: dict[str, list[dict[str, Any]]]) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def load(conn: psycopg.Connection, data: dict[str, list[dict[str, Any]]], schema: str) -> None:
    if not re.fullmatch(r"[a-z_][a-z0-9_]*", schema):
        raise ValueError(f"invalid schema name: {schema!r}")
    ddl = files("reglens.sql").joinpath("schema.sql").read_text(encoding="utf-8")
    with conn.transaction():
        conn.execute(ddl.replace("{schema}", schema))
        for table, rows in data.items():  # dict order = foreign-key order
            columns = list(rows[0])
            query = sql.SQL("INSERT INTO {}.{} ({}) VALUES ({})").format(
                sql.Identifier(schema),
                sql.Identifier(table),
                sql.SQL(", ").join(map(sql.Identifier, columns)),
                sql.SQL(", ").join(sql.Placeholder() * len(columns)),
            )
            with conn.cursor() as cur:
                cur.executemany(query, [tuple(r[c] for c in columns) for r in rows])


def ensure_readonly_role(
    conn: psycopg.Connection, readonly_url: str, schema: str, timeout_ms: int
) -> str:
    """Create or refresh the role used by text-to-SQL: SELECT on `schema` only.

    Read-only by construction: no privilege but USAGE + SELECT on this schema, every
    transaction read-only by default, statement timeout, no access to `public`.
    """
    info = conninfo_to_dict(readonly_url)
    role, password = info.get("user"), info.get("password")
    if not role or not password:
        raise ValueError("SQL_READONLY_URL must contain a user and a password")
    ident = sql.Identifier(role)
    with conn.transaction():
        exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone()
        verb = "ALTER" if exists else "CREATE"
        conn.execute(
            sql.SQL(
                verb + " ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT "
                "NOREPLICATION NOBYPASSRLS PASSWORD {}"
            ).format(ident, sql.Literal(password))
        )
        conn.execute(sql.SQL("REVOKE ALL ON SCHEMA public FROM {}").format(ident))
        conn.execute(
            sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(sql.Identifier(schema), ident)
        )
        conn.execute(
            sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}").format(
                sql.Identifier(schema), ident
            )
        )
        conn.execute(sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(ident))
        conn.execute(
            sql.SQL("ALTER ROLE {} SET statement_timeout = {}").format(
                ident, sql.Literal(f"{int(timeout_ms)}ms")
            )
        )
        conn.execute(
            sql.SQL("ALTER ROLE {} SET search_path = {}").format(ident, sql.Identifier(schema))
        )
    return role


def main(argv: list[str] | None = None) -> int:
    from reglens.config import get_settings

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=SEED)
    args = parser.parse_args(argv)
    settings = get_settings()
    data = generate(args.seed)
    with psycopg.connect(settings.database_url, autocommit=True) as conn:
        load(conn, data, SCHEMA)
        role = ensure_readonly_role(
            conn, settings.sql_readonly_url, SCHEMA, settings.sql_statement_timeout_ms
        )
    counts = ", ".join(f"{t}={len(r)}" for t, r in data.items())
    print(f"register seeded (SYNTHETIC, seed {args.seed}): {counts}")
    print(f"fingerprint: {fingerprint(data)}; read-only role: {role}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
