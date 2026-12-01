import { useState } from "react";
import { api } from "./api.js";
import { DIMENSIONS, dimensionLabel, percent, verdictClass } from "./util.js";

/** The result may be {verdict: {...}, scores: [...]} or a flat verdict object. */
export function unpack(result) {
  const verdict = result && typeof result.verdict === "object" ? result.verdict : result || {};
  return {
    verdict,
    scores: result?.scores || verdict.scores || [],
    version: result?.version ?? null,
    idea: result?.idea || null,
    evidence: result?.evidence || [],
    fromCache: !!result?.from_cache,
  };
}

/** Why the system abstained, in plain words. It never guesses. */
export function insufficientReasons(verdict, scores) {
  const reasons = [];
  for (const gate of verdict.gates || []) {
    if (gate.gate === "evidence" && !gate.passed) {
      reasons.push(gate.detail || "Fewer than 3 independent sources on 2 platforms back this idea.");
    }
  }
  const abstained = scores.filter((s) => s.abstained).map((s) => dimensionLabel(s.dimension));
  if (abstained.length > 0) {
    reasons.push(`No evidence was found for: ${abstained.join(", ")}.`);
  }
  if (typeof verdict.confidence === "number" && verdict.confidence < 0.5) {
    reasons.push(`Overall confidence is ${percent(verdict.confidence)}, below the 50% needed.`);
  }
  if (reasons.length === 0) reasons.push(verdict.explanation || "The evidence is not strong enough.");
  return reasons;
}

function ScoreRow({ score, evidence, onChallenge, canChallenge }) {
  const abstained = score.abstained || score.score == null;
  return (
    <tr>
      <th scope="row">{dimensionLabel(score.dimension)}</th>
      <td>
        {abstained ? (
          <span className="muted">abstained</span>
        ) : (
          <>
            <meter min="0" max="5" value={score.score} aria-label={`${score.dimension} score`} />{" "}
            {Number(score.score).toFixed(1)} / 5
          </>
        )}
      </td>
      <td>{abstained ? "n/a" : percent(score.confidence)}</td>
      <td>
        {(score.evidence_ids || []).length === 0 ? (
          <span className="muted">no evidence</span>
        ) : (
          <ul className="chips">
            {score.evidence_ids.map((id) => {
              const item = evidence.find((e) => e.evidence_id === id);
              return (
                <li key={id}>
                  {item?.url ? (
                    <a href={item.url} target="_blank" rel="noreferrer noopener" title={item.snippet}>
                      <code>{id}</code>
                    </a>
                  ) : (
                    <code>{id}</code>
                  )}
                </li>
              );
            })}
          </ul>
        )}
        {score.rationale && <p className="muted small">{score.rationale}</p>}
      </td>
      <td>
        {canChallenge && !abstained && (
          <button type="button" className="secondary" onClick={() => onChallenge(score)}>
            Challenge
          </button>
        )}
      </td>
    </tr>
  );
}

export default function VerdictCard({ result, runId, idea: ideaDraft, ideaId, onChallengeStarted, onEdit }) {
  const { verdict, scores, version, idea, evidence, fromCache } = unpack(result);
  const [challenging, setChallenging] = useState(null);
  const [claim, setClaim] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const name = verdict.verdict || "UNKNOWN";
  const sorted = [...scores].sort(
    (a, b) =>
      DIMENSIONS.findIndex(([k]) => k === a.dimension) -
      DIMENSIONS.findIndex(([k]) => k === b.dimension),
  );

  async function submitChallenge(event) {
    event.preventDefault();
    if (!claim.trim() || !ideaDraft) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const started = await api.challenge(runId, {
        claim: claim.trim(),
        dimension: challenging.dimension,
        evidence_ids: challenging.evidence_ids || [],
        idea: ideaDraft,
        ...(ideaId ? { idea_id: ideaId } : {}),
      });
      setMessage(
        "The critic is re-checking your claim against its evidence. It stays only if the evidence supports it. Watch the steps above.",
      );
      setChallenging(null);
      setClaim("");
      onChallengeStarted?.(started.run_id);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  const whatIf = verdict.what_if;
  return (
    <article className="card verdict" aria-label="Verdict card">
      <header>
        <h2>
          {idea?.title || "Verdict"}
          {version ? <span className="muted"> (version {version})</span> : null}
        </h2>
        <p className={`verdict-label ${verdictClass(name)}`} data-testid="verdict">
          {name}
        </p>
      </header>
      <p className="numbers">
        {verdict.score != null && <span>Score {Number(verdict.score).toFixed(1)} / 100</span>}
        <span>Confidence {percent(verdict.confidence)}</span>
        <span className={verdict.borderline ? "badge warn" : "badge"}>
          {verdict.borderline ? "BORDERLINE" : "STABLE"}
        </span>
        {fromCache && <span className="badge">From cache</span>}
      </p>
      {verdict.explanation && <p>{verdict.explanation}</p>}

      {name === "INSUFFICIENT EVIDENCE" && (
        <section className="callout" aria-label="Why there is not enough evidence">
          <h3>Why the system does not decide</h3>
          <p>It says so instead of guessing. What was missing:</p>
          <ul>
            {insufficientReasons(verdict, scores).map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
        </section>
      )}

      {(verdict.gates || []).length > 0 && (
        <section aria-label="Gates">
          <h3>Gates</h3>
          <ul className="gates">
            {verdict.gates.map((g) => (
              <li key={g.gate} className={g.passed ? "pass" : "fail"}>
                <strong>{g.gate}</strong>: {g.passed ? "passed" : "failed"}
                {g.detail ? <span className="muted"> {g.detail}</span> : null}
              </li>
            ))}
          </ul>
        </section>
      )}

      {sorted.length > 0 && (
        <section aria-label="Scores">
          <h3>Six scores</h3>
          <table>
            <thead>
              <tr>
                <th>Dimension</th>
                <th>Score</th>
                <th>Confidence</th>
                <th>Evidence</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {sorted.map((s) => (
                <ScoreRow
                  key={s.dimension}
                  score={s}
                  evidence={evidence}
                  canChallenge={!!runId && !!ideaDraft}
                  onChallenge={(sc) => {
                    setChallenging(sc);
                    setClaim("");
                  }}
                />
              ))}
            </tbody>
          </table>
        </section>
      )}

      {challenging && (
        <form className="callout" onSubmit={submitChallenge} aria-label="Challenge a claim">
          <label>
            Which claim about {dimensionLabel(challenging.dimension)} do you doubt?
            <input value={claim} onChange={(e) => setClaim(e.target.value)} maxLength={1000} autoFocus />
          </label>
          <div className="row">
            <button type="submit" disabled={busy || !claim.trim()}>
              Challenge
            </button>
            <button type="button" className="secondary" onClick={() => setChallenging(null)}>
              Cancel
            </button>
          </div>
        </form>
      )}

      {verdict.borderline && (verdict.flips || []).length > 0 && (
        <section aria-label="What flips the verdict">
          <h3>What flips this verdict</h3>
          <ul>
            {verdict.flips.map((f) => (
              <li key={f.change}>
                {f.change} gives {f.verdict}
              </li>
            ))}
          </ul>
        </section>
      )}

      {whatIf && (
        <section aria-label="What would make this GO">
          <h3>What would change the verdict?</h3>
          <p>
            Raise {dimensionLabel(whatIf.dimension)} from {whatIf.from_score} to {whatIf.to_score}.
            The score becomes {Number(whatIf.resulting_score).toFixed(1)} and the verdict{" "}
            {whatIf.resulting_verdict}.
          </p>
          {onEdit && (
            <button type="button" onClick={onEdit}>
              Edit the idea and compute version 2
            </button>
          )}
        </section>
      )}

      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {message && <p role="status">{message}</p>}
    </article>
  );
}
