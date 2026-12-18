import { useEffect, useState } from "react";

import type { Strings } from "../i18n";
import { applyTheme, initialTheme, type Theme } from "../lib/theme";

/** Light / dark switch. The choice is remembered in this browser. */
export function ThemeToggle({ s }: { s: Strings }) {
  const [theme, setTheme] = useState<Theme>(initialTheme);

  useEffect(() => applyTheme(theme, false), [theme]);

  function toggle() {
    const next: Theme = theme === "dark" ? "light" : "dark";
    applyTheme(next);
    setTheme(next);
  }

  const label = theme === "dark" ? s.themeLight : s.themeDark;
  return (
    <button
      type="button"
      onClick={toggle}
      aria-label={label}
      title={label}
      aria-pressed={theme === "dark"}
      data-testid="theme-toggle"
      className="rounded-lg border border-slate-300 dark:border-slate-700 px-2 py-1.5 text-xs font-medium text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800"
    >
      <span aria-hidden="true">{theme === "dark" ? "☀" : "☾"}</span>
    </button>
  );
}
