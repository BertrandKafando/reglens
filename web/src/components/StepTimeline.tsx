import type { Route, SqlResult } from "../api/client";
import type { Strings } from "../i18n";

export type Progress = {
  route?: Route;
  registerAllowed?: boolean;
  retrieved?: number;
  sql?: SqlResult;
  tokens: number;
  done: boolean;
};

type State = "done" | "active" | "waiting" | "skipped";
type Step = { label: string; detail?: string; state: State; ms?: number };

const DOT: Record<State, string> = {
  done: "bg-emerald-500",
  active: "animate-pulse bg-indigo-500",
  waiting: "bg-slate-300 dark:bg-slate-600",
  skipped: "bg-slate-200 dark:bg-slate-700",
};

/** What the agent did, step by step: router → retrieval → SQL → answer. */
export function StepTimeline({
  progress,
  timings,
  s,
}: {
  progress: Progress;
  timings?: Record<string, number>;
  s: Strings;
}) {
  const { route, registerAllowed, retrieved, sql, tokens, done } = progress;
  const routeLabel = {
    rag: s.routeRag,
    sql: s.routeSql,
    both: s.routeBoth,
    chat: s.routeChat,
    blocked: s.routeBlocked,
  };
  // Greeting / about RegLens, or a question stopped by a guardrail: no tool runs.
  const chat = route === "chat" || route === "blocked";
  const wantsSql = route === "sql" || route === "both";
  const wantsTexts = !chat && (route !== "sql" || !registerAllowed);
  const sum = (...keys: string[]) =>
    timings ? keys.reduce((a, k) => a + (timings[k] ?? 0), 0) || undefined : undefined;

  const steps: Step[] = [
    {
      label: s.stepRoute,
      detail: route && routeLabel[route],
      state: route ? "done" : "active",
      ms: sum("route"),
    },
    {
      label: s.stepRetrieve,
      detail: retrieved !== undefined ? `${retrieved} ${s.chunksFound}` : undefined,
      state:
        retrieved !== undefined
          ? "done"
          : !route
            ? "waiting"
            : wantsTexts && !done
              ? "active"
              : done
                ? "skipped"
                : "waiting",
      ms: sum("embed", "vector_search", "keyword_search", "rerank"),
    },
    {
      label: s.stepSql,
      detail: sql
        ? (s[`sqlStatus_${sql.status}` as keyof Strings] as string)
        : wantsSql && registerAllowed === false
          ? "—"
          : undefined,
      state: sql
        ? "done"
        : !route
          ? "waiting"
          : wantsSql && registerAllowed
            ? done
              ? "skipped"
              : "active"
            : "skipped",
      ms: sum("text_to_sql", "sql_execute"),
    },
    {
      label: s.stepGenerate,
      detail: tokens > 0 && !done ? s.streaming : undefined,
      state: done ? "done" : tokens > 0 ? "active" : "waiting",
      ms: sum("generate"),
    },
  ];

  return (
    <ol aria-label={s.steps} className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
      {steps.map((step, i) => (
        <li
          key={step.label}
          data-state={step.state}
          className={`flex items-center gap-1.5 ${step.state === "skipped" ? "text-slate-400 dark:text-slate-500 line-through" : "text-slate-600 dark:text-slate-400"}`}
        >
          {i > 0 && <span className="mr-1.5 text-slate-300 dark:text-slate-600">→</span>}
          <span className={`h-2 w-2 rounded-full ${DOT[step.state]}`} aria-hidden />
          <span className="font-medium">{step.label}</span>
          {step.detail && (
            <span className="text-slate-500 dark:text-slate-400">· {step.detail}</span>
          )}
          {step.ms !== undefined && (
            <span className="font-mono text-[10px] text-slate-400 dark:text-slate-500">
              {Math.round(step.ms)} ms
            </span>
          )}
        </li>
      ))}
    </ol>
  );
}
