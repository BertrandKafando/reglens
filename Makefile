.PHONY: install up down lint test corpus ingest ingest-internal sync seed-register api vllm-serve user-add users demo-offline web web-test e2e eval

GENERATOR ?= fake

install:
	uv venv
	uv pip install -e ".[dev]"

up:
	docker compose up -d

down:
	docker compose down

lint:
	uv run ruff check .
	uv run ruff format --check .

test:
	uv run pytest tests/unit

corpus:
	uv run python -m reglens.sources.manifest --record

ingest:
	uv run python -m reglens.ingest.run         # Day 1

ingest-internal:
	uv run python -m reglens.ingest.run --source local   # synthetic internal docs, ACLs of corpus/internal/acl.yaml

seed-register:
	uv run python -m reglens.sql.seed   # synthetic DORA register + read-only role register_ro

sync:
	uv run python -m reglens.ingest.run --source gdrive   # Day 2: Drive folder + ACLs

api:
	uv run uvicorn reglens.api.app:app --port 8080   # serves web/dist too when built

vllm-serve:
	wsl -e bash scripts/serve_vllm.sh   # Windows: vLLM in WSL2 on the NVIDIA GPU (Linux: run the script)

user-add:
	uv run python -m reglens.auth.admin add $(EMAIL) --name "$(NAME)"   # make user-add EMAIL=a@b.c NAME=Alice

users:
	uv run python -m reglens.auth.admin list

demo-offline:
	cd web && pnpm build
	uv run python -m reglens.api.offline --port 8081   # no DB, no model: http://localhost:8081

web:
	cd web && pnpm install && pnpm gen:api && pnpm build

web-test:
	cd web && pnpm exec tsc -b && pnpm lint && pnpm test

e2e:
	cd web && pnpm e2e   # Playwright against the offline demo API

eval:
	GENERATOR=$(GENERATOR) uv run python -m reglens.eval.run_eval   # golden set, strategies A and B
