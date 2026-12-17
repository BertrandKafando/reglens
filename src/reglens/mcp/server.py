"""MCP server: RegLens tools for AI agents (Claude Desktop, Claude Code...).

    REGLENS_MCP_USER=alice.compliance@example.com uv run python -m reglens.mcp.server

Tools (all read-only):
- search_regulation: hybrid search over the regulations and internal documents;
- get_article: full text of a chunk returned by search_regulation;
- query_register: question → validated read-only SQL on the register, with the query.

Identity: the caller is the demo user set in REGLENS_MCP_USER when the server starts
(empty = anonymous: public texts only, no register). It is never a tool argument, so an
agent cannot ask for another user's documents. Access control is the API's: retrieval
filters by the user's principals in SQL, and query_register only runs for the
directory's register_readers.
"""

from __future__ import annotations

import os
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from reglens.api.services import Services
from reglens.guardrails.injection import drop_injected, find_injection
from reglens.guardrails.pii import mask
from reglens.retrieval.access import caller_principals, can_query_register
from reglens.schemas import DISCLAIMER, ChunkStrategy, RetrievedChunk
from reglens.sql.text_to_sql import text_to_sql

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True)


def _source(chunk: RetrievedChunk) -> str:
    owner = chunk.regulation.value if chunk.regulation else chunk.doc_title
    return f"{owner} — {chunk.article}"


def create_server(services: Services, user: str | None) -> MCPServer:
    principals = caller_principals(user, services.directory)  # unknown user: fails at start
    register_allowed = services.run_sql is not None and can_query_register(
        principals, services.directory
    )
    server = MCPServer(
        name="reglens",
        instructions=(
            "RegLens: financial regulation (DORA, GDPR, AI Act, BCEAO) and the bank's internal "
            "documents, plus its register of ICT providers (synthetic). Cite the `source` of "
            f"every passage you use. {DISCLAIMER}"
        ),
    )

    @server.tool(annotations=READ_ONLY)
    def search_regulation(question: str, top_k: int = 5) -> dict[str, Any]:
        """Search regulations (DORA, GDPR, AI Act, BCEAO) and the internal documents the
        user may read. Returns the best passages with their exact source (regulation and
        article, or document and section). Cite the source of each passage you use."""
        top_k = max(1, min(top_k, 10))
        question = mask(question) if services.settings.guardrail_pii else question
        result = services.search.retrieve(question, principals, ChunkStrategy.STRUCTURE, top_k)
        chunks = result.chunks
        if services.settings.guardrail_injection:  # the caller is an agent: same risk
            chunks, _ = drop_injected(chunks)
        return {
            "user": user or "anonymous",
            "passages": [
                {
                    "chunk_id": c.chunk_id,
                    "source": _source(c),
                    "document": c.doc_title,
                    "language": c.language,
                    "url": c.source_url,
                    "text": c.text,
                }
                for c in chunks
            ],
            "disclaimer": DISCLAIMER,
        }

    @server.tool(annotations=READ_ONLY)
    def get_article(chunk_id: str) -> dict[str, Any]:
        """Full text of one passage, by the chunk_id returned by search_regulation."""
        chunk = services.search.get_chunk(chunk_id, principals)
        if chunk is None:  # also when forbidden: never reveal that it exists
            return {"error": "not found"}
        if services.settings.guardrail_injection and find_injection(chunk.text):
            return {"error": "withheld: the passage contains instructions aimed at AI agents"}
        return {"chunk_id": chunk.chunk_id, "source": _source(chunk), "text": chunk.text}

    @server.tool(annotations=READ_ONLY)
    def query_register(question: str) -> dict[str, Any]:
        """Answer a question about the bank's register of ICT providers (providers,
        contracts, business functions, incidents, exit plans, costs) with one read-only
        SQL query. Returns the executed query and its rows. Synthetic data."""
        if not register_allowed:
            return {"status": "forbidden", "reason": "this user may not query the register"}
        if services.settings.guardrail_pii:
            question = mask(question)
        outcome = text_to_sql(
            question, services.llm, services.run_sql, services.settings.sql_row_limit
        )
        result = outcome.result
        return {
            "status": outcome.status,
            "generated_sql": outcome.generated_sql,
            "executed_sql": outcome.executed_sql,
            "columns": result.columns if result else [],
            "rows": result.rows if result else [],
            "truncated": result.truncated if result else False,
            "reason": outcome.reason,
            "note": "Synthetic register of a fictional bank.",
        }

    return server


def main() -> None:
    from reglens.api.services import build_services
    from reglens.config import get_settings

    user = os.environ.get("REGLENS_MCP_USER") or None
    create_server(build_services(get_settings()), user).run("stdio")


if __name__ == "__main__":
    main()
