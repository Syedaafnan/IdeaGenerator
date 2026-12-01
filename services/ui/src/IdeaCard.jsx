import { useState } from "react";
import { api } from "./api.js";
import { percent, verdictClass } from "./util.js";

function EvidenceList({ evidence, ids }) {
  const items = ids.map((id) => evidence.find((e) => e.evidence_id === id)).filter(Boolean);
  if (items.length === 0) return <p className="muted">No evidence items attached.</p>;
  return (
    <ul className="evidence">
      {items.map((e) => (
        <li key={e.evidence_id}>
          <a href={e.url} target="_blank" rel="noreferrer noopener">
            {e.source}
          </a>
          <span className="muted"> {e.snippet}</span>
        </li>
      ))}
    </ul>
  );
}

/**
 * One idea from Discover. The item comes from the idea generator (evidence, competitors, debate)
 * or from the orchestrator (the same idea already validated, with a verdict).
 */
export default function IdeaCard({ item, onValidate }) {
  const { idea } = item;
  const verdict = item.verdict && typeof item.verdict === "object" ? item.verdict : null;
  const [open, setOpen] = useState(false);
  const [saved, setSaved] = useState("");
  const [error, setError] = useState("");

  async function save() {
    setError("");
    try {
      const out = await api.saveIdea({
        idea_id: idea.idea_id,
        title: idea.title,
        description: idea.description,
        target_user: idea.target_user,
        core_features: idea.core_features || [],
        estimated_hours: idea.estimated_hours ?? undefined,
      });
      setSaved(`Saved as version ${out.version}`);
    } catch (e) {
      setError(e.message);
    }
  }

  const accepted = (item.objections || []).filter((o) => o.accepted);
  const hasDetails = (item.gap_evidence_ids || []).length > 0 || (item.debate || []).length > 0;
  return (
    <article className="card idea">
      <header>
        <h3>{idea.title}</h3>
        {verdict ? (
          <span className={`verdict-label small ${verdictClass(verdict.verdict)}`}>
            {verdict.verdict}
            {verdict.score != null ? ` ${Number(verdict.score).toFixed(0)}` : ""}
          </span>
        ) : item.fit_score != null ? (
          <span className="score" title="How well the idea fits your profile">
            fit {percent(item.fit_score)}
          </span>
        ) : null}
      </header>
      <p>{idea.description}</p>
      <p className="muted">
        For {idea.target_user}. About {Math.round(idea.estimated_hours || 0)} hours.
        {item.niche_name ? ` Gap in ${item.niche_name}.` : ""}
      </p>
      {idea.core_features?.length > 0 && (
        <ul>
          {idea.core_features.map((f) => (
            <li key={f}>{f}</li>
          ))}
        </ul>
      )}
      {item.reason && <p className="muted">{item.reason}</p>}
      {item.error && (
        <p role="alert" className="error">
          Could not be validated: {item.error}
        </p>
      )}
      {accepted.length > 0 && (
        <p className="muted">
          Objections kept by the critic:{" "}
          {accepted.map((o) => `${o.dimension}: ${o.text}`).join("; ")}
        </p>
      )}
      <div className="row">
        <button type="button" onClick={() => onValidate?.(item)}>
          {verdict ? "Open in Validate" : "Validate this idea"}
        </button>
        <button type="button" className="secondary" onClick={save} disabled={!!saved}>
          {saved || "Save idea"}
        </button>
        {hasDetails && (
          <button type="button" className="link" onClick={() => setOpen(!open)} aria-expanded={open}>
            {open ? "Hide evidence" : "Show evidence and debate"}
          </button>
        )}
      </div>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {open && (
        <div className="details">
          <h4>Evidence behind the gap</h4>
          <EvidenceList evidence={item.evidence || []} ids={item.gap_evidence_ids || []} />
          {item.competitors?.length > 0 && (
            <>
              <h4>Similar products found</h4>
              <ul>
                {item.competitors.map((c) => (
                  <li key={c.evidence_id}>
                    <a href={c.url} target="_blank" rel="noreferrer noopener">
                      {c.title}
                    </a>
                  </li>
                ))}
              </ul>
            </>
          )}
          <h4>Debate</h4>
          <ol>
            {(item.debate || []).map((r) => (
              <li key={r.round}>
                Round {r.round}: {r.action}. {r.note}
              </li>
            ))}
          </ol>
        </div>
      )}
    </article>
  );
}
