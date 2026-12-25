#!/usr/bin/env -S uv run
"""Download a video (and NASA's own captions, if any) from images.nasa.gov.

Usage: uv run scripts/fetch_nasa.py <nasa_id> [--size medium]
Writes videos/<nasa_id>/video.mp4, source.official.srt and source.json.
"""
import argparse
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from progress import progress  # noqa: E402

API = "https://images-api.nasa.gov"
ROOT = Path(__file__).resolve().parent.parent


def get_items(url):
    with urllib.request.urlopen(url, timeout=60) as r:
        return json.load(r)["collection"]["items"]


def download(url, dest):
    # Asset links come back as http:// and may contain spaces.
    parts = urllib.parse.urlsplit(url)
    url = f"https://{parts.netloc}{urllib.parse.quote(urllib.parse.unquote(parts.path))}"
    tmp = dest.with_name(dest.name + ".part")
    with urllib.request.urlopen(url, timeout=60) as r, tmp.open("wb") as f:
        size, done = int(r.headers.get("Content-Length") or 0), 0
        while chunk := r.read(1 << 20):
            f.write(chunk)
            done += len(chunk)
            if size:
                progress(done / size)
    tmp.replace(dest)
    print(f"saved {dest.relative_to(ROOT)} ({dest.stat().st_size / 1e6:.1f} MB)")


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("nasa_id")
    p.add_argument("--size", default="medium",
                   choices=["orig", "large", "medium", "small", "mobile"])
    a = p.parse_args()
    if "/" in a.nasa_id or a.nasa_id in {".", ".."}:
        p.error("nasa_id must not contain a path")

    found = get_items(f"{API}/search?" + urllib.parse.urlencode({"nasa_id": a.nasa_id}))
    if not found:
        p.error(f"no such nasa_id: {a.nasa_id}")
    meta = found[0]["data"][0]
    urls = [i["href"] for i in get_items(f"{API}/asset/{urllib.parse.quote(a.nasa_id)}")]
    video = next((u for u in urls if u.endswith(f"~{a.size}.mp4")), None)
    if not video:
        p.error(f"no {a.size} mp4 for {a.nasa_id}")
    captions = next((u for u in urls if u.endswith(".srt")), None)

    out = ROOT / "videos" / a.nasa_id
    out.mkdir(parents=True, exist_ok=True)
    download(video, out / "video.mp4")
    if captions:
        download(captions, out / "source.official.srt")
    source = {k: meta.get(k) for k in ("nasa_id", "title", "date_created", "center", "description")}
    source["page"] = f"https://images.nasa.gov/details/{urllib.parse.quote(a.nasa_id)}"
    source["credit"] = "NASA"
    (out / "source.json").write_text(json.dumps(source, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
