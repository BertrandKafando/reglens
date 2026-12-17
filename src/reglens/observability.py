"""Request tracing (Langfuse): one trace per question, one span or generation per step.

Recorded after the request from the agent's result (route, timings, token usage, cost,
SQL), so tracing never changes the request path. Disabled unless LANGFUSE_PUBLIC_KEY
and LANGFUSE_SECRET_KEY are set; a tracing failure is logged, never raised.

Logged: the question, the account, sources (ids, not texts), the answer, the SQL, the
guardrail events. Never logged: secrets, document texts. Personal data (e-mails, IBANs,
phone, card and social-security numbers) is masked in every text sent, whatever the
guardrail settings.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Protocol

from reglens.agent.agent import AgentResult
from reglens.config import Settings
from reglens.guardrails.pii import mask

log = logging.getLogger(__name__)


class Tracer(Protocol):
    def record(
        self, question: str, user: str | None, result: AgentResult, session: str | None = None
    ) -> str | None:
        """Record one request; return the trace URL (None when tracing is off).

        `session` (the conversation id) groups the turns of one conversation in
        Langfuse Sessions.
        """
        ...


class NoTracer:
    def record(
        self, question: str, user: str | None, result: AgentResult, session: str | None = None
    ) -> str | None:
        return None


# Spans in the order the agent runs them; generations are recorded with their usage.
_STEPS = ["condense", "route", "embed", "vector_search", "keyword_search", "rerank", "text_to_sql",
          "sql_execute", "generate"]  # fmt: skip
_GENERATION_OF = {
    "condense": "condense",
    "route": "router",
    "text_to_sql": "sql",
    "generate": "answer",
}


class LangfuseTracer:
    def __init__(
        self,
        public_key: str,
        secret_key: str,
        host: str,
        client=None,
        public_url: str | None = None,
    ) -> None:
        self.host, self.public_url = host.rstrip("/"), (public_url or "").rstrip("/")
        if client is None:
            from langfuse import Langfuse

            client = Langfuse(public_key=public_key, secret_key=secret_key, host=host)
        self.client = client

    def record(
        self, question: str, user: str | None, result: AgentResult, session: str | None = None
    ) -> str | None:
        try:
            return self._record(question, user, result, session)
        except Exception:  # tracing must never break a request
            log.warning("tracing failed", exc_info=True)
            return None

    def _record(
        self, question: str, user: str | None, result: AgentResult, session: str | None
    ) -> str:
        answer = result.answer
        trace = self.client.trace(
            name="ask",
            user_id=user or "anonymous",
            session_id=session,
            input={"question": mask(question)},
            output={"status": answer.status.value, "text": mask(answer.text), "sql": answer.sql},
            tags=[
                f"route:{result.route.value}",
                *sorted({f"guardrail:{e.action}" for e in result.guardrails}),
            ],
            metadata={
                "guardrails": [vars(e) for e in result.guardrails],
                "register_allowed": result.register_allowed,
                "sources": [c.chunk_id for c in result.retrieved],
                "citations": [c.chunk_id for c in answer.citations],
            },
        )
        # Rebuild a timeline from the measured durations (steps run one after another).
        total = sum(result.timings_ms.get(s, 0.0) for s in _STEPS)
        cursor = datetime.now(UTC) - timedelta(milliseconds=total)
        for step in _STEPS:
            if step not in result.timings_ms:
                continue
            start, cursor = cursor, cursor + timedelta(milliseconds=result.timings_ms[step])
            gen = result.generations.get(_GENERATION_OF.get(step, ""))
            if gen is None:
                trace.span(name=step, start_time=start, end_time=cursor)
                continue
            output: dict[str, object] = {"text": mask(gen.text)}
            if step == "text_to_sql" and result.sql:
                output |= {"status": result.sql.status, "sql": result.sql.executed_sql}
            trace.generation(
                name=step,
                start_time=start,
                end_time=cursor,
                model=gen.model,
                output=output,
                usage_details={"input": gen.input_tokens, "output": gen.output_tokens},
                cost_details={"total": gen.cost_usd},
                metadata={"cached": gen.cached},
            )
        url = trace.get_trace_url()
        if self.public_url and url.startswith(self.host):
            url = self.public_url + url[len(self.host) :]  # the link is opened by a browser
        return url

    def flush(self) -> None:
        self.client.flush()


def build_tracer(settings: Settings) -> Tracer:
    if not (settings.langfuse_public_key and settings.langfuse_secret_key):
        return NoTracer()
    return LangfuseTracer(
        settings.langfuse_public_key,
        settings.langfuse_secret_key.get_secret_value(),
        settings.langfuse_host,
        public_url=settings.langfuse_public_url,
    )
