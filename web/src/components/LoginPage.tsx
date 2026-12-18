import { useState, type FormEvent } from "react";

import { ApiError, api, type Me } from "../api/client";
import type { Strings } from "../i18n";
import { ThemeToggle } from "./ThemeToggle";

type Props = { s: Strings; onLogin: (me: Me) => void; lang: string; onToggleLang: () => void };

/** Sign-in form. No sign-up: the administrator creates accounts. */
export function LoginPage({ s, onLogin, lang, onToggleLang }: Props) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setPending(true);
    setError(null);
    try {
      onLogin(await api.login(email, password));
    } catch (err) {
      setError(err instanceof ApiError && err.status === 429 ? s.tooManyAttempts : s.loginFailed);
      setPassword("");
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="flex h-full items-center justify-center bg-slate-50 dark:bg-slate-950 px-4">
      <form
        onSubmit={submit}
        className="w-full max-w-sm space-y-4 rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-6 shadow-sm"
      >
        <div className="flex items-start justify-between">
          <div>
            <h1 className="text-lg font-bold tracking-tight">
              Reg<span className="text-indigo-600 dark:text-indigo-400">Lens</span>
            </h1>
            <p className="text-sm text-slate-600 dark:text-slate-400">{s.signInTitle}</p>
          </div>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={onToggleLang}
              className="rounded-lg border border-slate-300 dark:border-slate-700 px-2 py-1 text-xs font-medium text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800"
            >
              {lang === "fr" ? "EN" : "FR"}
            </button>
            <ThemeToggle s={s} />
          </div>
        </div>
        <label className="block text-sm text-slate-700 dark:text-slate-300">
          {s.email}
          <input
            type="email"
            autoComplete="username"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-300 dark:border-slate-700 px-3 py-2 focus:border-indigo-500 focus:outline-none"
          />
        </label>
        <label className="block text-sm text-slate-700 dark:text-slate-300">
          {s.password}
          <input
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-300 dark:border-slate-700 px-3 py-2 focus:border-indigo-500 focus:outline-none"
          />
        </label>
        {error && (
          <p role="alert" className="text-sm text-rose-700 dark:text-rose-300">
            {error}
          </p>
        )}
        <button
          type="submit"
          disabled={pending}
          className="w-full rounded-xl bg-indigo-600 px-4 py-2.5 font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
        >
          {s.signIn}
        </button>
        <p className="text-xs text-slate-500 dark:text-slate-400">{s.signInHint}</p>
        <p className="text-xs text-amber-800 dark:text-amber-200">⚠️ {s.disclaimer}</p>
      </form>
    </div>
  );
}
