#!/usr/bin/env bash
# Transcribe videos/<id>/video.mp4 to source.srt, locally, with Whisper.
# Keeps Whisper's own phrase breaks: forcing a line width splits sentences
# mid-phrase, which makes them hard to translate.
# Uses "language" from source.json. If it is "auto" or missing in an import,
# Whisper detects it, and the result is saved there.
# Usage: scripts/transcribe.sh <id> [model]     (needs uv and ffmpeg)
set -euo pipefail
id="${1:?usage: scripts/transcribe.sh <id> [model]}"
model="${2:-turbo}"
root="$(cd "$(dirname "$0")/.." && pwd)"
dir="$root/videos/$id"
[[ -f "$dir/video.mp4" ]] || { echo "missing $dir/video.mp4 - fetch it first" >&2; exit 1; }

language="$(uv run --project "$root" --locked python -c '
import json, sys
try: print(json.load(open(sys.argv[1], encoding="utf-8")).get("language", "en"))
except FileNotFoundError: print("en")' "$dir/source.json")"
detect=(--language "$language")
[[ "$language" == auto ]] && detect=()

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
uv run --project "$root" --locked --group transcribe whisper "$dir/video.mp4" \
  --model "$model" ${detect[@]+"${detect[@]}"} --task transcribe --fp16 False \
  --word_timestamps True \
  --output_format all --output_dir "$tmp"
if [[ "$language" == auto ]]; then
  uv run --project "$root" --locked python -c '
import json, sys
found = json.load(open(sys.argv[1], encoding="utf-8"))["language"]
source = json.load(open(sys.argv[2], encoding="utf-8"))
source["language"] = found
open(sys.argv[2], "w", encoding="utf-8").write(json.dumps(source, ensure_ascii=False, indent=2) + "\n")
print("detected language:", found)' "$tmp/video.json" "$dir/source.json"
fi
mv "$tmp/video.srt" "$dir/source.srt"
echo "saved $dir/source.srt"
