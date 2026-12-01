"""CI gate for retrieval quality (M6), run by .github/workflows/pr-checks.yml from the repo root:

    python -m pip install -r eval/requirements.txt
    python eval/retrieval_gate.py

It runs the OFFLINE retriever (hashing embedder, word overlap reranker, the card snapshot in memory),
so it needs no database and downloads no model. That makes it a guard for the retrieval CODE (fusion,
filters, floor, ranking): a change that breaks hybrid search drops the numbers and fails the check.
It does not measure the real models. The real model numbers come from `retrieval_eval.py eval` against
the loaded knowledge base (see services/kb/README.md).

The labels in eval/retrieval_labels.yaml are keyword rule drafts until a person has checked them.

Floors are set below the measured offline values (see MEASURED) so noise does not fail a pull request
but a real regression does.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for path in (ROOT / "libs" / "schemas" / "src", ROOT / "services" / "kb", HERE):
    sys.path.insert(0, str(path))
os.environ.pop("DATABASE_URL", None)  # the gate never uses a database

import retrieval_eval  # noqa: E402  (needs the sys.path setup above)

# Offline numbers measured on 2026-11-29, 24 queries, hybrid+rerank: recall at 5 0.174, precision at 5
# 0.533 (text only 0.210 and 0.633, vector only 0.094 and 0.317, because the hashing embedder is a
# bag of words). The floors keep about 25 percent of margin.
MIN_PRECISION_AT_5 = 0.40
MIN_RECALL_AT_5 = 0.13


def main() -> int:
    sys.argv = [
        "retrieval_eval.py",
        "eval",
        "--fast",
        "--min-recall",
        str(MIN_RECALL_AT_5),
        "--min-precision",
        str(MIN_PRECISION_AT_5),
        *sys.argv[1:],
    ]
    return retrieval_eval.main()


if __name__ == "__main__":
    sys.exit(main())
