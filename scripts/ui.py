#!/usr/bin/env -S uv run
"""Local web UI for the subtitle workflow.

Usage: uv run scripts/ui.py [--port 8765] [--no-open]

Listens on 127.0.0.1 only. Jobs run one at a time: Whisper and ffmpeg each use
most of the machine. The job list lives in memory and is lost on exit.
"""
import argparse
import functools
import json
import mimetypes
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
import import_video  # noqa: E402
import system_info  # noqa: E402
from check_srt import check, parse  # noqa: E402
from progress import duration  # noqa: E402
from upload_youtube import may_upload  # noqa: E402

ROOT = SCRIPTS.parent
UV = ["uv", "run", "--locked"]
STEPS = {
    "fetch": lambda v, r: [*UV, "scripts/import_video.py", "--fetch", v] if imported(v)
    else [*UV, "scripts/fetch_nasa.py", v],
    "transcribe": lambda v, r: [*UV, "--group", "transcribe", "scripts/transcribe.py", v],
    "translate": lambda v, r: [*UV, "scripts/translate.py", v] + (["--force"] if r else []),
    "check": lambda v, r: [*UV, "scripts/check_srt.py", v],
    "burn": lambda v, r: [*UV, "scripts/burn_subtitles.py", v],
    "upload": lambda v, r: [*UV, "scripts/upload_youtube.py", v, "--yes"],
}


def code_version():
    return {p.name: p.stat().st_mtime_ns for p in SCRIPTS.glob("*") if p.suffix in (".py", ".html")}


# The page and the running server must match, so both are fixed at startup.
PAGE = (SCRIPTS / "ui.html").read_bytes()
STARTED_WITH = code_version()
MAX_LOG = 200_000
MAX_FILE = 8 * 1024 ** 3
ACTIVE = ("queued", "running")
FILES = ("original.*", "video.mp4", "source.srt", "zh-TW.srt", "zh-TW.mp4")  # shown, and allowed to be opened


class Refused(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def imported(v):
    return v.startswith(("yt-", "file-"))


def valid_id(v):
    # No path parts, hidden names, or anything a script could read as an option.
    return isinstance(v, str) and len(v) <= 200 and re.fullmatch(r"[^/\\.\-\s\x00-\x1f][^/\\\x00-\x1f]*", v)


def folder(v):
    if not valid_id(v) or not (ROOT / "videos" / v).is_dir():
        raise Refused(404, "找不到這支影片")
    return ROOT / "videos" / v


class Jobs:
    """A queue with a single worker thread."""

    def __init__(self):
        self.items, self.changed, self.proc = [], threading.Condition(), None
        threading.Thread(target=self.work, daemon=True).start()

    def add(self, video, steps, replace=False):
        if not valid_id(video):
            raise Refused(400, "影片 ID 格式不正確")
        if not isinstance(steps, list) or not steps or any(s not in STEPS for s in steps):
            raise Refused(400, "未知的步驟")
        if "upload" in steps and steps != ["upload"]:
            raise Refused(400, "上傳必須單獨執行")
        if steps[0] != "fetch":
            folder(video)
        with self.changed:
            if self.busy(video):
                raise Refused(409, "這支影片已經有工作在進行")
            job = {"n": len(self.items) + 1, "video": video, "steps": steps, "replace": bool(replace),
                   "status": "queued", "step": None, "log": "", "progress": None, "step_started": None, "started": None, "ended": None}
            self.items.append(job)
            self.changed.notify()
            return job["n"]

    def busy(self, video):
        return any(j["video"] == video and j["status"] in ACTIVE for j in self.items)

    def cancel(self, n):
        with self.changed:
            job = next((j for j in self.items if j["n"] == n and j["status"] in ACTIVE), None)
            if not job:
                raise Refused(409, "這個工作已經結束")
            was_running, job["status"] = job["status"] == "running", "cancelled"
            job["ended"] = time.time()
            if was_running:
                self.kill()

    def kill(self):
        # The whole process group: uv and the shell script start children.
        if self.proc and self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass

    def work(self):
        while True:
            with self.changed:
                while not (job := next((j for j in self.items if j["status"] == "queued"), None)):
                    self.changed.wait()
                job.update(status="running", started=time.time())
            ok = all(self.run_step(job, s) for s in job["steps"])
            with self.changed:
                if job["status"] == "running":
                    job.update(status="done" if ok else "failed", ended=time.time())

    def run_step(self, job, step):
        def log(text):
            job["log"] = (job["log"] + text)[-MAX_LOG:]

        try:
            with self.changed:
                if job["status"] != "running":
                    return False
                job.update(step=step, progress=None, step_started=time.time())
                log(f"── {step}\n")
                self.proc = subprocess.Popen(
                    STEPS[step](job["video"], job["replace"]), cwd=ROOT, stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True,
                    env={**os.environ, "PYTHONUNBUFFERED": "1", "SUBTITLE_PROGRESS": "1"}, text=True, encoding="utf-8", errors="replace")
            with self.proc.stdout as out:
                for line in out:
                    if m := re.match(r"@progress ([\d.]+)$|\[download\] +([\d.]+)%", line):
                        job["progress"] = float(m[1]) if m[1] else float(m[2]) / 100
                    if not line.startswith("@progress "):
                        log(line)
            return self.proc.wait() == 0
        except OSError as e:
            log(f"{e}\n")
            return False

    def summary(self):
        with self.changed:
            return [{k: v for k, v in j.items() if k != "log"} for j in reversed(self.items)]


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def translated(d):
    """False if there is no translation, or source.srt was redone since."""
    try:
        en, zh = parse(d / "source.srt"), parse(d / "zh-TW.srt")
    except (OSError, SystemExit):
        return False
    return [c[:2] for c in en] == [c[:2] for c in zh]


def list_files(d):
    return [{"name": f.name, "size": f.stat().st_size} for pattern in FILES for f in sorted(d.glob(pattern)) if f.is_file()]


def open_path(path, reveal=False):
    """Open a file or folder in its usual app, or show it in the file manager."""
    if not path.exists():
        raise Refused(404, "檔案不存在")
    if sys.platform == "darwin":
        commands = [["open", "-R", path]] if reveal else [["open", path]]
        if path.suffix in (".srt", ".json", ".md"):
            commands.append(["open", "-t", path])  # no app is set for this type: use the text editor
    else:
        commands = [["xdg-open", path.parent if reveal else path]]
    for cmd in commands:
        try:
            if subprocess.run([str(c) for c in cmd], capture_output=True, timeout=20).returncode == 0:
                return
        except (OSError, subprocess.TimeoutExpired):
            pass
    raise Refused(500, "無法開啟，請複製路徑自行開啟")


def move_to_trash(path):
    """Deleted videos stay recoverable. Nothing is ever erased permanently."""
    if sys.platform == "darwin":
        script = 'on run argv\ntell application "Finder" to delete (POSIX file (item 1 of argv) as alias)\nend run'
        commands = [["/usr/bin/trash", path], ["osascript", "-e", script, path]]  # macOS before 15 has no trash command
    else:
        commands = [["gio", "trash", path]]
    for cmd in commands:
        try:
            subprocess.run([str(c) for c in cmd], capture_output=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            pass
        if not path.exists():
            return
    raise OSError("無法移到垃圾桶")


def delete_videos(jobs, ids):
    """Move whole video folders to the trash. Refuses before touching anything if one is unknown or in use."""
    if not isinstance(ids, list) or not ids:
        raise Refused(400, "沒有選取影片")
    folders = {v: folder(v) for v in ids}
    failed = []
    with jobs.changed:  # no job can start meanwhile
        if any(jobs.busy(v) for v in folders):
            raise Refused(409, "影片還在處理中，請先取消工作或等它完成")
        for v, d in folders.items():
            try:
                move_to_trash(d)
            except OSError:
                failed.append(v)
    return {"deleted": [v for v in folders if v not in failed], "failed": failed}


def open_request(body):
    """Only known files of known videos, and the places on the settings page, can be opened."""
    if "place" in body:
        path = system_info.places(ROOT).get(body["place"]) if isinstance(body["place"], str) else None
    else:
        d, name = folder(body.get("video")), body.get("name")
        path = d if name is None else next((d / f["name"] for f in list_files(d) if f["name"] == name), None)
    if path is None:
        raise Refused(404, "檔案不存在")
    open_path(path, reveal=bool(body.get("reveal")))


@functools.lru_cache(maxsize=None)
def video_seconds(path, changed):
    """The page asks for the state every 1.5 s, so each version of a file is measured once."""
    return duration(path)


THUMBNAIL_LOCK = threading.Lock()


def thumbnail(d):
    """A frame of the video as JPEG, made on first use and kept next to the video."""
    source, thumb = d / "video.mp4", d / "thumb.jpg"
    if not source.is_file():
        raise Refused(404, "影片還沒下載")
    with THUMBNAIL_LOCK:
        if not thumb.is_file() or thumb.stat().st_mtime < source.stat().st_mtime:
            tmp = d / "thumb.part.jpg"
            # Skip the opening titles, then let ffmpeg pick a typical frame.
            start = video_seconds(source, source.stat().st_mtime_ns) * 0.2
            try:
                ok = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-ss", f"{start:.2f}", "-i", str(source),
                                     "-vf", "thumbnail=50,scale=960:960:force_original_aspect_ratio=decrease",
                                     "-frames:v", "1", str(tmp)], capture_output=True, timeout=60).returncode == 0
                if not ok or not tmp.is_file():
                    raise Refused(404, "無法產生縮圖")
                tmp.replace(thumb)
            except (OSError, subprocess.TimeoutExpired):
                raise Refused(500, "無法產生縮圖")
            finally:
                tmp.unlink(missing_ok=True)
        return thumb.read_bytes()


def list_videos():
    videos = []
    for d in sorted((ROOT / "videos").glob("*/")):
        if not valid_id(d.name):
            continue
        has = lambda name: (d / name).is_file()
        zh, burned, original, info = d / "zh-TW.srt", d / "zh-TW.mp4", d / "video.mp4", d / "source.json"
        source = read_json(info)
        changed = original.stat().st_mtime_ns if has("video.mp4") else None
        videos.append({
            "id": d.name, "folder": str(d), "files": list_files(d),
            "title": source.get("title") or d.name, "page": source.get("page"),
            "channel": source.get("channel") or source.get("credit"),
            "language": source.get("language", "en"), "rights": source.get("rights"),
            "added": info.stat().st_mtime if has("source.json") else 0,
            "seconds": video_seconds(original, changed) if changed else None,
            "thumb": str(changed) if changed else None,  # a new version means a new picture
            "may_upload": may_upload(source),
            "upload_title": read_json(d / "upload.json").get("title"),
            "youtube": read_json(d / "youtube.json").get("video_id"),
            "fetch": has("video.mp4"), "transcribe": has("source.srt"), "translate": translated(d),
            "burn": has("zh-TW.mp4"),
            "stale": has("zh-TW.srt") and has("zh-TW.mp4") and zh.stat().st_mtime > burned.stat().st_mtime,
        })
    return videos


def load_cues(d):
    if not (d / "source.srt").is_file():
        return {"cues": [], "errors": [], "warnings": []}
    en = parse(d / "source.srt")
    zh = parse(d / "zh-TW.srt") if (d / "zh-TW.srt").is_file() else []
    errors, warnings = check(en, zh) if zh else ([], [])
    text = {n: "\n".join(lines) for n, _, lines in zh}
    return {"cues": [{"n": n, "time": t, "en": " ".join(l), "zh": text.get(n, "")} for n, t, l in en],
            "errors": errors, "warnings": warnings}


def save_cues(d, texts):
    en = parse(d / "source.srt")
    if not isinstance(texts, list) or len(texts) != len(en) or not all(isinstance(t, str) for t in texts):
        raise Refused(409, "字幕段數和 source.srt 不同，請重新整理頁面")
    # Blank lines would split a cue in two.
    zh = [(n, t, [l.strip() for l in x.splitlines() if l.strip()] or [""]) for (n, t, _), x in zip(en, texts)]
    errors, warnings = check(en, zh)
    if not errors:
        tmp = d / "zh-TW.srt.part"
        tmp.write_text("\n".join(f"{n}\n{t}\n" + "\n".join(l) + "\n" for n, t, l in zh), encoding="utf-8")
        tmp.replace(d / "zh-TW.srt")
    return {"saved": not errors, "errors": errors, "warnings": warnings}


def vtt(d):
    if not (d / "zh-TW.srt").is_file():
        return "WEBVTT\n"
    return "WEBVTT\n\n" + "\n".join(
        f"{t.replace(',', '.')}\n" + "\n".join(l).replace("&", "&amp;").replace("<", "&lt;") + "\n"
        for _, t, l in parse(d / "zh-TW.srt"))


def search(q):
    url = "https://images-api.nasa.gov/search?" + urllib.parse.urlencode(
        {"q": q, "media_type": "video", "page_size": 20})
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            items = json.load(r)["collection"]["items"]
    except (OSError, ValueError, KeyError) as e:
        raise Refused(502, f"NASA 搜尋失敗：{e}")
    found = [i["data"][0] for i in items if i.get("data")]
    return [{"id": x["nasa_id"], "title": x.get("title", ""), "date": x.get("date_created", "")[:10],
             "description": x.get("description", "")[:240]} for x in found if valid_id(x.get("nasa_id"))]


def import_request(query, stream, length):
    """Save the request body, if any, as the video file and register the import."""
    tmp = None
    try:
        if length:
            (ROOT / "videos").mkdir(exist_ok=True)
            if length > shutil.disk_usage(ROOT).free // 2:
                raise Refused(413, "磁碟空間不足")
            tmp = ROOT / "videos" / f".incoming-{uuid.uuid4().hex}"
            with tmp.open("wb") as f:
                left = length
                while left and (chunk := stream.read(min(left, 1 << 20))):
                    f.write(chunk)
                    left -= len(chunk)
            if left:
                raise Refused(400, "檔案沒有傳完")
        return import_video.register(query.get("url", ""), query.get("rights"), query.get("lang", "auto"),
                                     tmp, query.get("name"))
    except ValueError as e:
        raise Refused(400, str(e))
    except FileExistsError as e:
        raise Refused(409, str(e))
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    jobs = None

    def log_message(self, *args):
        pass

    def send(self, status, body, kind="application/json; charset=utf-8", cache="no-store"):
        data = body if isinstance(body, bytes) else (
            body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(data)

    def handle_request(self, route):
        try:
            # Other websites must not be able to drive this server through the browser.
            port = self.server.server_address[1]
            if self.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
                raise Refused(403, "forbidden")
            url = urllib.parse.urlsplit(self.path)
            route([urllib.parse.unquote(p) for p in url.path.strip("/").split("/")],
                  dict(urllib.parse.parse_qsl(url.query)))
        except Refused as e:
            self.send(e.status, {"error": str(e)})
        except SystemExit as e:  # parse() exits on a malformed SRT
            self.send(422, {"error": str(e)})
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def do_GET(self):
        self.handle_request(self.get)

    def do_POST(self):
        self.handle_request(self.post)

    def get(self, path, query):
        match path:
            case [""]:
                self.send(200, PAGE, "text/html; charset=utf-8")
            case ["api", "state"]:
                self.send(200, {"videos": list_videos(), "jobs": self.jobs.summary(),
                                "outdated": code_version() != STARTED_WITH})
            case ["api", "settings"]:
                self.send(200, system_info.collect(ROOT))
            case ["api", "search"]:
                self.send(200, search(query.get("q", "")))
            case ["api", "cues", v]:
                self.send(200, load_cues(folder(v)))
            case ["api", "jobs", n] if n.isdecimal() and 1 <= int(n) <= len(self.jobs.items):
                self.send(200, {"log": self.jobs.items[int(n) - 1]["log"]})
            case ["thumb", v]:
                self.send(200, thumbnail(folder(v)), "image/jpeg", "max-age=31536000")
            case ["vtt", v]:
                self.send(200, vtt(folder(v)), "text/vtt; charset=utf-8")
            case ["media", v, ("video.mp4" | "zh-TW.mp4") as name]:
                self.media(folder(v) / name)
            case _:
                raise Refused(404, "not found")

    def post(self, path, query):
        length = self.headers.get("Content-Length", "")
        if path == ["api", "import"] and length.isdecimal() and int(length) <= MAX_FILE:
            self.close_connection = True  # a refused body may be left unread
            if self.headers.get("X-Subtitle-UI") != "1":
                raise Refused(403, "forbidden")
            return self.send(200, {"id": import_request(query, self.rfile, int(length))})
        # Read the body first, so a refusal leaves the connection usable.
        if not length.isdecimal() or int(length) > 2_000_000:
            self.close_connection = True
            raise Refused(413, "request too large")
        raw = self.rfile.read(int(length))
        # A custom header forces a CORS preflight, which this server never grants.
        if self.headers.get("X-Subtitle-UI") != "1":
            raise Refused(403, "forbidden")
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            raise Refused(400, "bad JSON")
        if not isinstance(body, dict):
            raise Refused(400, "bad JSON")
        match path:
            case ["api", "jobs"]:
                self.send(200, {"n": self.jobs.add(body.get("video"), body.get("steps"), body.get("replace"))})
            case ["api", "jobs", n, "cancel"] if n.isdecimal():
                self.jobs.cancel(int(n))
                self.send(200, {})
            case ["api", "delete"]:
                self.send(200, delete_videos(self.jobs, body.get("videos")))
            case ["api", "open"]:
                open_request(body)
                self.send(200, {})
            case ["api", "cues", v]:
                d = folder(v)
                if self.jobs.busy(v):
                    raise Refused(409, "工作進行中，請等它結束再儲存")
                self.send(200, save_cues(d, body.get("texts")))
            case _:
                raise Refused(404, "not found")

    def media(self, path):
        """Serve a file with Range support, which browsers need for seeking."""
        if not path.is_file():
            raise Refused(404, "檔案不存在")
        with path.open("rb") as f:
            size = os.fstat(f.fileno()).st_size
            start, end, status = 0, size - 1, 200
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
            if m and any(m.groups()):
                if m[1]:
                    start, end = int(m[1]), min(int(m[2] or end), end)
                else:
                    start = max(0, size - int(m[2]))
                if start > end:
                    raise Refused(416, "bad range")
                status = 206
            self.send_response(status)
            self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "video/mp4")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("Cache-Control", "no-cache")
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            f.seek(start)
            left = end - start + 1
            while left > 0 and (chunk := f.read(min(left, 1 << 20))):
                self.wfile.write(chunk)
                left -= len(chunk)


def make_server(port):
    handler = type("BoundHandler", (Handler,), {"jobs": Jobs()})
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    server.daemon_threads = True
    server.jobs = handler.jobs
    return server


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-open", action="store_true", help="do not open the browser")
    a = p.parse_args()
    try:
        server = make_server(a.port)
    except OSError as e:
        sys.exit(f"cannot listen on port {a.port}: {e.strerror}. Is the UI already running? Try --port.")
    url = f"http://127.0.0.1:{server.server_address[1]}"
    print(f"{url}  (Ctrl+C to stop)", flush=True)
    if not a.no_open:
        webbrowser.open(url)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.jobs.kill()


if __name__ == "__main__":
    main()
