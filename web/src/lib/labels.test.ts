import { describe, expect, it } from "vitest";

import { isInternal, isRegister, shortTitle, sourceLabel, splitCitations } from "./labels";

describe("labels", () => {
  it("tells register results apart from internal documents", () => {
    const register = { chunk_id: "register:0123abcd", regulation: null };
    expect(isRegister(register)).toBe(true);
    expect(isInternal(register)).toBe(false);
    expect(isInternal({ chunk_id: "def:A:4. Testing:0", regulation: null })).toBe(true);
    expect(isInternal({ chunk_id: "abc:A:Art. 28:0", regulation: "DORA" })).toBe(false);
  });

  it("labels a regulation by name and article", () => {
    expect(sourceLabel({ regulation: "AI_ACT", article: "Art. 5", doc_title: "x" })).toBe(
      "AI Act Art. 5",
    );
  });

  it("labels an internal document by short title and section", () => {
    expect(
      sourceLabel({
        regulation: null,
        article: "4. Testing",
        doc_title: "Exit Plan Standard (SYNTHETIC)",
      }),
    ).toBe("Exit Plan Standard · 4. Testing");
    expect(shortTitle("Procédure TIC [FR] (SYNTHÉTIQUE)")).toBe("Procédure TIC");
  });

  it("splits citation markers", () => {
    expect(splitCitations("A [1]. B [2][3]")).toEqual([
      { kind: "text", text: "A " },
      { kind: "cite", n: 1 },
      { kind: "text", text: ". B " },
      { kind: "cite", n: 2 },
      { kind: "cite", n: 3 },
    ]);
  });
});
