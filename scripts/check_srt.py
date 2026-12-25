#!/usr/bin/env -S uv run
"""Check that a translated SRT still lines up with its source SRT.

Usage: uv run scripts/check_srt.py <id>
Fails on changed numbering/timestamps, empty or implausibly
short cues, or lines that are too long.
Warns on fast cues. It cannot judge whether the translation is correct.
"""
import re
import sys
from pathlib import Path

MAX_LINE = 18   # full-width characters per line
MAX_LINES = 2
MAX_CPS = 9     # characters per second, warning only
MIN_SECONDS = 0.3  # Whisper invents tiny cues over music or silence
TIME = re.compile(r"(\d+):(\d\d):(\d\d),(\d{3}) --> (\d+):(\d\d):(\d\d),(\d{3})")


def parse(path):
    text = path.read_text(encoding="utf-8-sig").replace("\r\n", "\n").strip()
    cues = []
    for block in re.split(r"\n\s*\n", text):
        lines = block.split("\n")
        if len(lines) < 2 or not TIME.fullmatch(lines[1].strip()):
            sys.exit(f"{path}: malformed cue:\n{block}")
        cues.append((lines[0].strip(), lines[1].strip(), lines[2:]))
    return cues


def width(s):
    """ASCII counts as half a full-width character."""
    return sum(0.5 if ord(c) < 128 else 1 for c in s)


def seconds(stamp):
    n = [int(x) for x in TIME.fullmatch(stamp).groups()]
    start, end = (h * 3600 + m * 60 + s + ms / 1000 for h, m, s, ms in (n[:4], n[4:]))
    return end - start


def check(src, dst):
    errors, warnings = [], []
    if len(src) != len(dst):
        errors.append(f"cue count differs: {len(src)} vs {len(dst)}")
    for (n1, t1, _), (n2, t2, lines) in zip(src, dst):
        if (n1, t1) != (n2, t2):
            errors.append(f"cue {n1}: number or timestamp changed")
        if not "".join(lines).strip():
            errors.append(f"cue {n2}: empty")
        if len(lines) > MAX_LINES or any(width(l) > MAX_LINE for l in lines):
            errors.append(f"cue {n2}: over {MAX_LINES} lines x {MAX_LINE} chars")
        duration = seconds(t2)
        if duration <= 0:
            errors.append(f"cue {n2}: non-positive duration")
        elif duration < MIN_SECONDS:
            errors.append(f"cue {n2}: only {duration:.2f}s, probably invented by Whisper; "
                          "compare with the audio and remove it from source.srt")
        elif width("".join(lines)) / duration > MAX_CPS:
            warnings.append(f"cue {n2}: {width(''.join(lines)) / duration:.1f} chars/s")
    return errors, warnings


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    d = Path(__file__).resolve().parent.parent / "videos" / sys.argv[1]
    src, dst = parse(d / "source.srt"), parse(d / "zh-TW.srt")
    errors, warnings = check(src, dst)
    for w in warnings:
        print("warning:", w)
    for e in errors:
        print("ERROR:", e)
    if errors:
        sys.exit(1)
    print(f"OK: {len(dst)} cues match")


if __name__ == "__main__":
    main()
