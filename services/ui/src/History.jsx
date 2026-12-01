import { useEffect, useState } from "react";
import { api } from "./api.js";
import { verdictClass } from "./util.js";

export default function History() {
  const [items, setItems] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let alive = true;
    api
      .history()
      .then((data) => alive && setItems(data))
      .catch((e) => alive && setError(e.message));
    return () => {
      alive = false;
    };
  }, []);

  if (error)
    return (
      <p role="alert" className="error">
        {error}
      </p>
    );
  if (!items) return <p>Loading history</p>;
  return (
    <section className="card" aria-label="History">
      <h1>History</h1>
      {items.length === 0 ? (
        <p className="muted">No runs yet. Find or validate an idea first.</p>
      ) : (
        <table>
          <thead>
            <tr>
              <th>When</th>
              <th>Mode</th>
              <th>Idea</th>
              <th>Verdict</th>
              <th>Score</th>
              <th>Profile</th>
            </tr>
          </thead>
          <tbody>
            {items.map((item) => (
              <tr key={item.run_id}>
                <td>{new Date(item.created_at).toLocaleString()}</td>
                <td>{item.mode}</td>
                <td>{item.idea_title || item.idea_id || "n/a"}</td>
                <td>
                  {item.verdict ? (
                    <span className={`verdict-label small ${verdictClass(item.verdict)}`}>
                      {item.verdict}
                    </span>
                  ) : (
                    <span className="muted">{item.status}</span>
                  )}
                </td>
                <td>{item.score != null ? Number(item.score).toFixed(1) : "n/a"}</td>
                <td>v{item.profile_version}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
