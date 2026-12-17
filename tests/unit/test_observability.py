from reglens.agent.agent import run_agent
from reglens.config import Settings
from reglens.generation.fake import FakeClient
from reglens.observability import LangfuseTracer, NoTracer, build_tracer
from tests.unit.test_agent import MIXED, Calls


class FakeTrace:
    def __init__(self, **kwargs):
        self.kwargs, self.spans, self.generations = kwargs, [], []

    def span(self, **kwargs):
        self.spans.append(kwargs)

    def generation(self, **kwargs):
        self.generations.append(kwargs)

    def get_trace_url(self):
        return "http://localhost:3000/trace/1"


class FakeLangfuse:
    def __init__(self):
        self.traces = []

    def trace(self, **kwargs):
        self.traces.append(FakeTrace(**kwargs))
        return self.traces[-1]


def mixed_result():
    calls = Calls()
    return run_agent(MIXED, ("anyone",), True, calls.retrieve, calls.run_sql, FakeClient())


def test_tracing_is_off_without_keys():
    assert isinstance(build_tracer(Settings(_env_file=None)), NoTracer)
    assert NoTracer().record("q", None, mixed_result()) is None


def test_one_trace_per_request_with_steps_in_order():
    fake = FakeLangfuse()
    url = LangfuseTracer("pk", "sk", "http://x", client=fake).record(
        MIXED, "alice@example.com", mixed_result(), session="conv-1"
    )
    assert url == "http://localhost:3000/trace/1"
    [trace] = fake.traces
    assert trace.kwargs["user_id"] == "alice@example.com"
    assert trace.kwargs["session_id"] == "conv-1"  # Langfuse Sessions = conversations
    assert trace.kwargs["tags"] == ["route:both"]
    assert trace.kwargs["output"]["sql"].endswith("LIMIT 100")
    assert [g["name"] for g in trace.generations] == ["route", "text_to_sql", "generate"]
    assert [s["name"] for s in trace.spans] == ["embed", "sql_execute"]
    starts = [x["start_time"] for x in trace.generations]
    assert starts == sorted(starts)
    sql_step = trace.generations[1]
    assert sql_step["output"]["status"] == "answered"
    assert sql_step["usage_details"]["input"] > 0


def test_tracing_failure_never_breaks_the_request():
    class Broken:
        def trace(self, **kwargs):
            raise ConnectionError("langfuse down")

    tracer = LangfuseTracer("pk", "sk", "http://x", client=Broken())
    assert tracer.record("q", None, mixed_result()) is None


def test_trace_link_uses_the_browser_address():
    fake = FakeLangfuse()
    # In Docker the API reaches Langfuse as http://langfuse:3000; a browser cannot.
    tracer = LangfuseTracer(
        "pk", "sk", "http://localhost:3000", client=fake, public_url="http://lf.example:8000/"
    )
    assert tracer.record(MIXED, None, mixed_result()) == "http://lf.example:8000/trace/1"
    same = LangfuseTracer("pk", "sk", "http://localhost:3000", client=FakeLangfuse())
    assert same.record(MIXED, None, mixed_result()) == "http://localhost:3000/trace/1"


def test_traces_never_carry_personal_data():
    calls = Calls()
    result = run_agent(
        MIXED + " Contact me at eve@bank.example",
        ("anyone",),
        True,
        calls.retrieve,
        calls.run_sql,
        FakeClient(),
    )
    fake = FakeLangfuse()
    LangfuseTracer("pk", "sk", "http://x", client=fake).record(
        "Contact me at eve@bank.example or 06 12 34 56 78", "alice@example.com", result
    )
    [trace] = fake.traces
    sent = str(trace.kwargs["input"]) + str(trace.kwargs["output"]) + str(trace.generations)
    assert "eve@bank.example" not in sent and "06 12 34 56 78" not in sent
    assert "guardrail:redacted" in trace.kwargs["tags"]
    assert trace.kwargs["metadata"]["guardrails"][0]["rule"] == "pii.email"
