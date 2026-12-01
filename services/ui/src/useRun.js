import { useCallback, useEffect, useRef, useState } from "react";
import { streamEvents } from "./sse.js";

const MAX_EVENTS = 500;

export const initialRun = {
  runId: null,
  events: [],
  status: "idle", // idle, starting, running, done, failed, ended, stopped
  result: null,
  approval: null,
  questions: null,
  error: null,
};

/** Apply one event to the run state. Exported so it can be tested on its own. */
export function reduceRun(state, event) {
  const next = { ...state, events: [...state.events, event].slice(-MAX_EVENTS) };
  switch (event.type) {
    case "result":
      next.result = event.data;
      break;
    case "approval_request":
      next.approval = event.data;
      break;
    case "approval_resolved":
      next.approval = null;
      break;
    case "question":
      next.questions = event.data;
      break;
    case "answered":
      next.questions = null;
      break;
    case "error":
      next.status = "failed";
      next.error = typeof event.data?.detail === "string" ? event.data.detail : "The run failed.";
      break;
    case "done":
      next.status = "done";
      break;
    default:
      break;
  }
  return next;
}

/** Start a run, follow its events, and expose the state the screens need. */
export function useRun() {
  const [run, setRun] = useState(initialRun);
  const abortRef = useRef(null);

  useEffect(() => () => abortRef.current?.abort(), []);

  const begin = useCallback(async (starter) => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setRun({ ...initialRun, status: "starting" });
    try {
      const started = await starter();
      setRun((s) => ({ ...s, runId: started.run_id, status: "running" }));
      await streamEvents(started.run_id, (e) => setRun((s) => reduceRun(s, e)), controller.signal);
      setRun((s) => (s.status === "running" ? { ...s, status: "ended" } : s));
    } catch (error) {
      if (error.name === "AbortError") return;
      setRun((s) => ({ ...s, status: "failed", error: error.message, errorStatus: error.status }));
    }
  }, []);

  const clearApproval = useCallback(() => setRun((s) => ({ ...s, approval: null })), []);
  const clearQuestions = useCallback(() => setRun((s) => ({ ...s, questions: null })), []);
  /** Follow a run that already exists, for example the new run a challenge starts. */
  const follow = useCallback((runId) => begin(async () => ({ run_id: runId })), [begin]);
  /** Stop listening, for example after the student declined extra spending. */
  const stop = useCallback(() => {
    abortRef.current?.abort();
    setRun((s) => ({ ...s, status: "stopped", approval: null }));
  }, []);
  const reset = useCallback(() => {
    abortRef.current?.abort();
    setRun(initialRun);
  }, []);

  return { run, begin, follow, stop, clearApproval, clearQuestions, reset };
}
