import { useEffect, useRef, useState, type FormEvent } from "react";

import {
  ApiError,
  api,
  type AskResponse,
  type Conversation,
  type ConversationDetail,
  type Me,
  type RetrievedChunk,
  type Strategy,
} from "./api/client";
import { AnswerCard, AnswerText } from "./components/AnswerCard";
import { ArticlePanel } from "./components/ArticlePanel";
import { ConversationList } from "./components/ConversationList";
import { LoginPage } from "./components/LoginPage";
import { SourcesPanel } from "./components/SourcesPanel";
import { SqlPanel } from "./components/SqlPanel";
import { StepTimeline, type Progress } from "./components/StepTimeline";
import { ThemeToggle } from "./components/ThemeToggle";
import { EXAMPLES, t, type UiLang } from "./i18n";
import { isRegister } from "./lib/labels";

type Turn = {
  id: number;
  question: string;
  standalone?: string; // the rewritten follow-up, when there was one
  progress: Progress;
  retrieved?: RetrievedChunk[];
  streamed: string;
  response?: AskResponse;
  error?: string;
};

/** The step timeline of a finished answer. */
function doneProgress(response: AskResponse): Progress {
  return {
    route: response.route,
    registerAllowed: response.register_allowed,
    // No retrieval ran for small talk: show the step as skipped, not "0 chunks".
    retrieved:
      response.route === "chat" || response.route === "blocked"
        ? undefined
        : response.retrieved.length,
    sql: response.sql ?? undefined,
    tokens: 0,
    done: true,
  };
}

function savedTurns(detail: ConversationDetail): Turn[] {
  return detail.turns.map((turn, i) => ({
    id: i,
    question: turn.question,
    standalone: turn.response.standalone_question ?? undefined,
    progress: doneProgress(turn.response),
    retrieved: turn.response.retrieved,
    streamed: "",
    response: turn.response,
  }));
}

export default function App() {
  const [lang, setLang] = useState<UiLang>("fr");
  // undefined = checking the session, null = signed out.
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [strategy, setStrategy] = useState<Strategy>("A");
  const [question, setQuestion] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [pending, setPending] = useState(false);
  const [openChunk, setOpenChunk] = useState<string | null>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const s = t(lang);

  useEffect(() => {
    api
      .me()
      .then(setMe)
      .catch(() => setMe(null));
  }, []);

  useEffect(() => {
    if (me) refreshConversations();
  }, [me]);

  useEffect(() => {
    // Braces matter: recent browsers return a Promise from scrollIntoView, and an
    // effect must return nothing or a cleanup function.
    bottom.current?.scrollIntoView?.({ behavior: "smooth" });
  }, [turns]);

  /** A 401 anywhere means the session ended (expired, logged out, account disabled). */
  function onApiError(e: unknown): string {
    if (e instanceof ApiError && e.status === 401) {
      reset();
      setMe(null);
    }
    return e instanceof Error ? e.message : String(e);
  }

  function refreshConversations() {
    api.conversations().then(setConversations).catch(onApiError);
  }

  function reset() {
    setConversationId(null);
    setTurns([]);
    setOpenChunk(null);
  }

  async function openConversation(id: string) {
    if (pending) return;
    try {
      const detail = await api.conversation(id);
      setConversationId(id);
      setTurns(savedTurns(detail));
      setOpenChunk(null);
    } catch (e) {
      onApiError(e);
      refreshConversations();
    }
  }

  async function deleteConversation(id: string) {
    try {
      await api.deleteConversation(id);
    } catch (e) {
      onApiError(e);
    }
    if (id === conversationId) reset();
    refreshConversations();
  }

  async function signOut() {
    await api.logout().catch(() => undefined);
    reset();
    setConversations([]);
    setMe(null);
  }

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
    setTurns((ts) => [...ts, { id, question: q, progress, streamed: "" }]);
    setQuestion("");
    setPending(true);
    try {
      const response = await api.askStream(
        { question: q, strategy, conversation_id: conversationId },
        {
          onStandalone: (standalone) => update(id, () => ({ standalone })),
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
      update(id, () => ({
        response,
        retrieved: response.retrieved,
        standalone: response.standalone_question ?? undefined,
        progress: doneProgress(response),
      }));
      if (response.conversation_id && response.conversation_id !== conversationId) {
        setConversationId(response.conversation_id);
      }
      refreshConversations();
    } catch (e) {
      const error = onApiError(e);
      update(id, (x) => ({ error, progress: { ...x.progress, done: true } }));
    } finally {
      setPending(false);
    }
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    void ask(question);
  }

  const toggleLang = () => setLang(lang === "fr" ? "en" : "fr");
  const select =
    "rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1.5 text-sm text-slate-800 dark:text-slate-200 focus:border-indigo-500 focus:outline-none";

  if (me === undefined) return null;
  if (me === null) return <LoginPage s={s} onLogin={setMe} lang={lang} onToggleLang={toggleLang} />;

  return (
    <div className="flex h-full flex-col bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-slate-100">
      <header className="flex flex-wrap items-center gap-3 border-b border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 px-5 py-3">
        <div className="mr-auto">
          <h1 className="text-lg font-bold tracking-tight">
            Reg<span className="text-indigo-600 dark:text-indigo-400">Lens</span>
          </h1>
          <p className="text-xs text-slate-500 dark:text-slate-400">{s.tagline}</p>
        </div>
        <label className="flex items-center gap-2 text-xs text-slate-600 dark:text-slate-400">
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
        <div className="text-right text-xs" data-testid="me">
          <p className="font-medium text-slate-800 dark:text-slate-200">{me.name}</p>
          <p className="text-slate-500 dark:text-slate-400">
            {me.email} · {me.register_allowed ? s.registerAccess : s.noRegister}
          </p>
        </div>
        <button
          type="button"
          onClick={() => void signOut()}
          className="rounded-lg border border-slate-300 dark:border-slate-700 px-2 py-1.5 text-xs font-medium text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800"
        >
          {s.signOut}
        </button>
        <button
          type="button"
          onClick={toggleLang}
          className="rounded-lg border border-slate-300 dark:border-slate-700 px-2 py-1.5 text-xs font-medium text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800"
        >
          {lang === "fr" ? "EN" : "FR"}
        </button>
        <ThemeToggle s={s} />
      </header>

      <div className="border-b border-amber-200 dark:border-amber-800 bg-amber-50 dark:bg-amber-950/40 px-5 py-1.5 text-center text-xs text-amber-900 dark:text-amber-100">
        ⚠️ {s.disclaimer}
      </div>

      <div className="flex min-h-0 flex-1">
        <aside className="hidden w-64 shrink-0 border-r border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 p-4 md:block">
          <ConversationList
            conversations={conversations}
            current={conversationId}
            s={s}
            onSelect={(id) => void openConversation(id)}
            onNew={reset}
            onDelete={(id) => void deleteConversation(id)}
          />
        </aside>

        <main className="flex min-w-0 flex-1 flex-col">
          <div className="flex-1 space-y-6 overflow-y-auto px-5 py-6">
            {turns.length === 0 && (
              <div className="mx-auto max-w-2xl space-y-4 pt-10 text-center">
                <p className="text-slate-600 dark:text-slate-400">{s.empty}</p>
                <div className="flex flex-col items-center gap-2">
                  {EXAMPLES[lang].map((ex) => (
                    <button
                      key={ex}
                      type="button"
                      onClick={() => void ask(ex)}
                      className="rounded-full border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-4 py-1.5 text-sm text-slate-700 dark:text-slate-300 hover:border-indigo-400 hover:text-indigo-700 dark:hover:text-indigo-300"
                    >
                      {ex}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {turns.map((turn) => (
              <div key={turn.id} className="mx-auto max-w-3xl space-y-3">
                <div className="flex flex-col items-end gap-1">
                  <div className="max-w-[85%] rounded-2xl rounded-br-sm bg-indigo-600 px-4 py-2.5 text-white">
                    <p>{turn.question}</p>
                  </div>
                  {turn.standalone && (
                    <p
                      className="max-w-[85%] text-xs text-slate-500 dark:text-slate-400"
                      data-testid="standalone"
                    >
                      ↳ {s.searchedAs}: “{turn.standalone}”
                    </p>
                  )}
                </div>
                <StepTimeline progress={turn.progress} timings={turn.response?.timings_ms} s={s} />
                {turn.progress.registerAllowed === false &&
                  (turn.progress.route === "sql" || turn.progress.route === "both") && (
                    <p className="rounded-xl bg-slate-100 dark:bg-slate-800 px-3 py-2 text-xs text-slate-600 dark:text-slate-400">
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
                    className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 shadow-sm"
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
                  <p
                    role="alert"
                    className="rounded-xl bg-rose-50 dark:bg-rose-950/40 p-3 text-sm text-rose-800 dark:text-rose-200"
                  >
                    {s.error}: {turn.error}
                  </p>
                )}
                {!turn.response && !turn.error && !turn.streamed && (
                  <p className="animate-pulse text-sm text-slate-500 dark:text-slate-400">
                    {s.thinking}
                  </p>
                )}
              </div>
            ))}
            <div ref={bottom} />
          </div>

          <form
            onSubmit={onSubmit}
            className="border-t border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4"
          >
            <div className="mx-auto flex max-w-3xl gap-2">
              <input
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder={s.placeholder}
                aria-label={s.placeholder}
                className="flex-1 rounded-xl border border-slate-300 dark:border-slate-700 px-4 py-2.5 focus:border-indigo-500 focus:outline-none"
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

        <aside className="hidden w-96 shrink-0 overflow-y-auto border-l border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 p-5 xl:block">
          {last?.retrieved ? (
            <SourcesPanel
              chunks={last.retrieved}
              principals={last.response?.principals ?? []}
              s={s}
              onOpen={setOpenChunk}
            />
          ) : (
            <p className="text-sm text-slate-500 dark:text-slate-400">{s.sourcesHint}</p>
          )}
        </aside>
      </div>

      {openChunk && (
        <ArticlePanel
          key={openChunk}
          chunkId={openChunk}
          s={s}
          onClose={() => setOpenChunk(null)}
        />
      )}
    </div>
  );
}
