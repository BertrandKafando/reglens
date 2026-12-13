"""FastAPI app. Run: uv run uvicorn reglens.api.app:app --port 8080

Access control is not done here: the API only turns the demo user into principals
(static directory) and passes them to the agent; retrieval filters in SQL, and the SQL
tool only runs for the directory's register_readers.

POST /ask returns the whole answer; POST /ask/stream returns the same answer as
Server-Sent Events, step by step:
    route → retrieved → sql → token… → answer   (or error)
The final `answer` event carries the full AskResponse; it is the authoritative answer
(streamed tokens may be replaced, e.g. by INSUFFICIENT_EVIDENCE when nothing is cited).

Every route also answers under /api (what the web chat calls), and the built web chat
(web/dist, or REGLENS_WEB_DIST) is served at / when it exists: one process in compose.
"""

from __future__ import annotations

import json
import os
import queue
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from reglens.agent.agent import AgentResult, Emit, run_agent
from reglens.api.metrics import Metrics
from reglens.api.models import (
    AskRequest,
    AskResponse,
    DemoUserOut,
    GenerationStats,
    Health,
    SqlResultOut,
)
from reglens.api.services import Services
from reglens.generation.base import BudgetExceeded
from reglens.retrieval.access import UnknownUser, caller_principals, can_query_register
from reglens.schemas import DISCLAIMER, Principal, RetrievedChunk
from reglens.sql.text_to_sql import SqlOutcome

_DONE = object()


def sql_out(outcome: SqlOutcome | None) -> SqlResultOut | None:
    if outcome is None:
        return None
    result = outcome.result
    return SqlResultOut(
        status=outcome.status,
        generated_sql=outcome.generated_sql,
        executed_sql=outcome.executed_sql,
        columns=result.columns if result else [],
        rows=result.rows if result else [],
        truncated=result.truncated if result else False,
        reason=outcome.reason,
    )


def sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


class StripApiPrefix:
    """Serve /api/x as /x, so the web chat's paths work without a proxy."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            path: str = scope["path"]
            if path == "/api" or path.startswith("/api/"):
                scope = {**scope, "path": path[4:] or "/", "raw_path": None}
        await self.app(scope, receive, send)


class RecordMetrics:
    """Request count and latency by route template, timed until the last body chunk."""

    def __init__(self, app: ASGIApp, metrics: Metrics) -> None:
        self.app, self.metrics = app, metrics

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        start, status = time.perf_counter(), 500

        async def wrapped(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, wrapped)
        finally:
            route = scope.get("route")
            path = getattr(route, "path", None) or ("static" if status < 400 else "unmatched")
            self.metrics.observe_request(scope["method"], path, status, time.perf_counter() - start)


def create_app(services: Services | None = None, web_dist: str | Path | None = None) -> FastAPI:
    app = FastAPI(
        title="RegLens API",
        version="0.1.0",
        description=f"RAG copilot on financial regulation. {DISCLAIMER}",
    )
    app.state.services = services
    metrics = app.state.metrics = Metrics()

    def svc(request: Request) -> Services:
        if request.app.state.services is None:  # built lazily: models load on first use
            from reglens.api.services import build_services
            from reglens.config import get_settings

            request.app.state.services = build_services(get_settings())
        return request.app.state.services

    def principals_for(s: Services, user: str | None) -> tuple[Principal, ...]:
        try:
            return caller_principals(user, s.directory)
        except UnknownUser as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    def run(s: Services, body: AskRequest, emit: Emit | None = None) -> AskResponse:
        principals = principals_for(s, body.user)
        allowed = s.run_sql is not None and can_query_register(principals, s.directory)
        result: AgentResult = run_agent(
            body.question,
            principals,
            allowed,
            s.search.retrieve,
            s.run_sql or _no_sql,
            s.llm,
            strategy=body.strategy,
            top_k=body.top_k,
            row_limit=s.settings.sql_row_limit,
            temperature=s.settings.temperature,
            **({"emit": emit} if emit else {}),
        )
        stats = {
            step: GenerationStats(**g.model_dump(exclude={"text"}))
            for step, g in result.generations.items()
        }
        metrics.observe_answer(result.route.value, result.answer.status.value, stats)
        return AskResponse(
            answer=result.answer,
            route=result.route.value,
            retrieved=result.retrieved,
            principals=list(principals),
            register_allowed=allowed,
            sql=sql_out(result.sql),
            timings_ms=result.timings_ms,
            generation=stats.get("answer"),
            generations=stats,
            trace_url=s.tracer.record(body.question, body.user, result),
        )

    @app.get("/health", response_model=Health)
    def health(request: Request) -> Health:
        return Health(status="ok", generator=svc(request).llm.name)

    @app.get("/users", response_model=list[DemoUserOut])
    def users(request: Request) -> list[DemoUserOut]:
        s = svc(request)
        listed = [DemoUserOut(email=e, name=u.name) for e, u in s.directory.users.items()]
        return [DemoUserOut(email=None, name="Anonymous (public texts only)"), *listed]

    @app.post("/ask", response_model=AskResponse)
    def ask(body: AskRequest, request: Request) -> AskResponse:
        try:
            return run(svc(request), body)
        except BudgetExceeded as e:
            raise HTTPException(status_code=503, detail=str(e)) from e

    @app.post(
        "/ask/stream",
        response_class=StreamingResponse,
        responses={200: {"content": {"text/event-stream": {}}}},
    )
    def ask_stream(body: AskRequest, request: Request) -> StreamingResponse:
        s = svc(request)
        principals_for(s, body.user)  # unknown user → 400 before the stream starts
        events: queue.Queue[Any] = queue.Queue()

        def emit(event: str, payload: object) -> None:
            if event == "retrieved":
                payload = [c.model_dump(mode="json") for c in payload]  # type: ignore[union-attr]
            elif event == "sql":
                payload = sql_out(payload).model_dump(mode="json")  # type: ignore[arg-type,union-attr]
            events.put(sse(event, payload))

        def worker() -> None:
            try:
                response = run(s, body, emit)
                events.put(sse("answer", response.model_dump(mode="json")))
            except BudgetExceeded as e:
                events.put(sse("error", {"status": 503, "detail": str(e)}))
            except Exception:  # never leak internals to the client
                events.put(sse("error", {"status": 500, "detail": "internal error"}))
                raise
            finally:
                events.put(_DONE)

        threading.Thread(target=worker, daemon=True).start()

        def stream() -> Iterator[str]:
            while (item := events.get()) is not _DONE:
                yield item

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/metrics", response_class=PlainTextResponse, include_in_schema=False)
    def prometheus() -> PlainTextResponse:
        return PlainTextResponse(metrics.render(), media_type="text/plain; version=0.0.4")

    @app.get("/articles/{chunk_id:path}", response_model=RetrievedChunk)
    def article(chunk_id: str, request: Request, user: str | None = Query(None)) -> RetrievedChunk:
        s = svc(request)
        chunk = s.search.get_chunk(chunk_id, principals_for(s, user))
        if chunk is None:  # 404 also when forbidden: never reveal that a chunk exists
            raise HTTPException(status_code=404, detail="not found")
        return chunk

    if web_dist and Path(web_dist, "index.html").is_file():
        # Mounted last: API routes match first, everything else is the web chat.
        app.mount("/", StaticFiles(directory=web_dist, html=True), name="web")
    app.add_middleware(RecordMetrics, metrics=metrics)
    app.add_middleware(StripApiPrefix)  # outermost: the others see the stripped path
    return app


def _no_sql(_validated):  # never called: run_agent only runs SQL when allowed
    raise RuntimeError("SQL tool unavailable")


app = create_app(web_dist=os.environ.get("REGLENS_WEB_DIST", "web/dist"))
