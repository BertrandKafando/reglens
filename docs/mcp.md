# RegLens as an MCP server

RegLens exposes three read-only tools over the Model Context Protocol, so an AI agent
(Claude Desktop, Claude Code, any MCP client) can use them:

| Tool | What it does |
|---|---|
| `search_regulation(question, top_k=5)` | Hybrid search (vector + full-text, re-ranked) over DORA, GDPR, AI Act, BCEAO and the internal documents the user may read. Each passage comes with its exact source (regulation + article, or document + section). |
| `get_article(chunk_id)` | Full text of a passage returned by `search_regulation`. |
| `query_register(question)` | Question → one SQL query on the synthetic register of ICT providers, validated (single SELECT, allowlisted tables, forced LIMIT) and run with the read-only role. Returns the executed query and its rows. |

## Identity and access

The user is fixed when the server starts, with `REGLENS_MCP_USER` (a user of the
directory, `config/groups.yaml` or the file in `GROUPS_PATH`). It is never a tool
argument: an agent cannot ask for another user's documents. Empty = anonymous: public
texts only, no register.

The same rules as the HTTP API apply:
- `search_regulation` / `get_article` only return chunks whose ACL matches the user's
  principals (SQL filter, deny by default). A forbidden chunk is "not found".
- `query_register` only runs for the directory's `register_readers`; others get
  `{"status": "forbidden"}`.

## Run it

Prerequisites: `docker compose up -d`, the index (`make ingest`, `make ingest-internal`
or `make sync`) and the register (`make seed-register`).

```bash
REGLENS_MCP_USER=alice.compliance@example.com uv run python -m reglens.mcp.server
```

The server speaks MCP over stdio. `query_register` uses the generator set in `.env`
(`GENERATOR=api` for real SQL generation; `fake` only knows a few canned queries).

## Claude Desktop

In `claude_desktop_config.json` (Settings → Developer → Edit config):

```json
{
  "mcpServers": {
    "reglens": {
      "command": "uv",
      "args": ["--directory", "/path/to/reglens", "run", "python", "-m", "reglens.mcp.server"],
      "env": { "REGLENS_MCP_USER": "alice.compliance@example.com" }
    }
  }
}
```

Then ask, for example: *"Which of our critical ICT providers have no tested exit plan,
and what does DORA require?"*. The agent calls `query_register` for the providers and
`search_regulation` for DORA Art. 28(8), and cites both.

Demo, not legal advice. The register and internal documents are synthetic.
