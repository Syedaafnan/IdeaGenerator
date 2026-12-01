import { useEffect, useState, useRef } from "react";
import AgentView from "./AgentView.jsx";
import ApprovalPanel from "./ApprovalPanel.jsx";
import VerdictCard from "./VerdictCard.jsx";
import { api } from "./api.js";
import { useRun } from "./useRun.js";
import { splitLines } from "./util.js";

const EMPTY = {
  title: "",
  description: "",
  target_user: "",
  features: "",
  hours: "",
  budget: "",
  estimate: "",
};

function fromIdea(idea) {
  if (!idea) return EMPTY;
  return {
    title: idea.title || "",
    description: idea.description || "",
    target_user: idea.target_user || "",
    features: (idea.core_features || []).join("\n"),
    hours: idea.estimated_hours != null ? String(Math.round(idea.estimated_hours)) : "",
    budget: "",
    estimate: "",
  };
}

function Questions({ runId, request, onAnswered }) {
  const questions = request.questions || [];
  const [answers, setAnswers] = useState({});
  const [error, setError] = useState("");

  async function submit(event) {
    event.preventDefault();
    const missing = questions.filter((q) => !(answers[q.id] || "").trim());
    if (missing.length > 0) {
      setError("Please answer every question, they change the result.");
      return;
    }
    try {
      await api.answers(runId, answers);
      onAnswered();
    } catch (e) {
      setError(e.message);
    }
  }

  return (
    <form className="card warn" onSubmit={submit} aria-label="Clarifying questions">
      <h2>A few questions first</h2>
      <p className="muted">Only questions that change the result are asked.</p>
      {questions.map((q) => (
        <label key={q.id}>
          {q.text}
          <input
            value={answers[q.id] || ""}
            onChange={(e) => setAnswers({ ...answers, [q.id]: e.target.value })}
            maxLength={2000}
          />
        </label>
      ))}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <button type="submit">Send answers</button>
    </form>
  );
}

export default function Validate({ initialIdea }) {
  const [form, setForm] = useState(fromIdea(initialIdea));
  const [formError, setFormError] = useState("");
  const [result, setResult] = useState(null);
  const [lastIdea, setLastIdea] = useState(null);
  // The id the idea has in the student's list. It is set by the first save and reused, so editing the
  // idea and validating again becomes version 2 of the same idea, not a new idea.
  const [ideaId, setIdeaId] = useState(initialIdea?.idea_id ?? null);
  const [savedNote, setSavedNote] = useState("");
  const recorded = useRef(new Set());
  const { run, begin, follow, stop, clearApproval, clearQuestions } = useRun();
  const busy = run.status === "starting" || run.status === "running";

  useEffect(() => {
    setForm(fromIdea(initialIdea));
    setIdeaId(initialIdea?.idea_id ?? null);
    setSavedNote("");
  }, [initialIdea]);

  useEffect(() => {
    if (run.result) setResult(run.result);
  }, [run.result]);

  // When a validation finishes (also a challenge run), save it to the history once.
  useEffect(() => {
    if (!run.result || !run.runId || !lastIdea?.idea) return;
    if (!run.result.verdict && !run.result.verdict?.verdict) return;
    if (recorded.current.has(run.runId)) return;
    recorded.current.add(run.runId);
    (async () => {
      try {
        const body = { idea: lastIdea.idea };
        const id = ideaId ?? lastIdea.idea_id;
        if (id) body.idea_id = id;
        const out = await api.recordRun(run.runId, body);
        if (out?.idea?.idea_id) setIdeaId(out.idea.idea_id);
        setSavedNote(
          out?.idea?.version
            ? `Saved to your history as version ${out.idea.version} of this idea.`
            : "Saved to your history.",
        );
      } catch (e) {
        setSavedNote(`Could not save this run to your history: ${e.message}`);
      }
    })();
  }, [run.result, run.runId]);

  const set = (key) => (event) => setForm({ ...form, [key]: event.target.value });

  function start(event) {
    event.preventDefault();
    setFormError("");
    if (!form.title.trim() || !form.description.trim() || !form.target_user.trim()) {
      setFormError("Give the idea a title, a description and a target user.");
      return;
    }
    const hours = form.hours === "" ? undefined : Number(form.hours);
    if (hours !== undefined && !(hours >= 0)) {
      setFormError("Estimated hours must be a positive number.");
      return;
    }
    const idea = {
      title: form.title.trim(),
      description: form.description.trim(),
      target_user: form.target_user.trim(),
      core_features: splitLines(form.features),
    };
    if (hours !== undefined) idea.estimated_hours = hours;
    const body = { idea };
    const knownId = ideaId ?? initialIdea?.idea_id;
    if (knownId) body.idea_id = knownId;
    const budget = form.budget === "" ? undefined : Number(form.budget);
    const estimate = form.estimate === "" ? undefined : Number(form.estimate);
    if ((budget !== undefined && !(budget > 0)) || (estimate !== undefined && !(estimate >= 0))) {
      setFormError("The cost limit must be above 0 and the estimated cost cannot be negative.");
      return;
    }
    if (budget !== undefined) body.budget_usd = budget;
    if (estimate !== undefined) body.estimated_cost_usd = estimate;
    setLastIdea({ idea, idea_id: body.idea_id });
    setSavedNote("");
    setResult(null);
    begin(() => api.startValidate(body));
  }

  function editForVersionTwo() {
    document.querySelector('form[aria-label="Validate an idea"] input')?.focus();
    window.scrollTo?.({ top: 0, behavior: "smooth" });
  }

  return (
    <div>
      <form className="card" onSubmit={start} aria-label="Validate an idea" noValidate>
        <h1>Validate an idea</h1>
        <label>
          Title
          <input value={form.title} onChange={set("title")} maxLength={200} />
        </label>
        <label>
          Description
          <textarea rows="4" value={form.description} onChange={set("description")} maxLength={4000} />
        </label>
        <label>
          Who is it for?
          <input value={form.target_user} onChange={set("target_user")} maxLength={300} />
        </label>
        <label>
          Core features (one per line)
          <textarea rows="3" value={form.features} onChange={set("features")} />
        </label>
        <label>
          Estimated hours (optional)
          <input type="number" min="0" value={form.hours} onChange={set("hours")} />
        </label>
        <details>
          <summary>Cost limit (optional)</summary>
          <div className="row">
            <label>
              Budget in USD
              <input type="number" min="0" step="0.01" value={form.budget} onChange={set("budget")} />
            </label>
            <label>
              Estimated cost in USD
              <input
                type="number"
                min="0"
                step="0.01"
                value={form.estimate}
                onChange={set("estimate")}
              />
            </label>
          </div>
          <p className="muted small">
            If a step would go over the budget, the system states the cost and waits for you.
          </p>
        </details>
        {formError && (
          <p role="alert" className="error">
            {formError}
          </p>
        )}
        <button type="submit" disabled={busy}>
          {busy ? "Working" : "Get a verdict"}
        </button>
      </form>

      {run.status === "failed" && (
        <div role="alert" className="card error">
          <p>
            {run.errorStatus === 501
              ? "Validate needs the orchestrator service, which is not running yet."
              : run.error}
          </p>
        </div>
      )}

      {run.status !== "idle" && <AgentView events={run.events} status={run.status} />}

      {run.questions && (
        <Questions runId={run.runId} request={run.questions} onAnswered={clearQuestions} />
      )}
      {run.approval && (
        <ApprovalPanel
          runId={run.runId}
          request={run.approval}
          onAnswered={(approved) => (approved ? clearApproval() : stop())}
        />
      )}
      {result && (
        <VerdictCard
          result={result}
          runId={run.runId}
          idea={lastIdea?.idea}
          ideaId={ideaId ?? lastIdea?.idea_id}
          onChallengeStarted={follow}
          onEdit={editForVersionTwo}
        />
      )}
      {result && savedNote && (
        <p className="muted small" role="status" data-testid="saved-note">
          {savedNote}
        </p>
      )}
    </div>
  );
}
