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
          ? "border-emerald-300 bg-emerald-50 text-emerald-900 hover:bg-emerald-100"
          : internal
            ? "border-amber-300 bg-amber-50 text-amber-900 hover:bg-amber-100"
            : "border-indigo-200 bg-indigo-50 text-indigo-900 hover:bg-indigo-100"
      }`}
    >
      <span aria-hidden>{register ? "▦" : internal ? "🔒" : "§"}</span>
      {sourceLabel(citation)}
    </button>
  );
}
