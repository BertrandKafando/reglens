# RegLens

A RAG copilot on financial regulation, built like a production system. It covers EU
texts (DORA, GDPR, the AI Act) and the WAEMU text BCEAO Instruction 003-03-2025, in
French and English. Every answer cites the **exact article** it relies on.

RegLens also:
- reads a bank's internal policies from Google Drive **with their Drive permissions**:
  each user only retrieves what they could open in Drive;
- answers questions on a synthetic DORA register of ICT providers with **read-only
  text-to-SQL**;
- routes each question to the texts, the register, or both;
- exposes these tools to AI agents over **MCP**;
- shows the whole pipeline in a **web chat**: streamed answer, clickable citations, the
  SQL that ran, and the caller's permissions.

> **Disclaimer.** RegLens is a demo, not legal advice. Always check the official text.
> The internal documents and the ICT-provider register are **synthetic**: no real
> company data.

![RegLens web chat](docs/demo.gif) <!-- [X] demo GIF recorded with the API generator -->

## What it shows

| Concern | How RegLens handles it |
|---|---|
| Grounded answers | Hybrid search (pgvector and Postgres full-text, fused with RRF), then a cross-encoder re-ranker. The prompt forces `[n]` citations. An answer that cites nothing valid becomes *insufficient evidence*. |
| Permissions | Each chunk carries the ACL of its source file (user, group, domain, anyone). Retrieval filters in SQL (`allowed_principals && caller_principals`), never only in the prompt. Deny by default: an unreadable ACL is not indexed, an empty ACL matches nobody. |
| Sync | Re-ingestion is idempotent (deterministic chunk IDs). A permission change in Drive updates the ACLs **without re-embedding**. Files deleted at the source are removed from the index. |
| Safe text-to-SQL | A semantic layer (`sql/semantic.yaml`) is injected in the prompt. The sqlglot validator accepts one SELECT on allowlisted tables only and forces a LIMIT. Queries run as a read-only role with a statement timeout. The executed SQL is always shown. |
| Agent | A router sends each question to the regulation texts, the register (SQL) or both. The SQL result becomes a cited source like an article. Only the directory's register readers can query the register. Greetings and "what can you do?" get a reply from a fixed capability description, with no tool and no regulatory content. |
| Guardrails | Written in-house, deterministic, unit-tested (`guardrails/`). A prompt-injection attempt in the question is blocked before any model call; a retrieved passage carrying instructions (a booby-trapped Drive document) is dropped before the prompt and withheld from MCP clients. Every number in an answer (deadline, article, amount) must appear in the sources it cites, otherwise the answer is rejected. E-mails, IBANs, phone, card and social-security numbers are masked before the model and in every trace. Each action is shown in the chat, counted in `/metrics` and tagged in Langfuse. |
| Data sovereignty | The generator sits behind `LLMClient`: an open model served in-house with vLLM, or an API LLM (Claude Haiku 5.5), chosen by config. Both run on the same golden set. |
| Cost control | Every API call goes through `generation/`. It has a disk cache and a persisted spend ledger capped by `LLM_BUDGET_USD`. |
| Observability | Langfuse traces each request (retrieval, prompts, tokens, latency, cost). `GET /metrics` serves Prometheus counters and latency histograms. |
| Evaluation | A golden set with permission pairs and unanswerable questions. Metrics: recall@5, MRR, citation accuracy, refusals and **permission leak rate (target: exactly 0)**. The leak check re-reads ACLs from the database, independently of the SQL filter. |

## Architecture

```mermaid
flowchart LR
  subgraph Sources
    M[ManifestSource<br/>EUR-Lex, BCEAO<br/>verified SHA-256]
    G[GoogleDriveSource<br/>service account,<br/>drive.readonly + ACLs]
    L[LocalFolderSource<br/>synthetic docs + acl.yaml<br/>reproducible eval / CI]
  end
  subgraph Ingest
    S[sync diff<br/>new / changed /<br/>ACL-only / deleted] --> P[Docling parse<br/>OCR fallback] --> C[chunk<br/>A: per article · B: fixed] --> E[bge-m3<br/>embeddings]
  end
  M & G & L --> S
  E --> DB[(Postgres<br/>pgvector + FTS<br/>allowed_principals)]
  REG[(register schema<br/>synthetic, seeded)]
  subgraph Serve
    A[Agent router<br/>RAG · SQL · both]
    R[Hybrid retrieval<br/>RRF + re-ranker<br/>ACL filter in SQL]
    T[text-to-SQL<br/>validator + read-only role]
    LLM[LLMClient<br/>vLLM · API · Fake]
  end
  A --> R --> DB
  A --> T --> REG
  A --> LLM
  API[FastAPI<br/>/ask · /ask/stream SSE<br/>/articles · /metrics] --> A
  WEB[Web chat<br/>React + TS] --> API
  MCP[MCP server<br/>search_regulation · get_article<br/>query_register] --> A
  API -.-> LF[Langfuse]
```

Design notes:
- **Pydantic schemas are the contract** (`schemas.py`). The web chat's TypeScript types
  are *generated* from the OpenAPI schema, and CI fails if they drift.
- **Identity comes from the login session**, never from a request field. Accounts
  (e-mail + scrypt-hashed password) are created by the administrator only. The
  e-mail is mapped to principals through a static directory (`config/groups.yaml`);
  an account outside it cannot log in. MCP fixes the identity with
  `REGLENS_MCP_USER`; it is never a tool argument.
- **Conversations** are saved per account. A follow-up ("and for the GDPR?") is
  rewritten into a standalone question before routing and retrieval; the chat shows
  the rewritten question.
- **No vendor SDK outside its module.** Google SDKs stay in `sources/`; Anthropic and
  OpenAI-compatible clients stay in `generation/`.
- **SharePoint** is designed for but not built ([docs/sharepoint.md](docs/sharepoint.md)).
  Live directory lookups (Google Admin SDK, Entra ID) are the next step.

## Quick start

### 1. Offline demo: no database, no model, no API key

```bash
uv sync --extra dev
cd web && pnpm install && cd ..
make demo-offline          # http://localhost:8081
```

This is the same app with an in-memory keyword search, a SQLite copy of the synthetic
register and the `FakeClient` generator. The ACLs, agent and SQL validator are real.
Sign in as any placeholder user of `config/groups.yaml` (for example
`alice.compliance@example.com` or `carol.analyst@example.com`) with the offline-only
password `reglens-offline-demo`, to see permissions at work. The Playwright test uses
this mode. Never use it to measure anything.

### 2. Full stack with Docker Compose

```bash
cp .env.example .env                       # GENERATOR, LLM_BUDGET_USD, Langfuse keys…
docker compose up -d --build               # postgres+pgvector, langfuse, api + web chat
docker compose exec api python -m reglens.sources.manifest           # download + verify corpus
docker compose exec api python -m reglens.ingest.run                 # public regulations
docker compose exec api python -m reglens.ingest.run --source local  # synthetic internal docs
docker compose exec api python -m reglens.sql.seed                   # register + read-only role
docker compose exec -it api python -m reglens.auth.admin add alice@bank.example --name Alice
open http://localhost:8080
```

If `DEFAULT_USER_PASSWORD` is set in `.env`, the API creates the default account
`berto@example.com` at startup (once; it is in `config/groups.yaml` with both internal
groups). Other accounts are created with the admin command above.

The first ingestion downloads bge-m3, the re-ranker and the Docling models into the
`hf-cache` volume. Embeddings and re-ranking run on CPU.

- **API generator:** set `GENERATOR=api` and a budget (`LLM_BUDGET_USD`). For
  credentials, use `ant auth login` or set `ANTHROPIC_API_KEY`.
- **vLLM:** on a Linux or WSL2 host with an NVIDIA GPU, run `scripts/serve_vllm.sh`
  (by default Qwen2.5-7B-Instruct-AWQ, which fits 8 GB of VRAM). Then set
  `GENERATOR=vllm` and `VLLM_MODEL` to the served model. From the compose `api`
  container the server is reached at `host.docker.internal:8000`.
- **Google Drive:** see [docs/gdrive-setup.md](docs/gdrive-setup.md).
- **MCP (Claude Desktop):** see [docs/mcp.md](docs/mcp.md).

### 3. Local development

```bash
uv sync --extra dev && cp .env.example .env
docker compose up -d postgres langfuse
make corpus ingest ingest-internal seed-register
make user-add EMAIL=you@bank.example NAME=You   # password typed twice; e-mail must be in GROUPS_PATH
make api                                   # http://localhost:8080 (API + built web chat)
cd web && pnpm dev                         # http://localhost:5173, hot reload, proxies /api
make lint test web-test e2e                # ruff, pytest, tsc/lint/Vitest, Playwright
make eval GENERATOR=api                    # golden set, chunking A and B
```

## Results

All numbers are measured. Raw CSVs live in `benchmarks/` (`eval_summary.csv` = one row per
run, `eval/<run_id>-items.csv` = one row per question) with date, hardware, model
versions and the SHA-256 of the golden file. **Unmeasured values stay `[X]`.**

**Golden set.** `eval/golden_v2.jsonl`: 58 questions (46 answerable, 12 that must be
refused: out of corpus, or an internal document the caller may not read), each checked
by hand against the source text on 2026-12-18. Changes from the v1 draft (kept frozen):
8 reference answers, one of them wrong in v1 (dora-08: ICT third-party providers are in
DORA's scope but are not "financial entities", Art. 2(2)); questions and expected
articles unchanged.

Hardware: laptop, Intel Core (16 threads) for embeddings and re-ranking, NVIDIA RTX 4060
Laptop 8 GB for vLLM (WSL2). Chunking A, one question at a time.

### Re-ranker: quality vs latency

Retrieval only (generator `fake`), golden_v2.

| Re-ranker | Candidates | recall@5 | MRR | total p50 / p95 |
|---|---|---|---|---|
| none (RRF only)¹ | – | 0.748 | 0.608 | 0.18 s / 0.23 s |
| BAAI/bge-reranker-v2-m3 | 20 | 0.991 | 0.880 | 35.0 s / 41.0 s |
| **cross-encoder/mmarco-mMiniLMv2-L12-H384-v1** (default) | 20 | 0.959 | 0.823 | **2.1 s / 4.2 s** |

¹ Measured on the v1 draft (2026-12-17); recall@5 and MRR depend only on the expected
articles, unchanged in v2. The v1 sweep (5, 10, 30 candidates) is in `eval_summary.csv`.

Re-ranking is needed: without it recall@5 drops to 0.75. The light multilingual
cross-encoder (Apache-2.0, ~0.1B parameters) is the default for its latency on a CPU;
`RERANKER_MODEL=BAAI/bge-reranker-v2-m3` gives the best recall when latency matters
less (or on a GPU).

### Open model served in-house (vLLM)

Qwen2.5-7B-Instruct-AWQ (4-bit) on the laptop GPU (`scripts/serve_vllm.sh`), temperature 0,
default re-ranker, golden_v2, 2026-12-18.

| Metric | Value |
|---|---|
| answerable questions answered | 46 / 46 |
| refusal accuracy (unanswerable / restricted) | **12 / 12** |
| permission leak rate (target 0) | **0** |
| answers citing at least one expected article | 44 / 46 |
| citation accuracy (share of citations on an expected article) | 0.67 |
| latency p50 / p95, end to end | 5.0 s / 8.9 s |
| API cost | $0 (GPU hourly price not set: cost / 1,000 questions [X]) |

Citation accuracy is strict: of 106 citations, 25 point to a recital of the same
regulation and 17 to another article, all counted as wrong. Whether each cited passage
actually supports its sentence needs an LLM judge (next step), as do answer correctness
and faithfulness.

### Main results

| Metric | Chunking A (per article) | Chunking B (fixed size) |
|---|---|---|
| recall@5 | [X] | [X] |
| MRR | [X] | [X] |
| answer correctness | [X] | [X] |

| Metric | vLLM (open model) | API LLM (Claude Haiku 5.5) |
|---|---|---|
| correctness | [X] | [X] |
| faithfulness | [X] | [X] |
| citation accuracy | 0.67 | [X] |
| latency p50 / p95 | 5.0 s / 8.9 s | [X] |
| cost / 1,000 questions | [X] | [X] |

| Metric | Value |
|---|---|
| permission leak rate (target 0) | 0 (vLLM run, 58 questions) |
| refusal accuracy (unanswerable / restricted) | 12 / 12 (vLLM run) |
| ACL propagation delay after a change in Drive | [X] |
| text-to-SQL execution accuracy (with / without semantic layer) | [X] / [X] |
| router accuracy (RAG / SQL / both / chat) | [X] |
| guardrails: injections blocked / false positives on legitimate questions | [X] / [X] |
| guardrails: answers rejected by the grounding check (wrongly / rightly) | [X] / [X] |

## Repository layout

```
src/reglens/   sources/ ingest/ retrieval/ generation/ sql/ agent/ guardrails/ auth/ api/ mcp/ eval/
web/           Vite + React + TypeScript + Tailwind chat; e2e/ = Playwright
corpus/        manifest.yaml (sources + SHA-256), internal/ (synthetic docs + acl.yaml)
config/        groups.yaml (users → groups, register readers)
eval/          golden_v2.jsonl (human-verified; v1 = frozen draft), gate thresholds
benchmarks/    raw result CSVs
tests/         unit/ (offline, seconds), integration/ (Postgres)
```

[AGENTS.md](AGENTS.md) holds the full specification, conventions and day plan.

## Attribution

EU legal texts © European Union, https://eur-lex.europa.eu/, reused under Commission
Decision 2011/833/EU. BCEAO Instruction 003-03-2025 as published by the Commission
Bancaire de l'UMOA, https://cb-umoa.org/. RegLens does not modify the texts and links
each citation to its official source.
