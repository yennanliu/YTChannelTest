"""Progress reports for the UI: a line of the form "@progress 0.42".

Printed only when the UI asks for it, so command-line output stays readable.
"""
import json
import os
import subprocess

ENABLED = os.environ.get("SUBTITLE_PROGRESS") == "1"
_last = None


def progress(fraction):
    global _last
    value = f"{min(max(fraction, 0), 1):.2f}"
    if ENABLED and value != _last:
        _last = value
        print(f"@progress {value}", flush=True)


def duration(video):
    """Length in seconds, or 0 if unknown."""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(video)],
                           capture_output=True, text=True)
        return float(json.loads(r.stdout)["format"]["duration"])
    except (OSError, ValueError, KeyError):  # ffprobe is missing, or this is not a video
        return 0
