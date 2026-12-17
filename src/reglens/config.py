"""All tunables, read from the environment / `.env` (see `.env.example`)."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- Storage -----------------------------------------------------------
    database_url: str = "postgresql://reglens:reglens@localhost:5432/reglens"
    corpus_dir: str = "corpus/raw"
    manifest_path: str = "corpus/manifest.yaml"
    internal_dir: str = "corpus/internal"
    internal_acl_path: str = "corpus/internal/acl.yaml"

    # --- Google Drive source (company documents) ----------------------------
    # Service-account JSON key: path only, the file lives outside git (see .gitignore).
    gdrive_service_account_file: str = "secrets/gdrive-service-account.json"
    gdrive_folder_id: str = ""
    gdrive_cache_dir: str = ".cache/gdrive"
    gdrive_default_language: Literal["fr", "en"] = "en"
    # Static directory: demo users -> groups (no live directory lookup).
    groups_path: str = "config/groups.yaml"

    # --- Ingestion ---------------------------------------------------------
    parse_cache_dir: str = ".cache/parsed"
    # Model cache (bge-m3, re-ranker, Docling models) inside the project, not the user
    # profile. An HF_HOME already set in the environment takes precedence.
    hf_home: str = ".cache/huggingface"
    # Sizes are in words (tokenizer-free, deterministic, testable offline). ~350 words
    # stay under the re-ranker's 512-token window.
    chunk_max_words: int = Field(350, gt=0)  # strategy A: split long articles by paragraph
    chunk_size_words: int = Field(300, gt=0)  # strategy B: fixed window
    chunk_overlap_words: int = Field(50, ge=0)  # strategy B: overlap between windows
    embedding_model: str = "BAAI/bge-m3"
    embedding_dim: int = 1024
    embedding_batch_size: int = Field(16, gt=0)
    # OCR fallback: a PDF page yielding fewer characters than this is treated as scanned.
    ocr_min_chars_per_page: int = Field(200, ge=0)

    # --- Retrieval ---------------------------------------------------------
    # Light multilingual cross-encoder: ~10x faster than BAAI/bge-reranker-v2-m3 on CPU for
    # slightly lower recall (benchmarks/eval_summary.csv, rerank sweep 2026-12-17).
    # Set RERANKER_MODEL=BAAI/bge-reranker-v2-m3 for maximum quality.
    reranker_model: str = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
    candidates_per_retriever: int = Field(30, gt=0)
    rrf_k: int = Field(60, gt=0)
    # Fused candidates sent to the cross-encoder (its cost grows linearly with this).
    rerank_candidates: int = Field(20, gt=0)
    # Load the embedder and the re-ranker at API startup instead of on the first question.
    warmup_models: bool = True
    top_k: int = Field(5, gt=0)

    # --- Generation --------------------------------------------------------
    generator: Literal["api", "vllm", "fake"] = "fake"
    llm_api_key: SecretStr | None = None
    # Lightest current Claude model (chosen for cost). Prices in USD per million tokens,
    # for prompts up to 100K tokens; check https://claude.com/pricing before a large run.
    llm_model: str = "claude-haiku-5-5"
    llm_input_usd_per_mtok: float = Field(0.10, ge=0)
    llm_output_usd_per_mtok: float = Field(0.50, ge=0)
    # Thinking effort: low | medium | high | xhigh | max (low = fewest tokens).
    llm_effort: Literal["low", "medium", "high", "xhigh", "max"] = "low"
    # Hard cap on paid API spend. Default 0 = no paid call allowed until set in .env.
    llm_budget_usd: float = Field(0.0, ge=0)
    llm_cache_dir: str = ".cache/llm"
    vllm_base_url: str = "http://localhost:8000/v1"
    vllm_model: str = ""
    vllm_api_key: SecretStr | None = None  # if the server was started with --api-key
    # GPU price used to charge each call its GPU time (cost per 1,000 questions).
    # 0 = not set: costs show as 0 and the benchmark must state the price separately.
    vllm_gpu_usd_per_hour: float = Field(0.0, ge=0)
    temperature: float = 0.0

    # --- Text-to-SQL -------------------------------------------------------
    sql_readonly_url: str = "postgresql://register_ro:register_ro@localhost:5432/reglens"
    sql_statement_timeout_ms: int = Field(5000, gt=0)
    sql_row_limit: int = Field(100, gt=0)

    # --- Observability -----------------------------------------------------
    langfuse_host: str = "http://localhost:3000"
    # Address of the Langfuse UI for the browser, when it differs from langfuse_host
    # (in Docker the API reaches http://langfuse:3000, the browser localhost:3000).
    langfuse_public_url: str | None = None

    # Accounts and sessions (accounts are created with `python -m reglens.auth.admin`).
    session_ttl_hours: float = Field(12, gt=0)
    # Set to true behind HTTPS: the session cookie is then never sent over plain HTTP.
    cookie_secure: bool = False
    password_min_length: int = Field(12, ge=8)
    login_max_failures: int = Field(5, ge=1)
    # Default account, created at startup if missing (never overwritten): handy for a
    # fresh install. Its e-mail must be in the directory. Empty password = no account.
    default_user_email: str = "berto@example.com"
    default_user_name: str = "Berto"
    default_user_password: SecretStr | None = None
    # Follow-up questions: how many earlier turns the rewrite step sees.
    history_turns: int = Field(3, ge=0, le=10)

    # Guardrails (reglens.guardrails). On by default; turning one off is for measuring
    # its effect in the eval, not for production.
    guardrail_injection: bool = True  # block injected questions, drop injected chunks
    guardrail_grounding: bool = True  # numbers of an answer must be in its cited sources
    guardrail_pii: bool = True  # mask personal data before the model and in traces
    langfuse_public_key: str | None = None
    langfuse_secret_key: SecretStr | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
