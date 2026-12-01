import { useEffect, useState } from "react";
import { api } from "./api.js";
import { dimensionLabel } from "./util.js";

const fmt = (cell) => (cell && cell.score != null ? Number(cell.score).toFixed(1) : "n/a");

export default function Compare() {
  const [ideas, setIdeas] = useState(null);
  const [a, setA] = useState("");
  const [b, setB] = useState("");
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let alive = true;
    api
      .listIdeas()
      .then((list) => alive && setIdeas(list))
      .catch((e) => alive && setError(e.message));
    return () => {
      alive = false;
    };
  }, []);

  async function run(event) {
    event.preventDefault();
    setError("");
    setResult(null);
    if (!a || !b || a === b) {
      setError("Pick two different ideas.");
      return;
    }
    try {
      setResult(await api.compare(a, b));
    } catch (e) {
      setError(e.message);
    }
  }

  if (!ideas && !error) return <p>Loading ideas</p>;
  const options = ideas || [];
  return (
    <section className="card" aria-label="Compare ideas">
      <h1>Compare two ideas</h1>
      {options.length < 2 ? (
        <p className="muted">Save at least two ideas to compare them.</p>
      ) : (
        <form onSubmit={run}>
          <div className="row">
            <label>
              First idea
              <select value={a} onChange={(e) => setA(e.target.value)}>
                <option value="">Choose</option>
                {options.map((o) => (
                  <option key={o.idea_id} value={o.idea_id}>
                    {o.idea.title}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Second idea
              <select value={b} onChange={(e) => setB(e.target.value)}>
                <option value="">Choose</option>
                {options.map((o) => (
                  <option key={o.idea_id} value={o.idea_id}>
                    {o.idea.title}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <button type="submit">Compare</button>
        </form>
      )}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {result && (
        <table>
          <thead>
            <tr>
              <th>Dimension</th>
              <th>{result.a.title}</th>
              <th>{result.b.title}</th>
              <th>Difference</th>
            </tr>
          </thead>
          <tbody>
            {result.dimensions.map((row) => (
              <tr key={row.dimension}>
                <th scope="row">{dimensionLabel(row.dimension)}</th>
                <td>{fmt(row.a)}</td>
                <td>{fmt(row.b)}</td>
                <td>
                  {row.delta == null ? "n/a" : `${row.delta > 0 ? "+" : ""}${row.delta.toFixed(1)}`}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
