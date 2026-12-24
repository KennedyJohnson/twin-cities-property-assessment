#!/usr/bin/env bash
# Checks; CI runs this on every PR. Uses .venv when present.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"
py="$(command -v python3)"
if [ -x "$root/.venv/bin/python" ]; then py="$root/.venv/bin/python"; fi
"$py" -m py_compile pipeline/*.py scripts/*.py
(cd "$root/pipeline" && "$py" -m unittest test_validate test_live_coverage -v)
"$py" pipeline/validate.py site/data
for f in site/*.js; do node --check "$f"; done
"$py" scripts/check_docs.py
