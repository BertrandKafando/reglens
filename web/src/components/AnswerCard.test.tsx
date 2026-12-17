import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { t } from "../i18n";
import { DORA_28, EXIT_PLAN, MIXED, RESPONSE } from "../test-fixtures";
import { AnswerCard } from "./AnswerCard";

describe("AnswerCard", () => {
  it("shows the answer, citation chips and the disclaimer", () => {
    render(<AnswerCard response={RESPONSE} s={t("en")} onOpen={() => {}} />);
    expect(screen.getByText("Answered")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /Exit Plan Standard · 4. Testing/ }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /DORA Art. 28/ })).toBeInTheDocument();
    expect(screen.getByText(/not legal advice/)).toBeInTheDocument();
  });

  it("opens the right chunk from an inline marker and from a chip", async () => {
    const onOpen = vi.fn();
    render(<AnswerCard response={RESPONSE} s={t("en")} onOpen={onOpen} />);
    await userEvent.click(screen.getByRole("button", { name: "source 2" }));
    expect(onOpen).toHaveBeenLastCalledWith(EXIT_PLAN.chunk_id);
    await userEvent.click(screen.getByRole("button", { name: /DORA Art. 28/ }));
    expect(onOpen).toHaveBeenLastCalledWith(DORA_28.chunk_id);
  });

  it("drops a marker that points at no retrieved chunk", () => {
    const response = { ...RESPONSE, answer: { ...RESPONSE.answer, text: "Ghost [9]." } };
    render(<AnswerCard response={response} s={t("en")} onOpen={() => {}} />);
    expect(screen.queryByRole("button", { name: "source 9" })).toBeNull();
  });

  it("maps the marker after the chunks to the register result", async () => {
    const onOpen = vi.fn();
    render(<AnswerCard response={MIXED} s={t("en")} onOpen={onOpen} />);
    await userEvent.click(screen.getByRole("button", { name: "source 3" }));
    expect(onOpen).toHaveBeenLastCalledWith("register:0123456789abcdef");
    expect(
      screen.getByRole("button", { name: /Register of information · SQL query/ }),
    ).toBeInTheDocument();
  });

  it("shows insufficient evidence without citations", () => {
    const response = {
      ...RESPONSE,
      answer: {
        ...RESPONSE.answer,
        status: "insufficient_evidence" as const,
        text: "No.",
        citations: [],
      },
    };
    render(<AnswerCard response={response} s={t("fr")} onOpen={() => {}} />);
    expect(screen.getByText("Preuves insuffisantes")).toBeInTheDocument();
    expect(screen.queryByText("Citations")).toBeNull();
  });

  it("lists the guardrails that acted, once per kind, without personal data", () => {
    const response = {
      ...RESPONSE,
      guardrails: [
        { rule: "pii.email", action: "redacted" as const, detail: "" },
        { rule: "pii.phone", action: "redacted" as const, detail: "" },
        { rule: "injection.source.override", action: "dropped_source" as const, detail: "c9" },
      ],
    };
    render(<AnswerCard response={response} s={t("en")} onOpen={() => {}} />);
    const box = screen.getByTestId("guardrails");
    expect(box).toHaveTextContent("Personal data masked before the model");
    expect(box).toHaveTextContent(/Source set aside \(it contained instructions\)\s*\(c9\)/);
    expect(box.querySelectorAll("li")).toHaveLength(2);
  });

  it("shows no guardrail section when none acted", () => {
    render(<AnswerCard response={RESPONSE} s={t("en")} onOpen={() => {}} />);
    expect(screen.queryByTestId("guardrails")).toBeNull();
  });
});
