import type { AskResponse } from "../api/client";
import type { Strings } from "../i18n";
import { sourceIds, splitCitations } from "../lib/labels";
import { CitationChip } from "./CitationChip";

type Props = { response: AskResponse; s: Strings; onOpen: (chunkId: string) => void };

const STATUS_STYLE: Record<string, string> = {
  answered:
    "bg-emerald-50 dark:bg-emerald-950/40 text-emerald-800 dark:text-emerald-200 ring-emerald-200 dark:ring-emerald-800",
  insufficient_evidence:
    "bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 ring-slate-200 dark:ring-slate-800",
  refused:
    "bg-rose-50 dark:bg-rose-950/40 text-rose-800 dark:text-rose-200 ring-rose-200 dark:ring-rose-800",
  conversation:
    "bg-indigo-50 dark:bg-indigo-950/40 text-indigo-800 dark:text-indigo-200 ring-indigo-200 dark:ring-indigo-800",
};

/** The answer text with its [n] markers as buttons opening the source. */
export function AnswerText({
  text,
  ids,
  onOpen,
}: {
  text: string;
  ids: string[];
  onOpen: (chunkId: string) => void;
}) {
  return (
    <p
      className="leading-relaxed whitespace-pre-line text-slate-800 dark:text-slate-200"
      data-testid="answer"
    >
      {splitCitations(text).map((part, i) => {
        if (part.kind === "text") return <span key={i}>{part.text}</span>;
        const id = ids[part.n - 1];
        if (!id) return null;
        return (
          <button
            key={i}
            type="button"
            onClick={() => onOpen(id)}
            aria-label={`source ${part.n}`}
            className={`mx-0.5 inline-flex h-5 min-w-5 -translate-y-0.5 items-center justify-center rounded px-1 text-[11px] font-semibold ${
              id.startsWith("register:")
                ? "bg-emerald-100 dark:bg-emerald-900/40 text-emerald-800 dark:text-emerald-200 hover:bg-emerald-200 dark:hover:bg-emerald-800/60"
                : "bg-indigo-100 dark:bg-indigo-900/40 text-indigo-800 dark:text-indigo-200 hover:bg-indigo-200 dark:hover:bg-indigo-800/60"
            }`}
          >
            {part.n}
          </button>
        );
      })}
    </p>
  );
}

export function AnswerCard({ response, s, onOpen }: Props) {
  const { answer, generations, timings_ms, trace_url } = response;
  const citations = answer.citations ?? [];
  // Same kind of event once (e.g. one line for several masked data kinds).
  const guardrails = (response.guardrails ?? []).filter(
    (g, i, all) => g.action !== "redacted" || all.findIndex((x) => x.action === "redacted") === i,
  );
  const statusLabel =
    answer.status === "answered"
      ? s.answered
      : answer.status === "refused"
        ? s.refused
        : answer.status === "conversation"
          ? s.conversation
          : s.insufficient;
  const total = Object.values(timings_ms).reduce((a, b) => a + b, 0);
  const calls = Object.values(generations ?? {});
  const tokensIn = calls.reduce((a, g) => a + g.input_tokens, 0);
  const tokensOut = calls.reduce((a, g) => a + g.output_tokens, 0);
  const cost = calls.reduce((a, g) => a + g.cost_usd, 0);
  const model = response.generation?.model ?? calls[0]?.model;

  return (
    <article className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 shadow-sm">
      <span
        className={`inline-block rounded-full px-2 py-0.5 text-xs font-medium ring-1 ${STATUS_STYLE[answer.status] ?? ""}`}
      >
        {statusLabel}
      </span>

      <div className="mt-3">
        <AnswerText text={answer.text} ids={sourceIds(response)} onOpen={onOpen} />
      </div>

      {guardrails.length > 0 && (
        <div className="mt-4" data-testid="guardrails">
          <h3 className="mb-2 text-xs font-semibold tracking-wide text-slate-500 dark:text-slate-400 uppercase">
            🛡️ {s.guardrails}
          </h3>
          <ul className="space-y-1 text-xs text-slate-600 dark:text-slate-400">
            {guardrails.map((g, i) => (
              <li key={i} title={g.rule}>
                {s[`guardrail_${g.action}`]}
                {g.action !== "redacted" && g.detail && (
                  <span className="ml-1 font-mono text-slate-400 dark:text-slate-500">
                    ({g.detail})
                  </span>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}

      {citations.length > 0 && (
        <div className="mt-4">
          <h3 className="mb-2 text-xs font-semibold tracking-wide text-slate-500 dark:text-slate-400 uppercase">
            {s.citations}
          </h3>
          <div className="flex flex-wrap gap-2">
            {citations.map((c) => (
              <CitationChip key={c.chunk_id} citation={c} onOpen={onOpen} />
            ))}
          </div>
        </div>
      )}

      <footer className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-slate-100 dark:border-slate-800 pt-3 text-xs text-slate-500 dark:text-slate-400">
        <span>⚠️ {answer.disclaimer}</span>
        {model && (
          <span title={calls.map((g) => `${g.model}: ${g.latency_ms} ms`).join("\n")}>
            {model} · {tokensIn}→{tokensOut} tokens · {s.cost} ${cost.toFixed(4)}
          </span>
        )}
        <span title={JSON.stringify(timings_ms)}>
          {s.timings}: {Math.round(total)} ms
        </span>
        {trace_url && (
          <a
            href={trace_url}
            target="_blank"
            rel="noreferrer"
            className="text-indigo-600 dark:text-indigo-400 hover:underline"
          >
            {s.trace} ↗
          </a>
        )}
      </footer>
    </article>
  );
}
