import { describe, expect, it } from "vitest";

import { parseSse, readSse } from "./sse";

describe("parseSse", () => {
  it("parses complete messages and keeps the incomplete rest", () => {
    const { messages, rest } = parseSse('event: route\ndata: {"route":"rag"}\n\nevent: tok');
    expect(messages).toEqual([{ event: "route", data: '{"route":"rag"}' }]);
    expect(rest).toBe("event: tok");
  });

  it("joins multi-line data, ignores comments, accepts CRLF", () => {
    const { messages } = parseSse(": ping\r\nevent: token\r\ndata: a\r\ndata: b\r\n\r\n");
    expect(messages).toEqual([{ event: "token", data: "a\nb" }]);
  });
});

describe("readSse", () => {
  it("yields messages split across chunks", async () => {
    const enc = new TextEncoder();
    const body = new ReadableStream<Uint8Array>({
      start(c) {
        c.enqueue(enc.encode('event: token\ndata: "Hel'));
        c.enqueue(enc.encode('lo"\n\nevent: token\ndata: " world"\n\n'));
        c.close();
      },
    });
    const got = [];
    for await (const m of readSse(body)) got.push(m);
    expect(got.map((m) => JSON.parse(m.data))).toEqual(["Hello", " world"]);
  });
});
