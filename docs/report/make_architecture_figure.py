"""Generate docs/report/architecture.svg (kept as a script so it can be regenerated)."""
boxes = {
    "browser": (20, 40, 110, 40, "Browser"),
    "ui": (160, 40, 110, 40, "UI (M1)"),
    "gw": (300, 40, 130, 40, "Gateway (M1)"),
    "prof": (300, 130, 130, 40, "Profile (M2)"),
    "orch": (470, 40, 150, 40, "Orchestrator (M3)"),
    "ide": (470, 130, 150, 40, "Ideation (M8)"),
    "val": (660, 40, 150, 40, "Validators (M9)"),
    "ana": (660, 130, 150, 40, "Analyst (M7)"),
    "scor": (850, 40, 150, 40, "Scorer (M10)"),
    "model": (850, 130, 150, 40, "Fine-tuned model"),
    "ver": (470, 230, 150, 40, "Verdict (M11)"),
    "crit": (300, 230, 130, 40, "Critic (M12)"),
    "ops": (660, 230, 150, 40, "AgentOps (M13)"),
    "kb": (660, 330, 150, 40, "Knowledge base (M6)"),
    "scouts": (300, 330, 130, 40, "Scouts (M4)"),
    "tools": (470, 330, 150, 40, "Tool layer (M5)"),
    "net": (470, 430, 150, 40, "Internet"),
    "db": (850, 330, 150, 40, "Postgres + pgvector"),
    "redis": (850, 230, 150, 40, "Redis"),
}
edges = [
    ("browser", "ui"), ("ui", "gw"), ("gw", "orch"), ("gw", "prof"), ("orch", "val"),
    ("orch", "ide"), ("orch", "ver"), ("orch", "crit"), ("orch", "ops"), ("val", "scor"),
    ("scor", "model"), ("val", "kb"), ("ide", "ana"), ("ana", "kb"), ("scouts", "tools"),
    ("tools", "net"), ("scouts", "kb"), ("kb", "db"), ("prof", "db"), ("prof", "redis"),
    ("scor", "tools"),
]
out = [
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1030 500" font-family="Arial, sans-serif" font-size="13">',
    '<rect width="1030" height="500" fill="white"/>',
    '<defs><marker id="a" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="#555"/></marker></defs>',
]


def centre(k):
    x, y, w, h, _ = boxes[k]
    return x + w / 2, y + h / 2


for a, b in edges:
    (x1, y1), (x2, y2) = centre(a), centre(b)
    dash = ' stroke-dasharray="5,4"' if (a, b) == ("scor", "tools") else ""
    out.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="#555" stroke-width="1.5"{dash} marker-end="url(#a)"/>')
for k, (x, y, w, h, label) in boxes.items():
    fill = "#fde8c8" if k in ("tools", "net") else "#dbe9f6" if k in ("model", "scor") else "#e6f2e0"
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="{fill}" stroke="#333"/>')
    out.append(f'<text x="{x + w / 2}" y="{y + h / 2 + 5}" text-anchor="middle">{label}</text>')
out.append('<text x="20" y="490" fill="#555">Only the tool layer (M5) reaches the internet. The scorer hosted fallback goes through M5 (dashed). Verdict (M11) is plain code.</text>')
out.append("</svg>")
open("d:/Nigu SCD/IdeaGenerator/docs/report/architecture.svg", "w", encoding="utf-8").write("\n".join(out))
print("written")
