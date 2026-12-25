#!/usr/bin/env -S uv run
"""Burn zh-TW.srt into the picture: videos/<id>/video.mp4 -> zh-TW.mp4.

Usage: uv run scripts/burn_subtitles.py <id> [--font "Heiti TC"]

Uses the ffmpeg bundled with imageio-ffmpeg because many system builds
(including Homebrew's default) cannot render subtitles.
"""
import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_srt import parse, width  # noqa: E402
from progress import duration, progress  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_FONT = "Heiti TC" if sys.platform == "darwin" else "Noto Sans CJK TC"


def display_size(video):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height:stream_side_data=rotation", "-of", "json", str(video)],
                       capture_output=True, text=True)
    try:
        s = json.loads(r.stdout)["streams"][0]
        w, h = s["width"], s["height"]
    except (ValueError, KeyError, IndexError):
        sys.exit(f"cannot read the size of {video}: {r.stderr.strip()}")
    turned = any(int(x.get("rotation", 0)) % 180 for x in s.get("side_data_list", []))
    return (h, w) if turned else (w, h)


def font_size(w, h, cues):
    """17 for landscape; smaller if the longest line would not fit, as in Shorts."""
    # Sizes are relative to libass's 288-line canvas, so they suit any resolution.
    # A full-width character is as wide as the font size.
    longest = max((width(line) for _, _, lines in cues for line in lines), default=1)
    return min(17, round(0.92 * 288 * w / h / max(longest, 1), 1))


def command(ffmpeg, font, size, out):
    style = f"FontName={font},FontSize={size},Outline=1.5,Shadow=0,MarginV=16"
    # Relative file names (run inside the video folder) avoid filter escaping.
    return [ffmpeg, "-v", "error", "-y", "-i", "video.mp4",
            "-vf", f"subtitles=zh-TW.srt:force_style='{style}'",
            "-c:v", "libx264", "-crf", "20", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-c:a", "copy", "-movflags", "+faststart", "-progress", "pipe:1", out]


def run_ffmpeg(cmd, folder, total):
    with subprocess.Popen(cmd, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True) as p:
        for line in p.stdout:
            key, _, value = line.strip().partition("=")
            if key == "out_time_us" and value.isdecimal() and total:
                progress(int(value) / 1e6 / total)
    return p.returncode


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

    size = font_size(*display_size(d / "video.mp4"), parse(d / "zh-TW.srt"))

    out = d / "zh-TW.mp4"
    # A unique name, so two runs on the same video cannot corrupt each other.
    with tempfile.NamedTemporaryFile(dir=d, prefix="zh-TW.part.", suffix=".mp4", delete=False) as f:
        tmp = Path(f.name)
    try:
        if run_ffmpeg(command(imageio_ffmpeg.get_ffmpeg_exe(), a.font, size, tmp.name), d, duration(d / "video.mp4")):
            sys.exit("ffmpeg failed")
        tmp.chmod(0o644)
        tmp.replace(out)
    finally:
        tmp.unlink(missing_ok=True)
    print(f"saved {out}")


if __name__ == "__main__":
    main()
