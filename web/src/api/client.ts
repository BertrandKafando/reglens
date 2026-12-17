// Typed API client. Every type comes from schema.d.ts, generated from the FastAPI
// OpenAPI schema (`pnpm gen:api`): never write API types by hand.
import { readSse } from "../lib/sse";
import type { components } from "./schema";

type Schemas = components["schemas"];
export type AskRequest = Schemas["AskRequest"];
export type AskResponse = Schemas["AskResponse"];
export type Answer = Schemas["Answer"];
export type Citation = Schemas["Citation"];
export type RetrievedChunk = Schemas["RetrievedChunk"];
export type Me = Schemas["Me"];
export type Conversation = Schemas["ConversationOut"];
export type ConversationDetail = Schemas["ConversationDetail"];
export type Strategy = Schemas["ChunkStrategy"];

export class ApiError extends Error {
  readonly status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

const BASE = "/api";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...init?.headers },
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = (await res.json()) as { detail?: unknown };
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, detail);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export type SqlResult = Schemas["SqlResultOut"];
export type Route = AskResponse["route"];

/** Progress of a streamed answer (POST /ask/stream); `answer` is the authoritative end. */
export type StreamHandlers = {
  onStandalone?: (question: string) => void;
  onRoute?: (route: Route, registerAllowed: boolean) => void;
  onRetrieved?: (chunks: RetrievedChunk[]) => void;
  onSql?: (sql: SqlResult) => void;
  onToken?: (token: string) => void;
};

async function askStream(
  body: AskRequest,
  handlers: StreamHandlers,
  signal?: AbortSignal,
): Promise<AskResponse> {
  const res = await fetch(`${BASE}/ask/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
    body: JSON.stringify(body),
    signal,
  });
  if (!res.ok || !res.body) {
    let detail = res.statusText;
    try {
      const err = (await res.json()) as { detail?: unknown };
      if (typeof err.detail === "string") detail = err.detail;
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, detail);
  }
  for await (const { event, data } of readSse(res.body)) {
    const payload: unknown = JSON.parse(data);
    switch (event) {
      case "standalone":
        handlers.onStandalone?.(payload as string);
        break;
      case "route": {
        const p = payload as { route: Route; register_allowed: boolean };
        handlers.onRoute?.(p.route, p.register_allowed);
        break;
      }
      case "retrieved":
        handlers.onRetrieved?.(payload as RetrievedChunk[]);
        break;
      case "sql":
        handlers.onSql?.(payload as SqlResult);
        break;
      case "token":
        handlers.onToken?.(payload as string);
        break;
      case "answer":
        return payload as AskResponse;
      case "error": {
        const p = payload as { status: number; detail: string };
        throw new ApiError(p.status, p.detail);
      }
    }
  }
  throw new ApiError(502, "stream ended without an answer");
}

// The session is an HttpOnly cookie set by /auth/login: the UI never sees the token.
export const api = {
  askStream,
  me: () => request<Me>("/auth/me"),
  login: (email: string, password: string) =>
    request<Me>("/auth/login", { method: "POST", body: JSON.stringify({ email, password }) }),
  logout: () => request<void>("/auth/logout", { method: "POST" }),
  conversations: () => request<Conversation[]>("/conversations"),
  conversation: (id: string) =>
    request<ConversationDetail>(`/conversations/${encodeURIComponent(id)}`),
  deleteConversation: (id: string) =>
    request<void>(`/conversations/${encodeURIComponent(id)}`, { method: "DELETE" }),
  article: (chunkId: string) => request<RetrievedChunk>(`/articles/${encodeURIComponent(chunkId)}`),
};
