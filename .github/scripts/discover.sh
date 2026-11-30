#!/usr/bin/env bash
# Discover what exists in the repo and write JSON lists to $GITHUB_OUTPUT.
#   py_dirs     folders under libs/, services/, jobs/ that contain Python files
#   test_dirs   the same folders, only those that contain tests
#   docker_dirs folders under services/ that contain a Dockerfile
# Empty lists are written as [] and the jobs that use them are skipped.
set -euo pipefail

to_json() {
  local out="" item
  for item in "$@"; do
    out+="${out:+,}\"${item}\""
  done
  printf '[%s]' "$out"
}

py=()
tests=()
docker=()
for d in libs/* services/* jobs/*; do
  [ -d "$d" ] || continue
  if find "$d" -name '*.py' -not -path '*/node_modules/*' -not -path '*/.venv/*' | grep -q .; then
    py+=("$d")
    if find "$d" \( -name 'test_*.py' -o -name '*_test.py' \) -not -path '*/.venv/*' | grep -q .; then
      tests+=("$d")
    fi
  fi
done
for d in services/*; do
  if [ -f "$d/Dockerfile" ]; then
    docker+=("$d")
  fi
done

out="${GITHUB_OUTPUT:-/dev/stdout}"
{
  echo "py_dirs=$(to_json "${py[@]+"${py[@]}"}")"
  echo "test_dirs=$(to_json "${tests[@]+"${tests[@]}"}")"
  echo "docker_dirs=$(to_json "${docker[@]+"${docker[@]}"}")"
} >> "$out"
