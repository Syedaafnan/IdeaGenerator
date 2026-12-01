import { useState } from "react";
import { api } from "./api.js";

const money = (value) => (value == null ? "an unknown amount" : `$${Number(value).toFixed(2)}`);

/** Shown when the run wants to go over its budget. The run waits until the student decides. */
export default function ApprovalPanel({ runId, request, onAnswered }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function answer(approve) {
    setBusy(true);
    setError("");
    try {
      await api.approval(runId, approve);
      onAnswered?.(approve);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card warn" role="alertdialog" aria-label="Approval needed">
      <h2>This deep search costs extra</h2>
      <p>{request.reason || "The next step goes over the budget."}</p>
      <p>
        Approving adds <strong>{money(request.extra_usd)}</strong> to the budget of this run.
        Nothing more runs until you decide.
      </p>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <div className="row">
        <button type="button" disabled={busy} onClick={() => answer(true)}>
          Approve
        </button>
        <button type="button" className="secondary" disabled={busy} onClick={() => answer(false)}>
          Decline
        </button>
      </div>
    </section>
  );
}
