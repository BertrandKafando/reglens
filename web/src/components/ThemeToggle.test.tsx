import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { t } from "../i18n";
import { THEME_KEY, initialTheme } from "../lib/theme";
import { ThemeToggle } from "./ThemeToggle";

afterEach(() => {
  localStorage.clear();
  document.documentElement.classList.remove("dark");
  vi.unstubAllGlobals();
});

describe("initialTheme", () => {
  it("uses the saved choice first", () => {
    localStorage.setItem(THEME_KEY, "dark");
    vi.stubGlobal("matchMedia", () => ({ matches: false }));
    expect(initialTheme()).toBe("dark");
  });

  it("falls back to the OS setting", () => {
    vi.stubGlobal("matchMedia", () => ({ matches: true }));
    expect(initialTheme()).toBe("dark");
  });

  it("ignores an unknown saved value", () => {
    localStorage.setItem(THEME_KEY, "purple");
    vi.stubGlobal("matchMedia", () => ({ matches: false }));
    expect(initialTheme()).toBe("light");
  });
});

describe("ThemeToggle", () => {
  it("switches the page to dark and back, and remembers the choice", async () => {
    vi.stubGlobal("matchMedia", () => ({ matches: false }));
    render(<ThemeToggle s={t("en")} />);
    const button = screen.getByRole("button", { name: "Dark mode" });
    expect(document.documentElement).not.toHaveClass("dark");

    await userEvent.click(button);
    expect(document.documentElement).toHaveClass("dark");
    expect(localStorage.getItem(THEME_KEY)).toBe("dark");
    expect(screen.getByRole("button", { name: "Light mode" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );

    await userEvent.click(screen.getByRole("button", { name: "Light mode" }));
    expect(document.documentElement).not.toHaveClass("dark");
    expect(localStorage.getItem(THEME_KEY)).toBe("light");
  });

  it("does not save the OS default on first render", () => {
    vi.stubGlobal("matchMedia", () => ({ matches: true }));
    render(<ThemeToggle s={t("fr")} />);
    expect(document.documentElement).toHaveClass("dark");
    expect(screen.getByRole("button", { name: "Mode clair" })).toBeInTheDocument();
    expect(localStorage.getItem(THEME_KEY)).toBeNull();
  });
});
