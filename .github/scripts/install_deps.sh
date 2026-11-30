#!/usr/bin/env bash
# Install the dependencies of one folder into the current Python environment.
# Usage: install_deps.sh <folder> [extra pip packages]
set -euo pipefail

dir="$1"
shift
python -m pip install --upgrade pip
if [ "$#" -gt 0 ]; then
  python -m pip install "$@"
fi
# Shared contracts first, so services can import them.
if [ -f libs/schemas/pyproject.toml ]; then
  python -m pip install -e libs/schemas
elif [ -f libs/schemas/requirements.txt ]; then
  python -m pip install -r libs/schemas/requirements.txt
fi
if [ -f "$dir/requirements.txt" ]; then
  python -m pip install -r "$dir/requirements.txt"
fi
# Test only extras (for example httpx for the FastAPI test client).
if [ -f "$dir/requirements-dev.txt" ]; then
  python -m pip install -r "$dir/requirements-dev.txt"
fi
if [ -f "$dir/pyproject.toml" ] && [ "$dir" != "libs/schemas" ]; then
  python -m pip install -e "$dir"
fi
