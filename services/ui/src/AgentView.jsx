const LABELS = {
  step: "step",
  tool_call: "tool call",
  cost: "cost",
  approval_request: "needs approval",
  approval_resolved: "approval answered",
  question: "question",
  answered: "answered",
  result: "result",
  error: "error",
  done: "done",
};

const STATUS_TEXT = {
  idle: "",
  starting: "Starting",
  running: "Agents are working",
  done: "Finished",
  failed: "The run failed",
  ended: "The connection closed",
  stopped: "Stopped. Nothing more was spent.",
};

export function describe(event) {
  const data = event.data || {};
  if (event.type === "tool_call") return `${data.name || "tool"} ${data.summary || ""}`.trim();
  if (event.type === "cost") return `spent $${Number(data.cost_usd ?? 0).toFixed(4)}`;
  if (event.type === "result") return "result ready";
  if (event.type === "approval_request") return data.reason || "waiting for your decision";
  if (event.type === "question") return "the agents need more information";
  if (event.type === "done") return "all steps complete";
  if (event.type === "error") return typeof data.detail === "string" ? data.detail : "something failed";
  return data.detail || data.action || event.type;
}

export function totalCost(events) {
  let total = 0;
  for (const event of events) {
    if (event.type === "cost") total += Number(event.data?.cost_usd ?? 0);
  }
  return total;
}

export default function AgentView({ events, status }) {
  const spent = totalCost(events);
  return (
    <section className="card" aria-label="Live agent view">
      <h2>What the agents are doing</h2>
      <p role="status" className={`status ${status}`}>
        {STATUS_TEXT[status] || status}
        {spent > 0 && <span className="muted"> (spent so far ${spent.toFixed(4)})</span>}
      </p>
      {events.length === 0 ? (
        <p className="muted">Nothing yet.</p>
      ) : (
        <ol className="events">
          {events.map((event, i) => (
            <li key={event.seq ?? i} className={`event ${event.type}`}>
              <span className="badge">{event.agent || LABELS[event.type] || event.type}</span>
              <span className="kind">{LABELS[event.type] || event.type}</span>
              <span>{describe(event)}</span>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
