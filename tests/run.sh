#!/usr/bin/env bash
# Run all unit tests. No uploads, NASA downloads, or Whisper runs.
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHONDONTWRITEBYTECODE=1 exec uv run --no-project \
  --with 'google-api-python-client>=2,<3' --with 'google-auth-oauthlib>=1,<2' \
  python -m unittest discover -s tests "$@"
