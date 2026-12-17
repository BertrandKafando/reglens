import type { AskResponse, RetrievedChunk, SqlResult } from "./api/client";

export const DORA_28: RetrievedChunk = {
  chunk_id: "abc:A:Art. 28:0",
  doc_id: "dora-en",
  doc_title: "DORA",
  source: "manifest",
  regulation: "DORA",
  article: "Art. 28",
  articles: ["Art. 28"],
  chapter: "CHAPTER V",
  language: "en",
  source_url: "https://eur-lex.europa.eu/eli/reg/2022/2554/oj",
  text: "Financial entities shall manage ICT third-party risk.",
  vector_rank: 1,
  keyword_rank: 2,
  rrf_score: 0.0325,
  rerank_score: 4.2,
};

export const EXIT_PLAN: RetrievedChunk = {
  ...DORA_28,
  chunk_id: "def:A:4. Testing:0",
  doc_id: "gdrive:exit",
  doc_title: "Exit Plan Standard (SYNTHETIC)",
  source: "gdrive",
  regulation: null,
  article: "4. Testing",
  articles: ["4. Testing"],
  text: "Every exit plan is tested every 12 months.",
};

const DORA_CITATION = {
  doc_title: "DORA",
  regulation: "DORA" as const,
  article: "Art. 28",
  chunk_id: DORA_28.chunk_id,
  source_url: DORA_28.source_url,
};

const GEN = {
  model: "fake",
  input_tokens: 120,
  output_tokens: 12,
  latency_ms: 0,
  cost_usd: 0,
  cached: false,
};

export const RESPONSE: AskResponse = {
  answer: {
    question: "How often are exit plans tested?",
    status: "answered",
    text: "Every 12 months [2], under DORA's framework [1].",
    citations: [
      {
        doc_title: EXIT_PLAN.doc_title,
        regulation: null,
        article: EXIT_PLAN.article,
        chunk_id: EXIT_PLAN.chunk_id,
        source_url: EXIT_PLAN.source_url,
      },
      DORA_CITATION,
    ],
    sql: null,
    generator: "fake",
    disclaimer: "RegLens is a demo, not legal advice. Always check the official text.",
  },
  retrieved: [DORA_28, EXIT_PLAN],
  route: "rag",
  principals: ["anyone", "user:alice@bank.example"],
  register_allowed: true,
  guardrails: [],
  sql: null,
  timings_ms: { embed: 20, vector_search: 5, keyword_search: 3, rerank: 400 },
  generation: GEN,
  generations: { answer: GEN },
  trace_url: null,
};

export const SQL_RESULT: SqlResult = {
  status: "answered",
  generated_sql: "SELECT name, exit_plan_status FROM ict_providers WHERE critical",
  executed_sql: "SELECT name, exit_plan_status FROM ict_providers WHERE critical LIMIT 100",
  columns: ["name", "exit_plan_status"],
  rows: [["NimbusCloud", "drafted"]],
  truncated: false,
  reason: null,
};

/** A mixed question: register result cited as source [3], after the two chunks. */
export const MIXED: AskResponse = {
  ...RESPONSE,
  route: "both",
  sql: SQL_RESULT,
  answer: {
    ...RESPONSE.answer,
    text: "NimbusCloud has no tested exit plan [3]; DORA requires one [1].",
    sql: SQL_RESULT.executed_sql,
    citations: [
      {
        doc_title: "Register of information (SYNTHETIC)",
        regulation: null,
        article: "SQL query",
        chunk_id: "register:0123456789abcdef",
        source_url: "register",
      },
      DORA_CITATION,
    ],
  },
};
