import { useEffect, useRef, useState, type FormEvent } from "react";

import {
  api,
  type AskResponse,
  type DemoUser,
  type RetrievedChunk,
  type Strategy,
} from "./api/client";
import { AnswerCard, AnswerText } from "./components/AnswerCard";
import { ArticlePanel } from "./components/ArticlePanel";
import { SourcesPanel } from "./components/SourcesPanel";
import { SqlPanel } from "./components/SqlPanel";
import { StepTimeline, type Progress } from "./components/StepTimeline";
import { EXAMPLES, t, type UiLang } from "./i18n";
import { isRegister } from "./lib/labels";

type Turn = {
  id: number;
  question: string;
  userName: string;
  progress: Progress;
  retrieved?: RetrievedChunk[];
  streamed: string;
  response?: AskResponse;
  error?: string;
};

export default function App() {
  const [lang, setLang] = useState<UiLang>("fr");
  const [users, setUsers] = useState<DemoUser[]>([]);
  const [user, setUser] = useState<string | null>(null);
  const [strategy, setStrategy] = useState<Strategy>("A");
  const [question, setQuestion] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [pending, setPending] = useState(false);
  const [openChunk, setOpenChunk] = useState<string | null>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const s = t(lang);

  useEffect(() => {
    api
      .users()
      .then(setUsers)
      .catch(() => setUsers([{ email: null, name: "Anonymous" }]));
  }, []);

  useEffect(() => {
    // Braces matter: recent browsers return a Promise from scrollIntoView, and an
    // effect must return nothing or a cleanup function.
    bottom.current?.scrollIntoView?.({ behavior: "smooth" });
  }, [turns]);

  const userName = users.find((u) => u.email === user)?.name ?? "Anonymous";
  const last = [...turns].reverse().find((turn) => turn.retrieved);

  function update(id: number, change: (turn: Turn) => Partial<Turn>) {
    setTurns((ts) => ts.map((x) => (x.id === id ? { ...x, ...change(x) } : x)));
  }

  function openSource(turnId: number, chunkId: string) {
    // The register result is not an indexed chunk: show the turn's SQL panel instead.
    if (isRegister({ chunk_id: chunkId })) {
      document.getElementById(`sql-${turnId}`)?.scrollIntoView?.({ behavior: "smooth" });
    } else {
      setOpenChunk(chunkId);
    }
  }

  async function ask(text: string) {
    const q = text.trim();
    if (!q || pending) return;
    const id = Date.now();
    const progress: Progress = { tokens: 0, done: false };
    setTurns((ts) => [...ts, { id, question: q, userName, progress, streamed: "" }]);
    setQuestion("");
    setPending(true);
    try {
      const response = await api.askStream(
        { question: q, user, strategy },
        {
          onRoute: (route, registerAllowed) =>
            update(id, (x) => ({ progress: { ...x.progress, route, registerAllowed } })),
          onRetrieved: (chunks) =>
            update(id, (x) => ({
              retrieved: chunks,
              progress: { ...x.progress, retrieved: chunks.length },
            })),
          onSql: (sql) => update(id, (x) => ({ progress: { ...x.progress, sql } })),
          onToken: (token) =>
            update(id, (x) => ({
              streamed: x.streamed + token,
              progress: { ...x.progress, tokens: x.progress.tokens + 1 },
            })),
        },
      );
      // The final answer is authoritative: it replaces the streamed text.
      update(id, (x) => ({
        response,
        retrieved: response.retrieved,
        progress: {
          ...x.progress,
          route: response.route,
          registerAllowed: response.register_allowed,
          // No retrieval ran for small talk: show the step as skipped, not "0 chunks".
          retrieved: response.route === "chat" ? undefined : response.retrieved.length,
          sql: response.sql ?? undefined,
          done: true,
        },
      }));
    } catch (e) {
      const error = e instanceof Error ? e.message : String(e);
      update(id, (x) => ({ error, progress: { ...x.progress, done: true } }));
    } finally {
      setPending(false);
    }
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    void ask(question);
  }

  const select =
    "rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-sm text-slate-800 focus:border-indigo-500 focus:outline-none";

  return (
    <div className="flex h-full flex-col bg-slate-50 text-slate-900">
      <header className="flex flex-wrap items-center gap-3 border-b border-slate-200 bg-white px-5 py-3">
        <div className="mr-auto">
          <h1 className="text-lg font-bold tracking-tight">
            Reg<span className="text-indigo-600">Lens</span>
          </h1>
          <p className="text-xs text-slate-500">{s.tagline}</p>
        </div>
        <label className="flex items-center gap-2 text-xs text-slate-600">
          {s.askedAs}
          <select
            aria-label={s.askedAs}
            className={select}
            value={user ?? ""}
            onChange={(e) => setUser(e.target.value || null)}
          >
            {users.map((u) => (
              <option key={u.email ?? "anon"} value={u.email ?? ""}>
                {u.name}
              </option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-2 text-xs text-slate-600">
          {s.chunking}
          <select
            aria-label={s.chunking}
            className={select}
            value={strategy}
            onChange={(e) => setStrategy(e.target.value as Strategy)}
          >
            <option value="A">{s.strategyA}</option>
            <option value="B">{s.strategyB}</option>
          </select>
        </label>
        <button
          type="button"
          onClick={() => setLang(lang === "fr" ? "en" : "fr")}
          className="rounded-lg border border-slate-300 px-2 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100"
        >
          {lang === "fr" ? "EN" : "FR"}
        </button>
      </header>

      <div className="border-b border-amber-200 bg-amber-50 px-5 py-1.5 text-center text-xs text-amber-900">
        ⚠️ {s.disclaimer}
      </div>

      <div className="flex min-h-0 flex-1">
        <main className="flex min-w-0 flex-1 flex-col">
          <div className="flex-1 space-y-6 overflow-y-auto px-5 py-6">
            {turns.length === 0 && (
              <div className="mx-auto max-w-2xl space-y-4 pt-10 text-center">
                <p className="text-slate-600">{s.empty}</p>
                <div className="flex flex-col items-center gap-2">
                  {EXAMPLES[lang].map((ex) => (
                    <button
                      key={ex}
                      type="button"
                      onClick={() => void ask(ex)}
                      className="rounded-full border border-slate-300 bg-white px-4 py-1.5 text-sm text-slate-700 hover:border-indigo-400 hover:text-indigo-700"
                    >
                      {ex}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {turns.map((turn) => (
              <div key={turn.id} className="mx-auto max-w-3xl space-y-3">
                <div className="flex justify-end">
                  <div className="max-w-[85%] rounded-2xl rounded-br-sm bg-indigo-600 px-4 py-2.5 text-white">
                    <p className="text-[11px] text-indigo-200">{turn.userName}</p>
                    <p>{turn.question}</p>
                  </div>
                </div>
                <StepTimeline progress={turn.progress} timings={turn.response?.timings_ms} s={s} />
                {turn.progress.registerAllowed === false &&
                  (turn.progress.route === "sql" || turn.progress.route === "both") && (
                    <p className="rounded-xl bg-slate-100 px-3 py-2 text-xs text-slate-600">
                      🔒 {s.noRegisterAccess}
                    </p>
                  )}
                {turn.progress.sql && (
                  <div id={`sql-${turn.id}`}>
                    <SqlPanel sql={turn.progress.sql} s={s} />
                  </div>
                )}
                {turn.response ? (
                  <AnswerCard
                    response={turn.response}
                    s={s}
                    onOpen={(chunkId) => openSource(turn.id, chunkId)}
                  />
                ) : turn.streamed && !turn.error ? (
                  <article
                    aria-busy="true"
                    className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm"
                  >
                    <AnswerText
                      text={turn.streamed}
                      ids={[
                        ...(turn.retrieved ?? []).map((c) => c.chunk_id),
                        ...(turn.progress.sql?.status === "answered" ? ["register:"] : []),
                      ]}
                      onOpen={(chunkId) => openSource(turn.id, chunkId)}
                    />
                  </article>
                ) : null}
                {turn.error && (
                  <p role="alert" className="rounded-xl bg-rose-50 p-3 text-sm text-rose-800">
                    {s.error}: {turn.error}
                  </p>
                )}
                {!turn.response && !turn.error && !turn.streamed && (
                  <p className="animate-pulse text-sm text-slate-500">{s.thinking}</p>
                )}
              </div>
            ))}
            <div ref={bottom} />
          </div>

          <form onSubmit={onSubmit} className="border-t border-slate-200 bg-white p-4">
            <div className="mx-auto flex max-w-3xl gap-2">
              <input
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder={s.placeholder}
                aria-label={s.placeholder}
                className="flex-1 rounded-xl border border-slate-300 px-4 py-2.5 focus:border-indigo-500 focus:outline-none"
              />
              <button
                type="submit"
                disabled={pending || !question.trim()}
                className="rounded-xl bg-indigo-600 px-5 py-2.5 font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
              >
                {s.send}
              </button>
            </div>
          </form>
        </main>

        <aside className="hidden w-96 shrink-0 overflow-y-auto border-l border-slate-200 bg-slate-50 p-5 lg:block">
          {last?.retrieved ? (
            <SourcesPanel
              chunks={last.retrieved}
              principals={last.response?.principals ?? []}
              s={s}
              onOpen={setOpenChunk}
            />
          ) : (
            <p className="text-sm text-slate-500">{s.sourcesHint}</p>
          )}
        </aside>
      </div>

      {openChunk && (
        <ArticlePanel
          key={`${openChunk}|${user ?? ""}`}
          chunkId={openChunk}
          user={user}
          s={s}
          onClose={() => setOpenChunk(null)}
        />
      )}
    </div>
  );
}
