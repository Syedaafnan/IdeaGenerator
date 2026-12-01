import { useEffect, useState } from "react";
import { api } from "./api.js";
import { GOALS, splitList } from "./util.js";

const EMPTY = {
  goal: "portfolio",
  weekly_hours: 10,
  weeks_available: 12,
  skills: "",
  interests: "",
  compute: "laptop",
};

export default function ProfileForm({ onSaved }) {
  const [form, setForm] = useState(EMPTY);
  const [version, setVersion] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  useEffect(() => {
    let alive = true;
    api
      .getProfile()
      .then((p) => {
        if (!alive) return;
        setVersion(p.version);
        setForm({
          goal: p.goal,
          weekly_hours: p.weekly_hours,
          weeks_available: p.weeks_available,
          skills: (p.skills || []).join(", "),
          interests: (p.interests || []).join(", "),
          compute: p.compute || "laptop",
        });
      })
      .catch((e) => alive && e.status !== 404 && setError(e.message))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, []);

  const set = (key) => (event) => setForm({ ...form, [key]: event.target.value });
  const hours = Number(form.weekly_hours) * Number(form.weeks_available);

  async function save(event) {
    event.preventDefault();
    setError("");
    setMessage("");
    const weekly = Number(form.weekly_hours);
    const weeks = Number(form.weeks_available);
    if (!(weekly > 0 && weekly <= 168) || !(weeks > 0 && weeks <= 104)) {
      setError("Hours per week must be between 1 and 168, and weeks between 1 and 104.");
      return;
    }
    try {
      const saved = await api.putProfile({
        goal: form.goal,
        weekly_hours: weekly,
        weeks_available: weeks,
        skills: splitList(form.skills),
        interests: splitList(form.interests),
        compute: form.compute,
      });
      setVersion(saved.version);
      setMessage(`Saved as version ${saved.version}. Later recommendations use it.`);
      onSaved?.(saved);
    } catch (e) {
      setError(e.message);
    }
  }

  if (loading) return <p>Loading your profile</p>;
  return (
    <form className="card" onSubmit={save} aria-label="Profile" noValidate>
      <h1>Your profile</h1>
      {version && <p className="muted">Current version {version}</p>}
      <label>
        Goal
        <select value={form.goal} onChange={set("goal")}>
          {GOALS.map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </label>
      <div className="row">
        <label>
          Hours per week
          <input
            type="number"
            min="1"
            max="168"
            value={form.weekly_hours}
            onChange={set("weekly_hours")}
          />
        </label>
        <label>
          Weeks available
          <input
            type="number"
            min="1"
            max="104"
            value={form.weeks_available}
            onChange={set("weeks_available")}
          />
        </label>
      </div>
      <p className="muted">That is about {Math.round(hours) || 0} hours in total.</p>
      <label>
        Skills (comma separated)
        <input value={form.skills} onChange={set("skills")} placeholder="python, react" />
      </label>
      <label>
        Interests (comma separated)
        <input
          value={form.interests}
          onChange={set("interests")}
          placeholder="invoice, education"
        />
      </label>
      <label>
        Compute
        <select value={form.compute} onChange={set("compute")}>
          <option value="laptop">Laptop</option>
          <option value="free_gpu">Free GPU</option>
          <option value="paid">Paid</option>
        </select>
      </label>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {message && <p role="status">{message}</p>}
      <button type="submit">Save profile</button>
    </form>
  );
}
