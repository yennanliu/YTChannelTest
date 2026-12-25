#!/usr/bin/env bash
# Run all unit tests. No uploads, NASA downloads, or Whisper runs.
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHONDONTWRITEBYTECODE=1 exec uv run --locked python -m unittest discover -s tests "$@"
