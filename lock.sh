#!/usr/bin/env bash
# Rebuild the hash-locked requirement files. Ignores releases newer than seven days, because
# malicious releases are usually found and removed within days. Needs `uv`.
set -euo pipefail
cd "$(dirname "$0")"
cutoff="${1:-$(date -u -d '7 days ago' +%Y-%m-%dT00:00:00Z)}"
common=(--quiet --generate-hashes --python-version 3.12 --python-platform linux
  --exclude-newer "$cutoff" --no-header)
uv pip compile pyproject.toml "${common[@]}" -o requirements.txt
uv pip compile pyproject.toml --group dev "${common[@]}" -o requirements-dev.txt
