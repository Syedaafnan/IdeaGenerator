import { useState } from "react";
import AgentView from "./AgentView.jsx";
import ApprovalPanel from "./ApprovalPanel.jsx";
import IdeaCard from "./IdeaCard.jsx";
import { api } from "./api.js";
import { useRun } from "./useRun.js";

export default function Discover({ onValidate, goToProfile }) {
  const [hint, setHint] = useState("");
  const [maxIdeas, setMaxIdeas] = useState(5);
  const { run, begin, stop, clearApproval } = useRun();
  const busy = run.status === "starting" || run.status === "running";

  function start(event) {
    event.preventDefault();
    const body = { max_ideas: Number(maxIdeas) };
    if (hint.trim()) body.niche_hint = hint.trim();
    begin(() => api.startDiscover(body));
  }

  // The idea generator returns its detailed items under "ranked" and the orchestrator returns
  // ideas it already validated under "ranked" too, so one list covers both.
  const result = run.result;
  const items = result?.ranked || [];
  return (
    <div>
      <form className="card" onSubmit={start} aria-label="Discover ideas">
        <h1>Find ideas that fit you</h1>
        <p className="muted">
          The agents look for market gaps that match your profile, propose ideas, argue against
          them, and drop the ones that evidence defeats.
        </p>
        <label>
          Niche (optional)
          <input
            value={hint}
            onChange={(e) => setHint(e.target.value)}
            placeholder="for example invoice or budget"
            maxLength={200}
          />
        </label>
        <label>
          How many ideas
          <input
            type="number"
            min="1"
            max="20"
            value={maxIdeas}
            onChange={(e) => setMaxIdeas(e.target.value)}
          />
        </label>
        <button type="submit" disabled={busy}>
          {busy ? "Working" : "Find ideas"}
        </button>
      </form>

      {run.status === "failed" && (
        <div role="alert" className="card error">
          <p>{run.error}</p>
          {run.errorStatus === 409 && (
            <button type="button" onClick={goToProfile}>
              Set up your profile
            </button>
          )}
        </div>
      )}

      {run.status !== "idle" && <AgentView events={run.events} status={run.status} />}

      {run.approval && (
        <ApprovalPanel
          runId={run.runId}
          request={run.approval}
          onAnswered={(approved) => (approved ? clearApproval() : stop())}
        />
      )}

      {result && (
        <section aria-label="Discover results">
          <h2>Ideas</h2>
          {result.note && <p className="card muted">{result.note}</p>}
          {items.map((item) => (
            <IdeaCard key={item.idea.idea_id} item={item} onValidate={onValidate} />
          ))}
          {(result.dropped || []).length > 0 && (
            <details className="card">
              <summary>{result.dropped.length} ideas were dropped</summary>
              <ul>
                {result.dropped.map((d) => (
                  <li key={d.idea.idea_id}>
                    {d.idea.title}: {d.reason}
                  </li>
                ))}
              </ul>
            </details>
          )}
        </section>
      )}
    </div>
  );
}
