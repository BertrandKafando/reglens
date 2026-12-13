from reglens.sql.seed import RANK, fingerprint, generate


def test_generation_is_deterministic():
    assert fingerprint(generate()) == fingerprint(generate())
    assert fingerprint(generate(1)) != fingerprint(generate())


def test_matches_the_board_memo():
    providers = {p["name"]: p for p in generate()["ict_providers"]}
    critical = [p for p in providers.values() if p["criticality"] == "critical"]
    assert len(critical) == 5
    assert sum(p["exit_plan_status"] == "tested" for p in critical) == 4
    nimbus = providers["NimbusCloud"]
    assert (nimbus["exit_plan_status"], nimbus["exit_transition_months"]) == ("drafted", 9)
    assert str(providers["CoreBank Systems"]["exit_plan_tested_on"]).startswith("2025-06")


def test_provider_criticality_follows_the_functions_it_supports():
    data = generate()
    crit = {f["function_id"]: f["criticality"] for f in data["business_functions"]}
    supported: dict[str, list[str]] = {}
    for c in data["contracts"]:
        supported.setdefault(c["provider_id"], []).append(crit[c["function_id"]])
    for p in data["ict_providers"]:
        expected = max(supported[p["provider_id"]], key=RANK.__getitem__)
        assert p["criticality"] == expected, p["name"]


def test_rows_satisfy_the_schema_checks():
    data = generate()
    for p in data["ict_providers"]:
        assert (p["exit_plan_status"] == "tested") == (p["exit_plan_tested_on"] is not None)
        assert (p["exit_plan_status"] == "none") == (p["exit_transition_months"] is None)
    critical_ids = {
        p["provider_id"] for p in data["ict_providers"] if p["criticality"] == "critical"
    }
    for c in data["contracts"]:
        assert c["end_date"] is None or c["end_date"] > c["start_date"]
        if c["provider_id"] in critical_ids and c["function_id"] <= "F04":
            assert c["audit_rights"]  # required by the ICT policy
    for i in data["incidents"]:
        assert i["resolved_at"] is None or i["resolved_at"] >= i["detected_at"]
        assert i["reported_to_authority"] == (i["severity"] == "major")
