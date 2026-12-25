#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["imageio-ffmpeg>=0.6,<1"]
# ///
"""Burn zh-TW.srt into the picture: videos/<id>/video.mp4 -> zh-TW.mp4.

Usage: uv run scripts/burn_subtitles.py <id> [--font "Heiti TC"]

Uses the ffmpeg bundled with imageio-ffmpeg because many system builds
(including Homebrew's default) cannot render subtitles.
"""
import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_FONT = "Heiti TC" if sys.platform == "darwin" else "Noto Sans CJK TC"


def command(ffmpeg, font, out):
    # Sizes are relative to libass's 288-line canvas, so they suit any resolution.
    style = f"FontName={font},FontSize=17,Outline=1.5,Shadow=0,MarginV=16"
    # Relative file names (run inside the video folder) avoid filter escaping.
    return [ffmpeg, "-v", "error", "-y", "-i", "video.mp4",
            "-vf", f"subtitles=zh-TW.srt:force_style='{style}'",
            "-c:v", "libx264", "-crf", "20", "-preset", "fast", "-pix_fmt", "yuv420p",
            "-c:a", "copy", "-movflags", "+faststart", out]


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("id")
    p.add_argument("--font", default=DEFAULT_FONT)
    a = p.parse_args()
    if any(c in a.font for c in "',:;\\[]"):
        p.error("font name contains unsupported characters")
    d = ROOT / "videos" / a.id
    for name in ("video.mp4", "zh-TW.srt"):
        if not (d / name).is_file():
            sys.exit(f"missing {d / name}")

    import imageio_ffmpeg

    out = d / "zh-TW.mp4"
    # A unique name, so two runs on the same video cannot corrupt each other.
    with tempfile.NamedTemporaryFile(dir=d, prefix="zh-TW.part.", suffix=".mp4", delete=False) as f:
        tmp = Path(f.name)
    try:
        if subprocess.run(command(imageio_ffmpeg.get_ffmpeg_exe(), a.font, tmp.name), cwd=d).returncode:
            sys.exit("ffmpeg failed")
        tmp.chmod(0o644)
        tmp.replace(out)
    finally:
        tmp.unlink(missing_ok=True)
    print(f"saved {out}")


if __name__ == "__main__":
    main()
