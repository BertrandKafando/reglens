import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { AskResponse } from "./api/client";
import App from "./App";
import { MIXED, RESPONSE, SQL_RESULT } from "./test-fixtures";

const USERS = [
  { email: null, name: "Anonymous" },
  { email: "alice@bank.example", name: "Alice — Compliance" },
];

function sse(events: [string, unknown][]): string {
  return events.map(([e, d]) => `event: ${e}\ndata: ${JSON.stringify(d)}\n\n`).join("");
}

function streamOf(response: AskResponse): string {
  return sse([
    ["route", { route: response.route, register_allowed: response.register_allowed }],
    ["retrieved", response.retrieved],
    ...(response.sql ? ([["sql", response.sql]] as [string, unknown][]) : []),
    ["token", "Streaming "],
    ["token", "draft"],
    ["answer", response],
  ]);
}

function mockFetch(body: string = streamOf(RESPONSE), status = 200) {
  const calls: { url: string; body?: unknown }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, body: init?.body ? JSON.parse(String(init.body)) : undefined });
      if (url.endsWith("/users")) return new Response(JSON.stringify(USERS), { status: 200 });
      return new Response(body, { status });
    }),
  );
  return calls;
}

afterEach(() => vi.unstubAllGlobals());

async function askQuestion(text = "Exit plans?") {
  await userEvent.type(screen.getByRole("textbox"), text);
  await userEvent.click(screen.getByRole("button", { name: "Envoyer" }));
}

describe("App", () => {
  it("streams the question with the selected demo user and strategy", async () => {
    const calls = mockFetch();
    render(<App />);
    await userEvent.selectOptions(
      await screen.findByLabelText("Question posée par"),
      "alice@bank.example",
    );
    await userEvent.selectOptions(screen.getByLabelText("Découpage"), "B");
    await askQuestion();

    await waitFor(() => expect(screen.getByTestId("answer")).toHaveTextContent("Every 12 months"));
    const ask = calls.find((c) => c.url.endsWith("/ask/stream"));
    expect(ask?.body).toEqual({
      question: "Exit plans?",
      user: "alice@bank.example",
      strategy: "B",
    });
    expect(screen.getByText("user:alice@bank.example")).toBeInTheDocument();
    // the streamed draft is replaced by the authoritative final answer
    expect(screen.queryByText(/Streaming draft/)).toBeNull();
  });

  it("shows the agent steps, the SQL that ran and its result", async () => {
    mockFetch(streamOf(MIXED));
    render(<App />);
    await askQuestion("Which critical providers have no exit plan?");

    await screen.findByText(/NimbusCloud has no tested exit plan/);
    const steps = screen.getByRole("list", { name: "Étapes" });
    expect(within(steps).getByText(/textes \+ registre/)).toBeInTheDocument();
    expect(within(steps).getByText(/2 extraits/)).toBeInTheDocument();
    expect(screen.getByTestId("executed-sql")).toHaveTextContent(SQL_RESULT.executed_sql!);
    expect(screen.getByRole("cell", { name: "NimbusCloud" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Register of information/ })).toBeInTheDocument();
  });

  it("says when the user may not query the register", async () => {
    mockFetch(streamOf({ ...RESPONSE, route: "both", register_allowed: false }));
    render(<App />);
    await askQuestion();
    expect(await screen.findByText(/ne peut pas interroger le registre/)).toBeInTheDocument();
    expect(screen.queryByTestId("sql-panel")).toBeNull();
  });

  it("answers a greeting without sources or SQL", async () => {
    const chat: AskResponse = {
      ...RESPONSE,
      route: "chat",
      retrieved: [],
      answer: {
        ...RESPONSE.answer,
        status: "conversation",
        text: "Bonjour ! Je suis RegLens.",
        citations: [],
      },
    };
    mockFetch(streamOf(chat));
    render(<App />);
    await askQuestion("Bonjour !");

    await waitFor(() => expect(screen.getByTestId("answer")).toHaveTextContent("Je suis RegLens"));
    const steps = screen.getByRole("list", { name: "Étapes" });
    expect(within(steps).getByText(/conversation/)).toBeInTheDocument();
    expect(within(steps).getByText("Recherche").closest("li")).toHaveAttribute(
      "data-state",
      "skipped",
    );
    expect(screen.queryByTestId("sql-panel")).toBeNull();
    expect(screen.queryByText("Citations")).toBeNull();
  });

  it("shows a stream error", async () => {
    mockFetch(sse([["error", { status: 503, detail: "LLM budget exceeded" }]]));
    render(<App />);
    await askQuestion();
    expect(await screen.findByRole("alert")).toHaveTextContent("LLM budget exceeded");
  });

  it("always shows the disclaimer", async () => {
    mockFetch();
    render(<App />);
    await waitFor(() => expect(screen.getByText(/pas un conseil juridique/)).toBeInTheDocument());
  });
});
