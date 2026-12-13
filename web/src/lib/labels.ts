import type { AskResponse, Citation, RetrievedChunk } from "../api/client";

const REGULATION_NAMES: Record<string, string> = {
  DORA: "DORA",
  GDPR: "GDPR",
  AI_ACT: "AI Act",
  BCEAO_003_03_2025: "BCEAO 003-03-2025",
};

/** Strip the "(SYNTHETIC)" / "[FR]" tags of Drive titles for display. */
export function shortTitle(title: string): string {
  return title.replace(/\s*[[(][^\])]*[\])]/g, "").trim();
}

/** "DORA Art. 28" for a regulation, "Exit Plan Standard · 4. Testing" for an internal doc. */
export function sourceLabel(c: Pick<Citation, "regulation" | "article" | "doc_title">): string {
  if (c.regulation) return `${REGULATION_NAMES[c.regulation] ?? c.regulation} ${c.article}`;
  return `${shortTitle(c.doc_title)} · ${c.article}`;
}

/** The SQL result of the synthetic register, cited like a source ("register:<hash>"). */
export function isRegister(c: Pick<Citation, "chunk_id">): boolean {
  return c.chunk_id.startsWith("register:");
}

export function isInternal(c: Pick<RetrievedChunk, "regulation" | "chunk_id">): boolean {
  return !c.regulation && !isRegister(c);
}

/** Split an answer into text and [n] citation markers. */
export type AnswerPart = { kind: "text"; text: string } | { kind: "cite"; n: number };

export function splitCitations(text: string): AnswerPart[] {
  const parts: AnswerPart[] = [];
  let last = 0;
  for (const m of text.matchAll(/\[(\d+)\]/g)) {
    const index = m.index ?? 0;
    if (index > last) parts.push({ kind: "text", text: text.slice(last, index) });
    parts.push({ kind: "cite", n: Number(m[1]) });
    last = index + m[0].length;
  }
  if (last < text.length) parts.push({ kind: "text", text: text.slice(last) });
  return parts;
}

/**
 * Chunk ids in the order the answer numbers its sources: the retrieved chunks, then
 * the register result (the agent appends it last when the SQL step answered).
 */
export function sourceIds(response: AskResponse): string[] {
  const ids = response.retrieved.map((c) => c.chunk_id);
  const register = (response.answer.citations ?? []).find(isRegister);
  if (register) ids.push(register.chunk_id);
  else if (response.sql?.status === "answered") ids.push("register:");
  return ids;
}
