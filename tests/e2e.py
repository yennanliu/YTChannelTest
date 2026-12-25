#!/usr/bin/env -S uv run
"""End-to-end test: real NASA download and real Whisper, in a temporary copy.

Usage: uv run tests/e2e.py     (needs ffmpeg and network access)

Two steps are deliberately not real: translation is done by Claude in a session,
so placeholder Chinese text stands in for it, and the YouTube step is a dry run.
Uses a short clip and Whisper's smallest model to stay fast.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ID = "301_BlackHoles"


def run(*cmd):
    print("+", *cmd, flush=True)
    r = subprocess.run([str(c) for c in cmd], stdout=subprocess.PIPE, text=True)
    print(r.stdout, end="", flush=True)
    if r.returncode:
        sys.exit(f"FAILED (exit {r.returncode}): {cmd[0]}")
    return r.stdout


def expect(condition, message):
    if not condition:
        sys.exit(f"FAILED: {message}")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copytree(ROOT / "scripts", work / "scripts")
        for name in ("pyproject.toml", "uv.lock"):
            shutil.copy(ROOT / name, work)
        # Reuse the project's environment instead of building one in the copy.
        os.environ["UV_PROJECT_ENVIRONMENT"] = str(ROOT / ".venv")
        scripts, d = work / "scripts", work / "videos" / ID

        # 1. Fetch
        run(sys.executable, scripts / "fetch_nasa.py", ID, "--size", "mobile")
        expect(json.loads((d / "source.json").read_text())["credit"] == "NASA", "no NASA credit")
        expect((d / "source.official.srt").stat().st_size > 0, "no official captions")

        # Keep 0:14-0:54, which is all narration.
        run("ffmpeg", "-v", "error", "-ss", "14", "-t", "40", "-i", d / "video.mp4", "-c", "copy", d / "clip.mp4")
        (d / "clip.mp4").replace(d / "video.mp4")

        # 2. Transcribe
        run(sys.executable, scripts / "transcribe.py", ID, "--model", "tiny.en")
        english = (d / "source.srt").read_text(encoding="utf-8")
        for phrase in ("black hole", "gravitational", "telescope"):
            expect(phrase in english.lower(), f"transcript lacks {phrase!r}")

        # 3. Stand-in for the translation: same numbers and times, Chinese text
        cues = [c.split("\n") for c in english.strip().split("\n\n")]
        expect(len(cues) >= 5, f"only {len(cues)} cues")
        (d / "zh-TW.srt").write_text(
            "\n\n".join(f"{c[0]}\n{c[1]}\n測試字幕" for c in cues) + "\n", encoding="utf-8")

        # 4. Check
        expect("OK" in run(sys.executable, scripts / "check_srt.py", ID), "subtitle check did not pass")

        # 5. Burn the subtitles into the picture
        run(sys.executable, scripts / "burn_subtitles.py", ID)
        expect((d / "zh-TW.mp4").stat().st_size > 100_000, "burned video is missing or tiny")

        # 6. Upload, dry run only
        shutil.copy(ROOT / "videos" / ID / "upload.json", d)
        out = run(sys.executable, scripts / "upload_youtube.py", ID, "--dry-run")
        expect('"privacyStatus": "private"' in out and "nothing was sent" in out, "unexpected dry run output")

        # 7. Import a local file (YouTube itself is never contacted here)
        out = run(sys.executable, scripts / "import_video.py", "--file", d / "video.mp4", "--rights", "personal",
                  "--lang", "en")
        imported = work / "videos" / out.split("id: ")[1].split()[0]
        expect((imported / "video.mp4").stat().st_size > 100_000, "imported video is missing or tiny")
        expect((d / "video.mp4").is_file(), "the original file was moved")
    print("E2E OK")


if __name__ == "__main__":
    main()
