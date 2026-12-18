import type { Conversation } from "../api/client";
import type { Strings } from "../i18n";

type Props = {
  conversations: Conversation[];
  current: string | null;
  s: Strings;
  onSelect: (id: string) => void;
  onNew: () => void;
  onDelete: (id: string) => void;
};

export function ConversationList({ conversations, current, s, onSelect, onNew, onDelete }: Props) {
  return (
    <nav aria-label={s.conversations} className="flex h-full flex-col gap-3">
      <button
        type="button"
        onClick={onNew}
        className="rounded-xl border border-indigo-200 dark:border-indigo-800 bg-white dark:bg-slate-900 px-3 py-2 text-sm font-medium text-indigo-700 dark:text-indigo-300 hover:bg-indigo-50 dark:hover:bg-indigo-950/60"
      >
        + {s.newChat}
      </button>
      <h2 className="text-xs font-semibold tracking-wide text-slate-500 dark:text-slate-400 uppercase">
        {s.conversations}
      </h2>
      {conversations.length === 0 ? (
        <p className="text-xs text-slate-500 dark:text-slate-400">{s.noConversations}</p>
      ) : (
        <ul className="-mx-1 flex-1 space-y-0.5 overflow-y-auto">
          {conversations.map((c) => (
            <li key={c.id} className="group flex items-center">
              <button
                type="button"
                onClick={() => onSelect(c.id)}
                aria-current={c.id === current ? "page" : undefined}
                title={c.title}
                className={`min-w-0 flex-1 truncate rounded-lg px-2 py-1.5 text-left text-sm ${
                  c.id === current
                    ? "bg-indigo-100 dark:bg-indigo-900/40 font-medium text-indigo-900 dark:text-indigo-100"
                    : "text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800"
                }`}
              >
                {c.title}
              </button>
              <button
                type="button"
                onClick={() => onDelete(c.id)}
                aria-label={`${s.deleteConversation}: ${c.title}`}
                className="ml-1 rounded px-1.5 text-slate-400 dark:text-slate-500 opacity-0 group-hover:opacity-100 hover:text-rose-600 dark:hover:text-rose-400 focus:opacity-100"
              >
                ×
              </button>
            </li>
          ))}
        </ul>
      )}
    </nav>
  );
}
