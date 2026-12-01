import { ApiError, apiBase, detailText, getToken } from "./api.js";

/** Split a chunk of server sent events text into complete events and the unfinished rest. */
export function parseSse(buffer) {
  const events = [];
  const parts = buffer.split("\n\n");
  const rest = parts.pop() ?? "";
  for (const part of parts) {
    const data = part
      .split("\n")
      .filter((line) => line.startsWith("data:"))
      .map((line) => line.slice(5).trim())
      .join("\n");
    if (!data) continue; // keepalive comment
    try {
      events.push(JSON.parse(data));
    } catch {
      // a broken line must not stop the stream
    }
  }
  return { events, rest };
}

/**
 * Follow a run. The browser EventSource cannot send an Authorization header, so this reads the
 * stream with fetch. Resolves when the stream ends, rejects with ApiError on a bad start.
 */
export async function streamEvents(runId, onEvent, signal) {
  const token = getToken();
  const response = await fetch(`${apiBase()}/runs/${encodeURIComponent(runId)}/events`, {
    headers: { Accept: "text/event-stream", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    signal,
  });
  if (!response.ok) {
    let data = null;
    try {
      data = await response.json();
    } catch {
      data = null;
    }
    throw new ApiError(response.status, detailText(data, `Progress stream failed (${response.status})`));
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
    const parsed = parseSse(buffer);
    buffer = parsed.rest;
    parsed.events.forEach(onEvent);
  }
}
