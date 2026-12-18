import type { RetrievedChunk } from "../api/client";
import type { Strings } from "../i18n";
import { isInternal, sourceLabel } from "../lib/labels";

type Props = {
  chunks: RetrievedChunk[];
  principals: string[];
  s: Strings;
  onOpen: (chunkId: string) => void;
};

export function SourcesPanel({ chunks, principals, s, onOpen }: Props) {
  return (
    <section aria-label={s.sources} className="space-y-4">
      <div>
        <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-100">{s.sources}</h2>
        <p className="text-xs text-slate-500 dark:text-slate-400">{s.sourcesHint}</p>
      </div>

      {chunks.length === 0 ? (
        <p className="text-sm text-slate-500 dark:text-slate-400">{s.noSources}</p>
      ) : (
        <ol className="space-y-2">
          {chunks.map((c, i) => (
            <li key={c.chunk_id}>
              <button
                type="button"
                onClick={() => onOpen(c.chunk_id)}
                className="w-full rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3 text-left transition hover:border-indigo-300 dark:hover:border-indigo-700 hover:shadow-sm"
              >
                <div className="flex items-center gap-2">
                  <span className="flex h-5 w-5 items-center justify-center rounded bg-slate-900 dark:bg-slate-700 text-[11px] font-semibold text-white">
                    {i + 1}
                  </span>
                  <span className="truncate text-sm font-medium text-slate-900 dark:text-slate-100">
                    {sourceLabel(c)}
                  </span>
                  <span
                    className={`ml-auto shrink-0 rounded px-1.5 py-0.5 text-[10px] font-medium ${
                      isInternal(c)
                        ? "bg-amber-100 dark:bg-amber-900/40 text-amber-900 dark:text-amber-100"
                        : "bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400"
                    }`}
                  >
                    {isInternal(c) ? s.internal : s.public}
                  </span>
                </div>
                <p className="mt-1.5 line-clamp-2 text-xs text-slate-600 dark:text-slate-400">
                  {c.text}
                </p>
                <div className="mt-2 flex gap-3 font-mono text-[10px] text-slate-400 dark:text-slate-500">
                  <span title="vector rank">vec {c.vector_rank ?? "–"}</span>
                  <span title="keyword rank">kw {c.keyword_rank ?? "–"}</span>
                  <span title="RRF score">rrf {c.rrf_score.toFixed(4)}</span>
                  {c.rerank_score != null && (
                    <span title="re-ranker score">rerank {c.rerank_score.toFixed(2)}</span>
                  )}
                </div>
              </button>
            </li>
          ))}
        </ol>
      )}

      <div>
        <h3 className="mb-1 text-xs font-semibold tracking-wide text-slate-500 dark:text-slate-400 uppercase">
          {s.principals}
        </h3>
        <div className="flex flex-wrap gap-1">
          {principals.map((p) => (
            <code
              key={p}
              className="rounded bg-slate-100 dark:bg-slate-800 px-1.5 py-0.5 text-[11px] text-slate-700 dark:text-slate-300"
            >
              {p}
            </code>
          ))}
        </div>
      </div>
    </section>
  );
}
