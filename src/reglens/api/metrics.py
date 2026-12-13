"""In-process metrics in the Prometheus text format (GET /metrics), no extra dependency.

Per process, reset on restart: enough for a demo and a scrape. Labels stay low
cardinality (route template, status code, step, model): never a question or a user.
"""

from __future__ import annotations

import threading
from collections import defaultdict
from collections.abc import Mapping

# Upper bounds (seconds) of the request latency histogram. Retrieval with the CPU
# re-ranker takes tens of seconds, hence the long tail.
BUCKETS = (0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120)

Labels = tuple[tuple[str, str], ...]


def _labels(labels: Labels) -> str:
    if not labels:
        return ""
    body = ",".join(
        f'{k}="{v.replace(chr(92), chr(92) * 2).replace(chr(34), chr(92) + chr(34))}"'
        for k, v in labels
    )
    return "{" + body + "}"


def _num(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else repr(float(v))


class Metrics:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: dict[str, dict[Labels, float]] = defaultdict(lambda: defaultdict(float))
        self._hist: dict[Labels, list[float]] = {}  # bucket counts + [sum, count]
        self._help: dict[str, str] = {}

    def inc(self, name: str, help_: str, value: float = 1.0, **labels: str) -> None:
        with self._lock:
            self._help[name] = help_
            self._counters[name][tuple(sorted(labels.items()))] += value

    def observe_request(self, method: str, path: str, status: int, seconds: float) -> None:
        self.inc(
            "reglens_http_requests_total",
            "HTTP requests by route template and status code.",
            method=method,
            path=path,
            status=str(status),
        )
        key = (("method", method), ("path", path))
        with self._lock:
            h = self._hist.setdefault(key, [0.0] * (len(BUCKETS) + 2))
            for i, bound in enumerate(BUCKETS):
                if seconds <= bound:
                    h[i] += 1
            h[-2] += seconds
            h[-1] += 1

    def observe_answer(
        self, route: str, status: str, generations: Mapping[str, object] | None = None
    ) -> None:
        self.inc(
            "reglens_answers_total",
            "Answers by agent route and status.",
            route=route,
            status=status,
        )
        for step, g in (generations or {}).items():
            model = str(getattr(g, "model", ""))
            self.inc(
                "reglens_llm_calls_total", "LLM calls by step and model.", step=step, model=model
            )
            for kind in ("input", "output"):
                self.inc(
                    "reglens_llm_tokens_total",
                    "LLM tokens by step, model and kind.",
                    float(getattr(g, f"{kind}_tokens", 0) or 0),
                    step=step,
                    model=model,
                    kind=kind,
                )
            self.inc(
                "reglens_llm_cost_usd_total",
                "LLM spend in USD (0 for cached and self-hosted calls).",
                float(getattr(g, "cost_usd", 0) or 0),
                step=step,
                model=model,
            )

    def render(self) -> str:
        lines: list[str] = []
        with self._lock:
            for name in sorted(self._counters):
                lines += [f"# HELP {name} {self._help[name]}", f"# TYPE {name} counter"]
                for labels, value in sorted(self._counters[name].items()):
                    lines.append(f"{name}{_labels(labels)} {_num(value)}")
            if self._hist:
                name = "reglens_http_request_duration_seconds"
                lines += [
                    f"# HELP {name} HTTP request latency (streamed: until the last event).",
                    f"# TYPE {name} histogram",
                ]
                for labels, h in sorted(self._hist.items()):
                    for i, bound in enumerate(BUCKETS):
                        le = (*labels, ("le", _num(bound)))
                        lines.append(f"{name}_bucket{_labels(le)} {_num(h[i])}")
                    lines.append(f"{name}_bucket{_labels((*labels, ('le', '+Inf')))} {_num(h[-1])}")
                    lines.append(f"{name}_sum{_labels(labels)} {_num(h[-2])}")
                    lines.append(f"{name}_count{_labels(labels)} {_num(h[-1])}")
        return "\n".join(lines) + "\n"
