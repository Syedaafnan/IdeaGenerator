"""Replay command: print one run step by step from the trace store.

Example: AGENTOPS_DB=/data/agentops.db python -m agentops_service.replay RUN_ID
"""

from __future__ import annotations

import os
import sys

from agentops_service.db import Db
from agentops_service.tracing import get_trace, replay_lines


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if len(args) != 1:
        print("usage: python -m agentops_service.replay RUN_ID")
        return 2
    trace = get_trace(Db(os.environ.get("AGENTOPS_DB", "/data/agentops.db")), args[0])
    if not trace.steps:
        print(f"no run named {args[0]}")
        return 1
    print("\n".join(replay_lines(trace)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
