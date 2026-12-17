"""FastAPI app. Run: uv run uvicorn reglens.api.app:app --port 8080

Identity: the logged-in account (session cookie set by POST /auth/login; accounts are
created by the administrator). Its e-mail gives the principals through the static
directory; retrieval filters in SQL, and the SQL tool only runs for the directory's
register_readers. Every route but /health, /metrics and /auth/login needs a session.

Conversations are saved per account; a follow-up question is rewritten from the last
turns before routing and retrieval. Another account's conversation is "not found".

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
import logging
import os
import queue
import threading
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any

import anyio
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from reglens.agent.agent import AgentResult, Emit, run_agent
from reglens.agent.followup import HistoryTurn
from reglens.api.metrics import Metrics
from reglens.api.models import (
    AskRequest,
    AskResponse,
    ConversationDetail,
    ConversationOut,
    GenerationStats,
    GuardrailEventOut,
    Health,
    LoginRequest,
    Me,
    SqlResultOut,
    TurnOut,
)
from reglens.api.services import Services
from reglens.auth.service import LoginFailed, TooManyAttempts
from reglens.auth.store import Account
from reglens.generation.base import BudgetExceeded
from reglens.guardrails import GuardrailSettings
from reglens.retrieval.access import UnknownUser, caller_principals, can_query_register
from reglens.schemas import DISCLAIMER, Principal, RetrievedChunk
from reglens.sql.text_to_sql import SqlOutcome

_DONE = object()
log = logging.getLogger(__name__)
COOKIE = "reglens_session"
TITLE_CHARS = 80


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


def _services(request: Request) -> Services:
    if request.app.state.services is None:  # built lazily: models load on first use
        from reglens.api.services import build_services
        from reglens.config import get_settings

        request.app.state.services = build_services(get_settings())
    return request.app.state.services


def _current_account(request: Request) -> Account:
    found = _services(request).auth.account(request.cookies.get(COOKIE))
    if found is None:
        raise HTTPException(status_code=401, detail="not logged in")
    return found


# Every route that takes this needs a valid session cookie (else 401).
CurrentAccount = Annotated[Account, Depends(_current_account)]


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Real deployment (no injected services): build them and load the models before
    serving, so the first question does not pay for loading bge-m3 and the re-ranker."""
    if app.state.services is None:
        from reglens.config import get_settings

        if get_settings().warmup_models:
            await anyio.to_thread.run_sync(_warm_up, app)
    yield


def _warm_up(app: FastAPI) -> None:
    from reglens.api.services import build_services
    from reglens.config import get_settings

    services = build_services(get_settings())
    warm_up = getattr(services.search, "warm_up", None)
    if warm_up:
        log.warning("models loaded in %.1f s", warm_up())
    app.state.services = services


def create_app(services: Services | None = None, web_dist: str | Path | None = None) -> FastAPI:
    app = FastAPI(
        title="RegLens API",
        version="0.1.0",
        description=f"RAG copilot on financial regulation. {DISCLAIMER}",
        lifespan=_lifespan,
    )
    app.state.services = services
    metrics = app.state.metrics = Metrics()

    svc = _services

    def principals_of(s: Services, acc: Account) -> tuple[Principal, ...]:
        try:
            return caller_principals(acc.email, s.directory)
        except UnknownUser as e:  # removed from the directory since login: deny
            raise HTTPException(status_code=401, detail="not logged in") from e

    def history_of(s: Services, acc: Account, conversation_id: str | None) -> list[HistoryTurn]:
        if conversation_id is None:
            return []
        turns = s.store.turns(acc.id, conversation_id)
        if turns is None:
            raise HTTPException(status_code=404, detail="conversation not found")
        last = turns[-s.settings.history_turns :] if s.settings.history_turns else []
        return [
            HistoryTurn(question=t.question, answer=str(t.response["answer"]["text"])) for t in last
        ]

    def run(
        s: Services,
        acc: Account,
        body: AskRequest,
        history: list[HistoryTurn],
        emit: Emit | None = None,
    ) -> AskResponse:
        principals = principals_of(s, acc)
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
            history=history,
            guardrails=GuardrailSettings(
                injection=s.settings.guardrail_injection,
                grounding=s.settings.guardrail_grounding,
                pii=s.settings.guardrail_pii,
            ),
            **({"emit": emit} if emit else {}),
        )
        stats = {
            step: GenerationStats(**g.model_dump(exclude={"text"}))
            for step, g in result.generations.items()
        }
        metrics.observe_answer(result.route.value, result.answer.status.value, stats)
        for event in result.guardrails:
            metrics.inc(
                "reglens_guardrail_events_total",
                "Guardrail actions by rule and action.",
                rule=event.rule,
                action=event.action,
            )
        # The turn goes in the given conversation, or a new one titled by the question.
        cid = body.conversation_id or s.store.create_conversation(
            acc.id, " ".join(body.question.split())[:TITLE_CHARS]
        )
        response = AskResponse(
            answer=result.answer,
            route=result.route.value,
            retrieved=result.retrieved,
            principals=list(principals),
            register_allowed=allowed,
            sql=sql_out(result.sql),
            timings_ms=result.timings_ms,
            generation=stats.get("answer"),
            generations=stats,
            trace_url=s.tracer.record(body.question, acc.email, result, session=cid),
            guardrails=[GuardrailEventOut(**vars(e)) for e in result.guardrails],
            standalone_question=(result.standalone if result.standalone != body.question else None),
        )
        response.conversation_id = cid
        s.store.add_turn(
            acc.id, cid, body.question, result.standalone, response.model_dump(mode="json")
        )
        return response

    @app.get("/health", response_model=Health)
    def health(request: Request) -> Health:
        return Health(status="ok", generator=svc(request).llm.name)

    def me_of(s: Services, acc: Account) -> Me:
        principals = principals_of(s, acc)
        allowed = s.run_sql is not None and can_query_register(principals, s.directory)
        return Me(email=acc.email, name=acc.name, register_allowed=allowed)

    @app.post("/auth/login", response_model=Me)
    def login(body: LoginRequest, request: Request, response: Response) -> Me:
        s = svc(request)
        try:
            token, acc = s.auth.login(body.email, body.password)
        except TooManyAttempts as e:
            metrics.inc("reglens_logins_total", "Login attempts by outcome.", outcome="locked")
            raise HTTPException(
                status_code=429, detail="too many failed attempts, try again later"
            ) from e
        except LoginFailed as e:
            metrics.inc("reglens_logins_total", "Login attempts by outcome.", outcome="failed")
            raise HTTPException(status_code=401, detail="invalid e-mail or password") from e
        metrics.inc("reglens_logins_total", "Login attempts by outcome.", outcome="ok")
        response.set_cookie(
            COOKIE,
            token,
            max_age=int(s.settings.session_ttl_hours * 3600),
            httponly=True,
            samesite="strict",
            secure=s.settings.cookie_secure,
            path="/",
        )
        return me_of(s, acc)

    @app.post("/auth/logout", status_code=204)
    def logout(request: Request, response: Response) -> None:
        svc(request).auth.logout(request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE, path="/")

    @app.get("/auth/me", response_model=Me)
    def me(request: Request, acc: CurrentAccount) -> Me:
        return me_of(svc(request), acc)

    @app.get("/conversations", response_model=list[ConversationOut])
    def conversations(request: Request, acc: CurrentAccount) -> list[ConversationOut]:
        return [
            ConversationOut(**c.model_dump()) for c in svc(request).store.list_conversations(acc.id)
        ]

    @app.get("/conversations/{conversation_id}", response_model=ConversationDetail)
    def conversation(
        conversation_id: str, request: Request, acc: CurrentAccount
    ) -> ConversationDetail:
        s = svc(request)
        summary = next(
            (c for c in s.store.list_conversations(acc.id) if c.id == conversation_id), None
        )
        turns = s.store.turns(acc.id, conversation_id)
        if summary is None or turns is None:
            raise HTTPException(status_code=404, detail="conversation not found")
        return ConversationDetail(
            **summary.model_dump(),
            turns=[
                TurnOut(
                    question=t.question,
                    response=AskResponse.model_validate(t.response),
                    created_at=t.created_at,
                )
                for t in turns
            ],
        )

    @app.delete("/conversations/{conversation_id}", status_code=204)
    def delete_conversation(conversation_id: str, request: Request, acc: CurrentAccount) -> None:
        if not svc(request).store.delete_conversation(acc.id, conversation_id):
            raise HTTPException(status_code=404, detail="conversation not found")

    @app.post("/ask", response_model=AskResponse)
    def ask(body: AskRequest, request: Request, acc: CurrentAccount) -> AskResponse:
        s = svc(request)
        history = history_of(s, acc, body.conversation_id)
        try:
            return run(s, acc, body, history)
        except BudgetExceeded as e:
            raise HTTPException(status_code=503, detail=str(e)) from e

    @app.post(
        "/ask/stream",
        response_class=StreamingResponse,
        responses={200: {"content": {"text/event-stream": {}}}},
    )
    def ask_stream(body: AskRequest, request: Request, acc: CurrentAccount) -> StreamingResponse:
        s = svc(request)
        # Errors before the stream starts: 401 (no session), 404 (not your conversation).
        principals_of(s, acc)
        history = history_of(s, acc, body.conversation_id)
        events: queue.Queue[Any] = queue.Queue()

        def emit(event: str, payload: object) -> None:
            if event == "retrieved":
                payload = [c.model_dump(mode="json") for c in payload]  # type: ignore[union-attr]
            elif event == "sql":
                payload = sql_out(payload).model_dump(mode="json")  # type: ignore[arg-type,union-attr]
            events.put(sse(event, payload))

        def worker() -> None:
            try:
                response = run(s, acc, body, history, emit)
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
    def article(chunk_id: str, request: Request, acc: CurrentAccount) -> RetrievedChunk:
        s = svc(request)
        chunk = s.search.get_chunk(chunk_id, principals_of(s, acc))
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
