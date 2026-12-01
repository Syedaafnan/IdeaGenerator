"""Draft relevance labels for eval/retrieval_pool.yaml by keyword rules (a starting point only).
A person must spot check eval/retrieval_labels.yaml before it counts as the labelled set.
Run: python draft_labels.py"""

import re
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
RULES = {
    "q01": r"invoic|get paid|late payment|paid faster|chasing clients",
    "q02": r"meal plan|meal-plan|grocery|mealplan|recipes? (with|and) shopping|shopping ?list",
    "q03": r"language.learn|learn.*language|anki|vocab|flashcard|spaced",
    "q04": r"inventory|stock (management|level)|stock management",
    "q05": r"medic|pill|elder|reminder",
    "q06": r"time ?zone|timezone|world clock|distributed team|remote (team|colleagues|workers)",
    "q07": r"habit|streak",
    "q08": r"note.?tak|lecture|study notes|notes app|notes summar",
    "q09": r"job.{0,15}(track|application)|application.{0,10}track|track.{0,30}(job|application)",
    "q10": r"budget|envelope|personal finance|irregular income",
    "q11": r"customer support|support (reply|replies|agent|bot)|helpdesk|auto.?repl",
    "q12": r"accessib|screen.?reader|a11y|alt text|wcag",
    "q13": r"analytics",
    "q14": r"chore|roommate|housemate|household",
    "q15": r"social media.{0,30}(schedul|post)|schedul.{0,30}(social|post|tweet)|buffer",
    "q16": r"onboard|new (developer|engineer|hire)|codebase|code base",
    "q17": r"invoic",
    "q18": r"volunteer",
    "q19": r"online course|sell(ing)? (a )?course|course (platform|creator)|teachable",
    "q20": r"research paper|papers?|arxiv|summariz",
    "q21": r"inbox|email overload|email clutter|unsubscribe|newsletter",
    "q22": r"password",
    "q23": r"indie game|game market|market.{0,20}game|no budget|steam",
    "q24": r"api doc|openapi|swagger|document.{0,20}api|rest api",
}
pool = yaml.safe_load((HERE / "retrieval_pool.yaml").read_text(encoding="utf-8"))[
    "pool"
]
labels = {}
for q in pool:
    rx = re.compile(RULES[q["id"]], re.IGNORECASE)
    ids = [
        c["card_id"]
        for c in q["candidates"]
        if rx.search(c["title"] + " " + c["snippet"][:120])
    ]
    labels[q["id"]] = ids
    print(q["id"], len(ids), "of", len(q["candidates"]))
out = {"note": "DRAFT keyword labels, needs human spot check", "labels": labels}
(HERE / "retrieval_labels.yaml").write_text(
    yaml.safe_dump(out, sort_keys=False, allow_unicode=True), encoding="utf-8"
)
