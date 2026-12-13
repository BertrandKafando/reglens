from reglens.config import Settings


def test_safe_defaults(monkeypatch):
    for var in ("GENERATOR", "LLM_BUDGET_USD", "LLM_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    s = Settings(_env_file=None)
    assert s.generator == "fake"  # no paid call by default
    assert s.llm_budget_usd == 0.0
    assert s.temperature == 0.0


def test_secret_not_leaked_in_repr(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "sk-super-secret")
    s = Settings(_env_file=None)
    assert "sk-super-secret" not in repr(s)
