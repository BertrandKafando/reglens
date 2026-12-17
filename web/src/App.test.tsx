import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { AskResponse } from "./api/client";
import App from "./App";
import { MIXED, RESPONSE, SQL_RESULT } from "./test-fixtures";

const ME = { email: "alice@bank.example", name: "Alice — Compliance", register_allowed: true };
const CONV = {
  id: "c1",
  title: "Exit plans?",
  created_at: "2026-12-14T09:00:00Z",
  updated_at: "2026-12-14T09:00:00Z",
};

function sse(events: [string, unknown][]): string {
  return events.map(([e, d]) => `event: ${e}\ndata: ${JSON.stringify(d)}\n\n`).join("");
}

function streamOf(response: AskResponse, extra: [string, unknown][] = []): string {
  return sse([
    ...extra,
    ["route", { route: response.route, register_allowed: response.register_allowed }],
    ["retrieved", response.retrieved],
    ...(response.sql ? ([["sql", response.sql]] as [string, unknown][]) : []),
    ["token", "Streaming "],
    ["token", "draft"],
    ["answer", { ...response, conversation_id: "c1" }],
  ]);
}

type Options = { loggedIn?: boolean; stream?: string; conversations?: unknown[] };

function mockFetch({
  loggedIn = true,
  stream = streamOf(RESPONSE),
  conversations = [],
}: Options = {}) {
  const calls: { url: string; method: string; body?: unknown }[] = [];
  let session = loggedIn;
  const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      calls.push({ url, method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
      if (url.endsWith("/auth/login")) {
        const { password } = JSON.parse(String(init?.body));
        if (password !== "good password") return json({ detail: "invalid" }, 401);
        session = true;
        return json(ME);
      }
      if (url.endsWith("/auth/logout")) {
        session = false;
        return new Response(null, { status: 204 });
      }
      if (!session) return json({ detail: "not logged in" }, 401);
      if (url.endsWith("/auth/me")) return json(ME);
      if (url.endsWith("/conversations")) return json(conversations);
      if (url.endsWith("/conversations/c1") && method === "GET")
        return json({
          ...CONV,
          turns: [{ question: "Exit plans?", response: RESPONSE, created_at: CONV.created_at }],
        });
      if (url.endsWith("/conversations/c1")) return new Response(null, { status: 204 });
      if (url.endsWith("/ask/stream")) return new Response(stream, { status: 200 });
      return json({ detail: "not found" }, 404);
    }),
  );
  return calls;
}

afterEach(() => vi.unstubAllGlobals());

async function askQuestion(text = "Exit plans?") {
  await userEvent.type(await screen.findByRole("textbox"), text);
  await userEvent.click(screen.getByRole("button", { name: "Envoyer" }));
}

describe("App", () => {
  it("shows the sign-in page without a session, then signs in", async () => {
    const calls = mockFetch({ loggedIn: false });
    render(<App />);
    await userEvent.type(await screen.findByLabelText("E-mail"), "alice@bank.example");
    await userEvent.type(screen.getByLabelText("Mot de passe"), "wrong");
    await userEvent.click(screen.getByRole("button", { name: "Se connecter" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("incorrect");

    await userEvent.type(screen.getByLabelText("Mot de passe"), "good password");
    await userEvent.click(screen.getByRole("button", { name: "Se connecter" }));
    expect(await screen.findByTestId("me")).toHaveTextContent("Alice — Compliance");
    expect(calls.some((c) => c.url.endsWith("/conversations"))).toBe(true);
    expect(screen.getByText(/pas un conseil juridique/)).toBeInTheDocument();
  });

  it("asks as the signed-in user, never sending an identity", async () => {
    const calls = mockFetch();
    render(<App />);
    await userEvent.selectOptions(await screen.findByLabelText("Découpage"), "B");
    await askQuestion();

    await waitFor(() => expect(screen.getByTestId("answer")).toHaveTextContent("Every 12 months"));
    const ask = calls.find((c) => c.url.endsWith("/ask/stream"));
    expect(ask?.body).toEqual({ question: "Exit plans?", strategy: "B", conversation_id: null });
    expect(screen.queryByText(/Streaming draft/)).toBeNull();
  });

  it("continues the conversation and shows the rewritten follow-up", async () => {
    const calls = mockFetch({
      stream: streamOf({ ...RESPONSE, standalone_question: "How often are GDPR plans tested?" }, [
        ["standalone", "How often are GDPR plans tested?"],
      ]),
    });
    render(<App />);
    await askQuestion("Exit plans?");
    await screen.findByText(/Every 12 months/);
    await askQuestion("Et pour le RGPD ?");

    await waitFor(() => expect(screen.getAllByTestId("standalone")).toHaveLength(2));
    const asks = calls.filter((c) => c.url.endsWith("/ask/stream"));
    expect((asks[1]?.body as { conversation_id: string }).conversation_id).toBe("c1");
  });

  it("reopens a saved conversation from the list", async () => {
    mockFetch({ conversations: [CONV] });
    render(<App />);
    await userEvent.click(await screen.findByRole("button", { name: "Exit plans?" }));
    expect(await screen.findByTestId("answer")).toHaveTextContent("Every 12 months");
  });

  it("shows the agent steps, the SQL that ran and its result", async () => {
    mockFetch({ stream: streamOf(MIXED) });
    render(<App />);
    await askQuestion("Which critical providers have no exit plan?");

    await screen.findByText(/NimbusCloud has no tested exit plan/);
    const steps = screen.getByRole("list", { name: "Étapes" });
    expect(within(steps).getByText(/textes \+ registre/)).toBeInTheDocument();
    expect(screen.getByTestId("executed-sql")).toHaveTextContent(SQL_RESULT.executed_sql!);
    expect(screen.getByRole("cell", { name: "NimbusCloud" })).toBeInTheDocument();
  });

  it("says when the user may not query the register", async () => {
    mockFetch({ stream: streamOf({ ...RESPONSE, route: "both", register_allowed: false }) });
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
    mockFetch({ stream: streamOf(chat) });
    render(<App />);
    await askQuestion("Bonjour !");
    await waitFor(() => expect(screen.getByTestId("answer")).toHaveTextContent("Je suis RegLens"));
    const steps = screen.getByRole("list", { name: "Étapes" });
    expect(within(steps).getByText("Recherche").closest("li")).toHaveAttribute(
      "data-state",
      "skipped",
    );
  });

  it("goes back to sign-in when the session ends", async () => {
    mockFetch({ stream: sse([["error", { status: 401, detail: "not logged in" }]]) });
    render(<App />);
    await askQuestion();
    expect(await screen.findByRole("button", { name: "Se connecter" })).toBeInTheDocument();
  });

  it("signs out", async () => {
    mockFetch();
    render(<App />);
    await userEvent.click(await screen.findByRole("button", { name: "Se déconnecter" }));
    expect(await screen.findByRole("button", { name: "Se connecter" })).toBeInTheDocument();
  });
});
