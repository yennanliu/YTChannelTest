#!/usr/bin/env -S uv run
"""Import a YouTube video, or a video file you already have.

Usage:
  uv run scripts/import_video.py --url URL --rights personal [--lang ja]
  uv run scripts/import_video.py --file talk.mp4 --rights own [--url URL]
  uv run scripts/import_video.py --fetch <id>     (get video.mp4 again)

With --file nothing is downloaded and --url only supplies the title, channel and
link. Without it the video is downloaded with yt-dlp. YouTube's terms do not
allow downloading without permission from YouTube and the rights holder.

--rights: own, permission, cc-by, public-domain, or personal (own viewing only,
which blocks uploading). Imported videos are ignored by git.
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RIGHTS = ("own", "permission", "cc-by", "public-domain", "personal")
LANGUAGES = ("auto", "en", "ja", "ko", "es", "fr", "de")
VIDEO_TYPES = (".mp4", ".mov", ".m4v", ".mkv", ".webm")
HOSTS = ("youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com")
FORMAT = "bv*[height<=1080][vcodec^=avc1]+ba[ext=m4a]/b[height<=1080][ext=mp4]/bv*[height<=1080]+ba/b"


def youtube_id(url):
    """The video ID in a YouTube link, or None."""
    try:
        u = urllib.parse.urlsplit(url.strip())
        host = u.hostname
    except ValueError:
        return None
    parts = u.path.strip("/").split("/")
    if u.scheme not in ("http", "https"):
        return None
    if host == "youtu.be":
        found = parts[0]
    elif host in HOSTS and parts[0] == "watch":
        found = urllib.parse.parse_qs(u.query).get("v", [""])[0]
    elif host in HOSTS and parts[0] in ("shorts", "live", "embed") and len(parts) > 1:
        found = parts[1]
    else:
        return None
    return found if re.fullmatch(r"[\w-]{11}", found, re.ASCII) else None


def watch_url(video_id):
    return f"https://www.youtube.com/watch?v={video_id}"


def lookup(video_id):
    """Title and channel from YouTube's public oEmbed endpoint. No API key."""
    url = "https://www.youtube.com/oembed?" + urllib.parse.urlencode(
        {"format": "json", "url": watch_url(video_id)})
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            d = json.load(r)
        return {"title": d["title"], "channel": d["author_name"]}
    except (OSError, ValueError, KeyError):
        return {}  # e.g. embedding is disabled; the ID still works as a title


def register(url, rights, language, file=None, name=None):
    """Create videos/<id>/source.json and return the ID. Moves `file` in if given."""
    if rights not in RIGHTS:
        raise ValueError("請選擇授權依據")
    if language not in LANGUAGES:
        raise ValueError("不支援這個語言")
    video_id = youtube_id(url) if url else None
    if url and not video_id:
        raise ValueError("這不是 YouTube 影片網址")
    if not video_id and not file:
        raise ValueError("請貼上 YouTube 網址或選擇影片檔")
    name = Path(name or file or "")
    if file and name.suffix.lower() not in VIDEO_TYPES:
        raise ValueError("只支援這些影片格式：" + "、".join(VIDEO_TYPES))
    new_id = f"yt-{video_id}" if video_id else f"file-{uuid.uuid4().hex[:8]}"
    d = ROOT / "videos" / new_id
    if d.exists():
        raise FileExistsError("這支影片已經匯入過了")
    source = {"title": name.stem or new_id, "origin": "youtube" if video_id else "file",
              "rights": rights, "language": language}
    if video_id:
        source.update(title=new_id, page=watch_url(video_id))
        source.update(lookup(video_id))
    d.mkdir(parents=True)
    if file:
        shutil.move(file, d / f"original{name.suffix.lower()}")
    (d / "source.json").write_text(json.dumps(source, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return new_id


def download(video_id, out):
    cmd = [sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-playlist", "--newline", "--progress-delta", "2",
           "--match-filters", "!is_live", "-f", FORMAT, "--merge-output-format", "mp4",
           "--remux-video", "mp4", "--force-overwrites", "-o", str(out)]
    if shutil.which("node"):  # YouTube needs a JavaScript runtime; deno is used if installed
        cmd += ["--js-runtimes", "node"]
    return cmd + ["--", watch_url(video_id)]


def convert(original, out):
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name", "-of", "json", str(original)],
        capture_output=True, text=True)
    streams = {s["codec_type"]: s["codec_name"] for s in json.loads(probe.stdout or "{}").get("streams", [])
               if "codec_name" in s}
    if "video" not in streams or "audio" not in streams:
        sys.exit("這個檔案沒有畫面或聲音，無法處理")
    copy = streams["video"] == "h264" and streams["audio"] == "aac"
    codecs = ["-c", "copy"] if copy else ["-c:v", "libx264", "-preset", "fast", "-crf", "20",
                                          "-pix_fmt", "yuv420p", "-c:a", "aac"]
    return ["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(original), "-map", "0:v:0", "-map", "0:a:0",
            *codecs, "-movflags", "+faststart", str(out)]


def fetch(new_id):
    """Produce video.mp4 from the original file, or by downloading."""
    d = ROOT / "videos" / new_id
    if not (d / "source.json").is_file():
        sys.exit(f"missing {d / 'source.json'}")
    original = next(iter(sorted(d.glob("original.*"))), None)
    tmp = d / "video.part.mp4"
    try:
        if original:
            cmd = convert(original, tmp)
        elif new_id.startswith("yt-"):
            cmd = download(new_id[3:], tmp)
        else:
            sys.exit("找不到原始影片檔")
        if subprocess.run(cmd).returncode or not tmp.is_file():
            sys.exit("無法取得影片，請看上面的訊息。若是下載失敗，可先更新："
                     "uv lock --upgrade-package yt-dlp" if not original else "無法轉換影片")
        tmp.replace(d / "video.mp4")
    finally:
        for leftover in d.glob("video.part*"):
            leftover.unlink()
    print(f"saved {d / 'video.mp4'} ({(d / 'video.mp4').stat().st_size / 1e6:.1f} MB)")


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--fetch", metavar="ID")
    p.add_argument("--url", default="")
    p.add_argument("--file")
    p.add_argument("--rights", choices=RIGHTS)
    p.add_argument("--lang", choices=LANGUAGES, default="auto")
    a = p.parse_args()
    new_id = a.fetch
    if not new_id:
        copy = None
        try:
            if a.file:  # keep the user's own file where it is
                if not Path(a.file).is_file():
                    p.error(f"no such file: {a.file}")
                copy = ROOT / "videos" / f".incoming-{uuid.uuid4().hex}"
                copy.parent.mkdir(exist_ok=True)
                shutil.copyfile(a.file, copy)
            new_id = register(a.url, a.rights, a.lang, copy, a.file)
        except (ValueError, FileExistsError) as e:
            sys.exit(str(e))
        finally:
            if copy:
                copy.unlink(missing_ok=True)
        print(f"id: {new_id}", flush=True)
    fetch(new_id)


if __name__ == "__main__":
    main()
