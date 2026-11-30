"""Constants shared by every service, so one value is never repeated in three files."""

from __future__ import annotations

import os

# Version of the rubrics in rubrics/. Bump it (or set RUBRIC_VERSION in the environment)
# whenever a rubric changes, so cached verdicts and scores stop matching.
RUBRIC_VERSION: str = os.environ.get("RUBRIC_VERSION", "v1")
