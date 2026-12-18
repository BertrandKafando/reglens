import { useEffect, useState } from "react";

import { api, type RetrievedChunk } from "../api/client";
import type { Strings } from "../i18n";
import { isInternal, sourceLabel } from "../lib/labels";

type Props = { chunkId: string; s: Strings; onClose: () => void };

/** Full text of a cited chunk, fetched with the same access check as retrieval.
 * Mounted with key={chunkId}: a new chunk gets a fresh panel (fresh state). */
export function ArticlePanel({ chunkId, s, onClose }: Props) {
  const [chunk, setChunk] = useState<RetrievedChunk | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    api
      .article(chunkId)
      .then((c) => !cancelled && setChunk(c))
      .catch((e: Error) => !cancelled && setError(e.message));
    return () => {
      cancelled = true;
    };
  }, [chunkId]);

  return (
    <aside
      role="dialog"
      aria-label={chunk ? sourceLabel(chunk) : "source"}
      className="fixed inset-y-0 right-0 z-20 flex w-full max-w-xl flex-col border-l border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-2xl"
    >
      <header className="flex items-start gap-3 border-b border-slate-100 dark:border-slate-800 p-5">
        <div className="min-w-0">
          <p className="text-xs text-slate-500 dark:text-slate-400">{chunk?.doc_title}</p>
          <h2 className="text-lg font-semibold text-slate-900 dark:text-slate-100">
            {chunk ? sourceLabel(chunk) : "…"}
          </h2>
          {chunk?.chapter && (
            <p className="text-xs text-slate-500 dark:text-slate-400">{chunk.chapter}</p>
          )}
        </div>
        <button
          type="button"
          onClick={onClose}
          className="ml-auto rounded-lg px-2 py-1 text-sm text-slate-500 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800"
        >
          {s.close} ✕
        </button>
      </header>
      <div className="flex-1 overflow-y-auto p-5">
        {error && <p className="text-sm text-rose-700 dark:text-rose-300">{error}</p>}
        {chunk && (
          <>
            <p className="leading-relaxed whitespace-pre-line text-slate-800 dark:text-slate-200">
              {chunk.text}
            </p>
            <a
              href={chunk.source_url}
              target="_blank"
              rel="noreferrer"
              className="mt-5 inline-flex items-center gap-1 text-sm font-medium text-indigo-700 dark:text-indigo-300 hover:underline"
            >
              {s.openSource} ↗
            </a>
            {isInternal(chunk) && (
              <p className="mt-2 text-xs text-amber-800 dark:text-amber-200">🔒 {s.sourcesHint}</p>
            )}
          </>
        )}
      </div>
    </aside>
  );
}
