#!/usr/bin/env -S uv run --group transcribe
"""Transcribe videos/<id>/video.mp4 to source.srt, locally, with Whisper.

Usage: uv run --group transcribe scripts/transcribe.py <id> [--model turbo]

Runs on the GPU on Apple silicon (mlx-whisper) and on the CPU elsewhere
(openai-whisper). Uses "language" from source.json; if it is "auto", Whisper
detects it and the result is saved there. Keeps Whisper's own phrase breaks:
forcing a line width splits sentences mid-phrase, which are hard to translate.
"""
import argparse
import contextlib
import json
import os
import platform
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from progress import duration, progress  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
APPLE_GPU = sys.platform == "darwin" and platform.machine() == "arm64"
MLX_MODELS = {"turbo": "mlx-community/whisper-large-v3-turbo", "small": "mlx-community/whisper-small-mlx",
              "tiny.en": "mlx-community/whisper-tiny.en-mlx"}
DEFAULT_MODEL = "turbo"
OPTIONS = {
    "verbose": True,
    "word_timestamps": True,  # tighter cue times
    "condition_on_previous_text": False,  # otherwise it repeats itself over music, which is also slow
}


def run_whisper(video, model, language):
    options = {**OPTIONS, "language": language}
    if APPLE_GPU:
        # The models are public. A saved but expired login would make the download fail.
        os.environ["HF_HUB_DISABLE_IMPLICIT_TOKEN"] = "1"
        import mlx_whisper
        return mlx_whisper.transcribe(str(video), path_or_hf_repo=MLX_MODELS[model], **options)
    import whisper
    return whisper.load_model(model).transcribe(str(video), fp16=False, **options)


class Watcher:
    """Passes Whisper's output through and reads the position from it."""

    def __init__(self, out, total):
        self.out, self.total, self.line = out, total, ""

    def write(self, text):
        self.out.write(text)
        *lines, self.line = (self.line + text).split("\n")
        for line in lines:
            m = re.match(r"\[[\d:.]+ --> (?:(\d+):)?(\d+):([\d.]+)\]", line)
            if m and self.total:
                with contextlib.redirect_stdout(self.out):
                    progress((int(m[1] or 0) * 3600 + int(m[2]) * 60 + float(m[3])) / self.total)

    def flush(self):
        self.out.flush()


def stamp(seconds):
    ms = round(seconds * 1000)
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def to_srt(segments):
    cues = [(s["start"], s["end"], " ".join(s["text"].split())) for s in segments if s["text"].strip()]
    return "\n".join(f"{n}\n{stamp(a)} --> {stamp(b)}\n{text}\n" for n, (a, b, text) in enumerate(cues, 1))


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("id")
    p.add_argument("--model", choices=MLX_MODELS, default=DEFAULT_MODEL)
    a = p.parse_args()
    d = ROOT / "videos" / a.id
    video, info = d / "video.mp4", d / "source.json"
    if not video.is_file():
        sys.exit(f"missing {video} - fetch it first")
    source = json.loads(info.read_text(encoding="utf-8")) if info.is_file() else {}
    language = source.get("language", "en")

    print(f"Whisper {a.model} on the {'GPU' if APPLE_GPU else 'CPU'}", flush=True)
    with contextlib.redirect_stdout(Watcher(sys.stdout, duration(video))):
        result = run_whisper(video, a.model, None if language == "auto" else language)
    srt = to_srt(result["segments"])
    if not srt:
        sys.exit("no speech found in this video")
    if language == "auto":
        source["language"] = result["language"]
        info.write_text(json.dumps(source, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("detected language:", result["language"])
    tmp = d / "source.srt.part"
    tmp.write_text(srt, encoding="utf-8")
    tmp.replace(d / "source.srt")
    print(f"saved {d / 'source.srt'}")


if __name__ == "__main__":
    main()
