#!/usr/bin/env -S uv run
"""Upload videos/<id>/video.mp4 to YouTube as PRIVATE, with zh-TW subtitles.

Usage: uv run scripts/upload_youtube.py <id> [--dry-run] [--yes]

Title and description come from videos/<id>/upload.json. The new video's ID is
saved to videos/<id>/youtube.json, so a rerun never uploads the video twice: it
only adds the subtitles if they are missing. Visibility is always private; make
the video public yourself in YouTube Studio after reviewing it.
"""
import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from progress import progress as report  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
# Secrets live outside the repo so they cannot be committed.
CONFIG = Path.home() / ".config" / "ytchanneltest"
CLIENT, TOKEN = CONFIG / "client_secret.json", CONFIG / "token.json"
# captions.insert needs force-ssl, which also covers videos.insert.
SCOPES = ["https://www.googleapis.com/auth/youtube.force-ssl"]
CAPTION_LANG = "zh-TW"


def may_upload(source):
    """Imports need a stated right to republish. NASA footage carries its credit."""
    return source.get("credit") == "NASA" or source.get("rights") in ("own", "permission", "cc-by", "public-domain")


def video_body(meta):
    title, description = meta["title"], meta["description"]
    if not title.strip() or len(title) > 100:
        sys.exit("title must be 1-100 characters")
    if len(description) > 5000:
        sys.exit("description must be at most 5000 characters")
    if any(c in title + description for c in "<>"):
        sys.exit("title and description must not contain < or >")
    return {
        "snippet": {
            "title": title,
            "description": description,
            "tags": meta.get("tags", []),
            "categoryId": meta.get("category_id", "28"),
            "defaultLanguage": CAPTION_LANG,
            "defaultAudioLanguage": meta.get("audio_language", "en"),
        },
        "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False},
    }


def save_private(path, text):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)


def login():
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow

    creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES) if TOKEN.exists() else None
    if creds and not creds.valid:
        try:
            creds.refresh(Request())
        except RefreshError:
            creds = None  # expired or revoked: sign in again
    if not creds:
        if not CLIENT.exists():
            sys.exit(f"missing {CLIENT}\nSee docs/youtube-upload.md for the one-time setup.")
        creds = InstalledAppFlow.from_client_secrets_file(str(CLIENT), SCOPES).run_local_server(port=0)
    save_private(TOKEN, creds.to_json())
    return creds


def upload_video(yt, path, body):
    from googleapiclient.http import MediaFileUpload

    media = MediaFileUpload(str(path), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
    request = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    response = None
    while response is None:
        progress, response = request.next_chunk(num_retries=5)
        if progress:
            print(f"  {progress.progress():.0%}")
            report(progress.progress())
    return response["id"]


def add_captions(yt, video_id, path):
    from googleapiclient.http import MediaFileUpload

    tracks = yt.captions().list(part="snippet", videoId=video_id).execute()["items"]
    if any(t["snippet"]["language"].lower() == CAPTION_LANG.lower()
           and t["snippet"].get("trackKind", "").lower() != "asr" for t in tracks):
        print("subtitles already there, skipping")
        return
    yt.captions().insert(
        part="snippet",
        body={"snippet": {"videoId": video_id, "language": CAPTION_LANG, "name": "", "isDraft": False}},
        media_body=MediaFileUpload(str(path), mimetype="application/octet-stream"),
    ).execute(num_retries=5)
    print("subtitles added")


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("id")
    p.add_argument("--dry-run", action="store_true", help="check files and show what would be sent")
    p.add_argument("--yes", action="store_true", help="skip the channel confirmation")
    a = p.parse_args()

    d = ROOT / "videos" / a.id
    video, srt, record = d / "video.mp4", d / "zh-TW.srt", d / "youtube.json"
    for f in (video, srt, d / "upload.json"):
        if not f.is_file():
            sys.exit(f"missing {f}")
    source = d / "source.json"
    if not source.is_file() or not may_upload(json.loads(source.read_text(encoding="utf-8"))):
        sys.exit("這支影片沒有可以重新上傳的授權依據，不能上傳")
    body = video_body(json.loads((d / "upload.json").read_text(encoding="utf-8")))
    if a.dry_run:
        print(json.dumps(body, ensure_ascii=False, indent=2))
        print(f"video: {video} ({video.stat().st_size / 1e6:.1f} MB)\nsubtitles: {srt}")
        print("dry run: nothing was sent")
        return

    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError

    CONFIG.mkdir(parents=True, exist_ok=True, mode=0o700)
    yt = build("youtube", "v3", credentials=login())
    try:
        if record.exists():
            video_id = json.loads(record.read_text())["video_id"]
            print(f"already uploaded as {video_id}, not uploading again")
        else:
            channels = yt.channels().list(part="snippet", mine=True).execute().get("items", [])
            if not channels:
                sys.exit("this Google account has no YouTube channel")
            print(f"channel: {channels[0]['snippet']['title']}")
            if not a.yes and input("Upload to this channel as private? [y/N] ").strip().lower() != "y":
                sys.exit("cancelled")
            video_id = upload_video(yt, video, body)
            record.write_text(json.dumps({"video_id": video_id}, indent=2) + "\n")
        add_captions(yt, video_id, srt)
    except HttpError as e:
        sys.exit(f"YouTube API error {e.resp.status}: {e.reason}")
    print(f"https://studio.youtube.com/video/{video_id}/edit")


if __name__ == "__main__":
    main()
