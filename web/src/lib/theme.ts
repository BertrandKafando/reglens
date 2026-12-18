// Light / dark theme: the user's choice is kept in localStorage; without one, the OS setting.
// index.html applies the same rule before the first paint, so the page never flashes.
export type Theme = "light" | "dark";

export const THEME_KEY = "reglens-theme";

export function initialTheme(): Theme {
  try {
    const saved = localStorage.getItem(THEME_KEY);
    if (saved === "light" || saved === "dark") return saved;
  } catch {
    // storage blocked: fall back to the OS setting
  }
  return typeof matchMedia === "function" && matchMedia("(prefers-color-scheme: dark)").matches
    ? "dark"
    : "light";
}

export function applyTheme(theme: Theme, save = true): void {
  document.documentElement.classList.toggle("dark", theme === "dark");
  if (!save) return;
  try {
    localStorage.setItem(THEME_KEY, theme);
  } catch {
    // storage blocked: the choice lasts for this page only
  }
}
