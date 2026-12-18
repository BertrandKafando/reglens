import type { Citation } from "../api/client";
import { isInternal, isRegister, sourceLabel } from "../lib/labels";

type Props = { citation: Citation; onOpen: (chunkId: string) => void };

export function CitationChip({ citation, onOpen }: Props) {
  const internal = isInternal(citation);
  const register = isRegister(citation);
  return (
    <button
      type="button"
      onClick={() => onOpen(citation.chunk_id)}
      title={citation.doc_title}
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition hover:shadow-sm ${
        register
          ? "border-emerald-300 dark:border-emerald-700 bg-emerald-50 dark:bg-emerald-950/40 text-emerald-900 dark:text-emerald-100 hover:bg-emerald-100 dark:hover:bg-emerald-900/60"
          : internal
            ? "border-amber-300 dark:border-amber-700 bg-amber-50 dark:bg-amber-950/40 text-amber-900 dark:text-amber-100 hover:bg-amber-100 dark:hover:bg-amber-900/60"
            : "border-indigo-200 dark:border-indigo-800 bg-indigo-50 dark:bg-indigo-950/40 text-indigo-900 dark:text-indigo-100 hover:bg-indigo-100 dark:hover:bg-indigo-900/60"
      }`}
    >
      <span aria-hidden>{register ? "▦" : internal ? "🔒" : "§"}</span>
      {sourceLabel(citation)}
    </button>
  );
}
