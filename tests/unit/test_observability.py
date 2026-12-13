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
        MIXED, "alice@example.com", mixed_result()
    )
    assert url == "http://localhost:3000/trace/1"
    [trace] = fake.traces
    assert trace.kwargs["user_id"] == "alice@example.com"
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
