#!/usr/bin/env bash
# Transcribe videos/<id>/video.mp4 to en.srt, locally, with Whisper.
# Keeps Whisper's own phrase breaks: forcing a line width splits sentences
# mid-phrase, which makes them hard to translate.
# Usage: scripts/transcribe.sh <id> [model]     (needs uv and ffmpeg)
set -euo pipefail
id="${1:?usage: scripts/transcribe.sh <id> [model]}"
model="${2:-turbo}"
root="$(cd "$(dirname "$0")/.." && pwd)"
dir="$root/videos/$id"
[[ -f "$dir/video.mp4" ]] || { echo "missing $dir/video.mp4 - fetch it first" >&2; exit 1; }

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
uv run --project "$root" --locked --group transcribe whisper "$dir/video.mp4" \
  --model "$model" --language en --task transcribe --fp16 False \
  --word_timestamps True \
  --output_format srt --output_dir "$tmp"
mv "$tmp/video.srt" "$dir/en.srt"
echo "saved $dir/en.srt"
