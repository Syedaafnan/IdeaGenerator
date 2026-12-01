export const DIMENSIONS = [
  ["demand", "Demand and pain"],
  ["competition", "Competition"],
  ["differentiation", "Differentiation"],
  ["feasibility", "Feasibility for this student"],
  ["risk", "Risk"],
  ["learning", "Learning and portfolio value"],
];

export const dimensionLabel = (key) => (DIMENSIONS.find(([k]) => k === key) || [key, key])[1];

export const GOALS = [
  ["startup", "Startup"],
  ["portfolio", "Portfolio"],
  ["course", "Course project"],
];

export const verdictClass = (verdict) =>
  ({
    GO: "go",
    PIVOT: "pivot",
    "NO-GO": "nogo",
    "INSUFFICIENT EVIDENCE": "insufficient",
  })[verdict] || "unknown";

/** "a, b ,, c" gives ["a", "b", "c"] */
export const splitList = (text) =>
  text
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);

export const splitLines = (text) =>
  text
    .split("\n")
    .map((s) => s.trim())
    .filter(Boolean);

export const percent = (value) => (value == null ? "n/a" : `${Math.round(value * 100)}%`);

/** Evidence ids look like "ev:<card_id>". Find the matching evidence item if there is one. */
export const findEvidence = (evidence, id) => (evidence || []).find((e) => e.evidence_id === id);
