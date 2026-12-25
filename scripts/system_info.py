"""What the settings page shows: models, paths, tools and resources. Read-only."""
import os
import platform
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import transcribe
import translate
import upload_youtube


def output(*cmd):
    """First line printed by a command, or None if it is missing or fails."""
    try:
        r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    lines = (r.stdout or r.stderr).strip().splitlines()
    return lines[0] if r.returncode == 0 and lines else None


def version(*cmd):
    line = output(*cmd)
    m = re.search(r"\d+(\.\d+)+", line or "")
    return m[0] if m else line


def folder_size(path):
    """Bytes used by the files in a folder, following links and counting each file once."""
    return sum(f.stat().st_size for f in {f.resolve() for f in path.rglob("*")} if f.is_file())


def whisper_cache():
    if transcribe.APPLE_GPU:
        home = Path(os.environ.get("HF_HOME") or Path.home() / ".cache" / "huggingface")
        return home / "hub" / ("models--" + transcribe.MLX_MODELS[transcribe.DEFAULT_MODEL].replace("/", "--"))
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "whisper"


def places(root):
    """Folders and files the settings page may open, by key."""
    return {"project": root, "videos": root / "videos", "rules": root / "docs" / "translation-rules.md",
            "whisper": whisper_cache(), "google": upload_youtube.CONFIG}


def tools():
    import imageio_ffmpeg
    commands = {
        "uv": ("執行程式、管理套件", ("uv", "--version")),
        "claude": ("翻譯", ("claude", "--version")),
        "ffmpeg": ("讀取和轉換影片", ("ffmpeg", "-version")),
        "ffmpeg（內附）": ("燒字幕", (imageio_ffmpeg.get_ffmpeg_exe(), "-version")),
        "yt-dlp": ("下載 YouTube 影片", (sys.executable, "-m", "yt_dlp", "--version")),
        "node": ("yt-dlp 需要", ("node", "--version")),
    }
    with ThreadPoolExecutor() as pool:
        versions = pool.map(lambda c: version(*c[1]), commands.values())
    return [{"name": n, "use": use, "version": v} for (n, (use, _)), v in zip(commands.items(), versions)]


def collect(root):
    size = lambda p: folder_size(p) if p.is_dir() else None
    here = places(root)
    chip = output("sysctl", "-n", "machdep.cpu.brand_string") if sys.platform == "darwin" else platform.machine()
    return {
        "whisper": {"model": transcribe.DEFAULT_MODEL,
                    "source": transcribe.MLX_MODELS[transcribe.DEFAULT_MODEL] if transcribe.APPLE_GPU else "openai-whisper",
                    "device": "GPU" if transcribe.APPLE_GPU else "CPU", "size": size(here["whisper"])},
        "claude": {"model": translate.DEFAULT_MODEL, "parallel": translate.PARALLEL},
        "google_ready": upload_youtube.TOKEN.is_file(),
        "places": [{"key": k, "path": str(p), "exists": p.exists()} for k, p in here.items()],
        "tools": tools(),
        "computer": {"chip": chip, "cores": os.cpu_count(),
                     "memory": os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE"),
                     "python": platform.python_version()},
        "disk": {"videos": size(here["videos"]) or 0, "free": shutil.disk_usage(root).free},
    }
