import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  ApiError,
  api,
  apiBase,
  clearToken,
  detailText,
  getToken,
  request,
  setToken,
} from "../src/api.js";
import { parseSse, streamEvents } from "../src/sse.js";
import { reduceRun, initialRun } from "../src/useRun.js";

function jsonResponse(status, body) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function streamResponse(chunks, status = 200) {
  const encoder = new TextEncoder();
  const body = new ReadableStream({
    start(controller) {
      chunks.forEach((c) => controller.enqueue(encoder.encode(c)));
      controller.close();
    },
  });
  return new Response(body, { status, headers: { "Content-Type": "text/event-stream" } });
}

beforeEach(() => {
  window.APP_CONFIG = undefined;
});
afterEach(() => {
  vi.restoreAllMocks();
});

describe("runtime config", () => {
  it("defaults to /api and reads the address set at runtime", () => {
    expect(apiBase()).toBe("/api");
    window.APP_CONFIG = { apiBase: "https://gw.example/api/" };
    expect(apiBase()).toBe("https://gw.example/api");
  });
});

describe("token storage", () => {
  it("stores and clears the token", () => {
    expect(getToken()).toBeNull();
    setToken("abc");
    expect(getToken()).toBe("abc");
    clearToken();
    expect(getToken()).toBeNull();
  });
});

describe("request", () => {
  it("sends the bearer token and json body", async () => {
    setToken("tok");
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(jsonResponse(200, { ok: 1 }));
    await expect(request("PUT", "/profile", { a: 1 })).resolves.toEqual({ ok: 1 });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/profile");
    expect(init.headers.Authorization).toBe("Bearer tok");
    expect(init.headers["Content-Type"]).toBe("application/json");
    expect(init.body).toBe('{"a":1}');
  });

  it("turns server errors into readable messages", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(jsonResponse(422, { detail: "bad input" }));
    await expect(request("GET", "/x")).rejects.toMatchObject({ status: 422, message: "bad input" });
  });

  it("explains a network failure", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("failed"));
    await expect(request("GET", "/x")).rejects.toMatchObject({ status: 0 });
  });

  it("drops the token and tells the app when the session expired", async () => {
    setToken("old");
    const listener = vi.fn();
    window.addEventListener("auth-expired", listener);
    vi.spyOn(globalThis, "fetch").mockResolvedValue(jsonResponse(401, { detail: "log in again" }));
    await expect(api.listIdeas()).rejects.toBeInstanceOf(ApiError);
    expect(getToken()).toBeNull();
    expect(listener).toHaveBeenCalledTimes(1);
    window.removeEventListener("auth-expired", listener);
  });

  it("does not treat a wrong password as an expired session", async () => {
    const listener = vi.fn();
    window.addEventListener("auth-expired", listener);
    vi.spyOn(globalThis, "fetch").mockResolvedValue(jsonResponse(401, { detail: "wrong password" }));
    await expect(api.login("a@b.co", "x")).rejects.toMatchObject({ message: "wrong password" });
    expect(listener).not.toHaveBeenCalled();
    window.removeEventListener("auth-expired", listener);
  });

  it("builds the run endpoints", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(jsonResponse(200, {}));
    await api.compare("a b", "c");
    await api.approval("r1", false);
    const challenge = { claim: "claim", dimension: "demand", evidence_ids: ["ev:1"], idea: {} };
    await api.challenge("r1", challenge);
    const urls = fetchMock.mock.calls.map((c) => c[0]);
    expect(urls).toEqual([
      "/api/compare?a=a%20b&b=c",
      "/api/runs/r1/approval",
      "/api/runs/r1/challenge",
    ]);
    expect(JSON.parse(fetchMock.mock.calls[2][1].body)).toEqual(challenge);
  });
});

describe("detailText", () => {
  it("handles strings, validation lists and nothing", () => {
    expect(detailText({ detail: "x" }, "f")).toBe("x");
    expect(
      detailText({ detail: [{ loc: ["body", "weekly_hours"], msg: "must be greater than 0" }] }, "f"),
    ).toBe("weekly_hours: must be greater than 0");
    expect(detailText(null, "fallback")).toBe("fallback");
  });
});

describe("parseSse", () => {
  it("returns complete events and keeps the unfinished rest", () => {
    const text = 'id: 1\nevent: step\ndata: {"type":"step","seq":1}\n\n: keepalive\n\ndata: {"type":"do';
    const { events, rest } = parseSse(text);
    expect(events).toEqual([{ type: "step", seq: 1 }]);
    expect(rest).toBe('data: {"type":"do');
  });

  it("skips a broken data line instead of stopping", () => {
    const { events } = parseSse('data: {nope\n\ndata: {"type":"done"}\n\n');
    expect(events).toEqual([{ type: "done" }]);
  });
});

describe("streamEvents", () => {
  it("delivers events even when a chunk splits an event in two", async () => {
    setToken("tok");
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValue(
        streamResponse(['data: {"type":"step","seq":1}\n\nda', 'ta: {"type":"done","seq":2}\r\n\r\n']),
      );
    const seen = [];
    await streamEvents("run 1", (e) => seen.push(e.type));
    expect(seen).toEqual(["step", "done"]);
    expect(fetchMock.mock.calls[0][0]).toBe("/api/runs/run%201/events");
    expect(fetchMock.mock.calls[0][1].headers.Authorization).toBe("Bearer tok");
  });

  it("rejects when the run is not found", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(jsonResponse(404, { detail: "run not found" }));
    await expect(streamEvents("x", () => {})).rejects.toMatchObject({
      status: 404,
      message: "run not found",
    });
  });
});

describe("reduceRun", () => {
  it("collects result, approval, questions, errors and completion", () => {
    let s = initialRun;
    s = reduceRun(s, { type: "step", data: {} });
    s = reduceRun(s, { type: "approval_request", data: { reason: "deep search" } });
    expect(s.approval.reason).toBe("deep search");
    s = reduceRun(s, { type: "approval_resolved", data: {} });
    expect(s.approval).toBeNull();
    s = reduceRun(s, { type: "question", data: { questions: [{ id: "q1", text: "Hours?" }] } });
    expect(s.questions.questions).toHaveLength(1);
    s = reduceRun(s, { type: "answered", data: {} });
    expect(s.questions).toBeNull();
    s = reduceRun(s, { type: "result", data: { ranked: [] } });
    expect(s.result).toEqual({ ranked: [] });
    s = reduceRun(s, { type: "done", data: {} });
    expect(s.status).toBe("done");
    expect(s.events).toHaveLength(7);
    const failed = reduceRun(initialRun, { type: "error", data: { detail: "boom" } });
    expect(failed).toMatchObject({ status: "failed", error: "boom" });
  });

  it("keeps at most 500 events", () => {
    let s = initialRun;
    for (let i = 0; i < 520; i += 1) s = reduceRun(s, { type: "step", seq: i, data: {} });
    expect(s.events).toHaveLength(500);
    expect(s.events[0].seq).toBe(20);
  });
});
