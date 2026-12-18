import type { SqlResult } from "../api/client";
import type { Strings } from "../i18n";

type Props = { sql: SqlResult; s: Strings; open?: boolean };

const STATUS_STYLE: Record<SqlResult["status"], string> = {
  answered:
    "bg-emerald-50 dark:bg-emerald-950/40 text-emerald-800 dark:text-emerald-200 ring-emerald-200 dark:ring-emerald-800",
  refused:
    "bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 ring-slate-200 dark:ring-slate-800",
  rejected:
    "bg-rose-50 dark:bg-rose-950/40 text-rose-800 dark:text-rose-200 ring-rose-200 dark:ring-rose-800",
  error:
    "bg-rose-50 dark:bg-rose-950/40 text-rose-800 dark:text-rose-200 ring-rose-200 dark:ring-rose-800",
};

/** The SQL the model wrote, the SQL that ran, and its result: always shown, never hidden. */
export function SqlPanel({ sql, s, open = true }: Props) {
  const status = s[`sqlStatus_${sql.status}` as keyof Strings];
  const showGenerated = sql.generated_sql && sql.generated_sql.trim() !== sql.executed_sql?.trim();

  return (
    <details
      open={open}
      data-testid="sql-panel"
      className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-sm"
    >
      <summary className="flex cursor-pointer items-center gap-2 px-4 py-2.5 text-sm font-semibold text-slate-900 dark:text-slate-100">
        <span aria-hidden>▦</span>
        {s.sqlTitle}
        <span
          className={`rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ${STATUS_STYLE[sql.status]}`}
        >
          {status}
        </span>
        {sql.status === "answered" && (
          <span className="text-xs font-normal text-slate-500 dark:text-slate-400">
            {sql.rows.length} {s.sqlRows}
            {sql.truncated && ` · ${s.sqlTruncated}`}
          </span>
        )}
      </summary>

      <div className="space-y-3 border-t border-slate-100 dark:border-slate-800 px-4 py-3">
        {sql.reason && <p className="text-sm text-slate-700 dark:text-slate-300">{sql.reason}</p>}

        {showGenerated && (
          <figure>
            <figcaption className="mb-1 text-xs text-slate-500 dark:text-slate-400">
              {s.sqlGenerated}
            </figcaption>
            <pre className="overflow-x-auto rounded-lg bg-slate-100 dark:bg-slate-800 p-2.5 text-xs text-slate-800 dark:text-slate-200">
              {sql.generated_sql}
            </pre>
          </figure>
        )}
        {sql.executed_sql && (
          <figure>
            <figcaption className="mb-1 text-xs text-slate-500 dark:text-slate-400">
              {s.sqlExecuted}
            </figcaption>
            <pre
              data-testid="executed-sql"
              className="overflow-x-auto rounded-lg bg-slate-900 dark:bg-slate-950 p-2.5 text-xs text-emerald-200"
            >
              {sql.executed_sql}
            </pre>
          </figure>
        )}

        {sql.columns.length > 0 && (
          <div className="max-h-72 overflow-auto rounded-lg border border-slate-200 dark:border-slate-800">
            <table className="w-full text-left text-xs">
              <thead className="sticky top-0 bg-slate-50 dark:bg-slate-950 text-slate-600 dark:text-slate-400">
                <tr>
                  {sql.columns.map((c) => (
                    <th key={c} scope="col" className="px-2.5 py-1.5 font-medium">
                      {c}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {sql.rows.map((row, i) => (
                  <tr key={i}>
                    {row.map((v, j) => (
                      <td
                        key={j}
                        className="px-2.5 py-1.5 whitespace-nowrap text-slate-800 dark:text-slate-200"
                      >
                        {v === null ? (
                          <span className="text-slate-400 dark:text-slate-500">∅</span>
                        ) : (
                          String(v)
                        )}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className="text-[11px] text-slate-500 dark:text-slate-400">{s.sqlSynthetic}</p>
      </div>
    </details>
  );
}
