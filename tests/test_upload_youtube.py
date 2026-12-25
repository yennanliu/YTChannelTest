"""Uses the real Google client library with fake HTTP responses. Nothing is sent."""
import contextlib
import io
import json
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import googleapiclient.discovery
from googleapiclient.http import HttpMockSequence

from helpers import ROOT, load

META = {"title": "標題", "description": "說明"}
OK = {"status": "200"}
CHANNEL = (OK, json.dumps({"items": [{"snippet": {"title": "Test"}}]}))
UPLOAD = [({"status": "200", "location": "https://upload.example/x"}, ""), (OK, '{"id": "VID1"}')]
NO_CAPTIONS = (OK, '{"items": []}')
CAPTION_ADDED = (OK, '{"id": "C1"}')
QUOTA = ({"status": "403"}, '{"error": {"message": "quota"}}')


def captions(kind):
    return (OK, json.dumps({"items": [{"snippet": {"language": "zh-TW", "trackKind": kind}}]}))


class MetadataTest(unittest.TestCase):
    def setUp(self):
        self.up = load("upload_youtube")

    def test_always_private(self):
        body = self.up.video_body({**META, "privacyStatus": "public", "status": {"privacyStatus": "public"}})
        self.assertEqual(body["status"]["privacyStatus"], "private")

    def test_limits(self):
        self.up.video_body({"title": "字" * 100, "description": "字" * 5000})
        for bad in ({"title": "字" * 101}, {"title": " "}, {"description": "字" * 5001}, {"title": "a<b"}):
            with self.subTest(list(bad)), self.assertRaises(SystemExit):
                self.up.video_body({**META, **bad})

    def test_token_file_is_owner_only(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "token.json"
            self.up.save_private(p, "{}")
            self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600)

    def test_every_upload_json_in_repo_is_valid(self):
        for f in (ROOT / "videos").glob("*/upload.json"):
            with self.subTest(video=f.parent.name):
                self.up.video_body(json.loads(f.read_text(encoding="utf-8")))


class UploadTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.up = load("upload_youtube")
        self.up.ROOT = Path(tmp.name)
        self.up.CONFIG = self.up.ROOT / "config"
        self.up.login = mock.Mock(return_value=None)
        self.dir = self.up.ROOT / "videos/x"
        self.dir.mkdir(parents=True)
        (self.dir / "video.mp4").write_bytes(b"0" * 100)
        (self.dir / "zh-TW.srt").write_text("1\n")
        (self.dir / "upload.json").write_text(json.dumps(META))
        (self.dir / "source.json").write_text('{"rights": "own"}')
        self.record = self.dir / "youtube.json"

    def run_main(self, responses, answer="y", args=()):
        """Return (error or None, requests sent)."""
        http = HttpMockSequence(responses)
        real = googleapiclient.discovery.build
        error = None
        with mock.patch("googleapiclient.discovery.build",
                        lambda *a, **k: real("youtube", "v3", http=http, static_discovery=True)), \
                mock.patch("builtins.input", return_value=answer), \
                mock.patch("sys.argv", ["x", "x", *args]), contextlib.redirect_stdout(io.StringIO()):
            try:
                self.up.main()
            except SystemExit as e:
                error = str(e)
        return error, http.request_sequence

    def test_dry_run_needs_no_login_and_sends_nothing(self):
        self.assertEqual(self.run_main([], args=["--dry-run"]), (None, []))
        self.up.login.assert_not_called()

    def test_uploads_private_video_then_subtitles(self):
        error, sent = self.run_main([CHANNEL, *UPLOAD, NO_CAPTIONS, CAPTION_ADDED])
        self.assertIsNone(error)
        self.assertEqual(json.loads(sent[1][2])["status"]["privacyStatus"], "private")
        self.assertIn("/captions", sent[4][0])
        self.assertEqual(json.loads(self.record.read_text()), {"video_id": "VID1"})

    def test_declining_uploads_nothing(self):
        error, sent = self.run_main([CHANNEL], answer="")
        self.assertEqual((error, len(sent)), ("cancelled", 1))
        self.assertFalse(self.record.exists())

    def test_rerun_after_caption_failure_only_adds_captions(self):
        error, _ = self.run_main([CHANNEL, *UPLOAD, NO_CAPTIONS, QUOTA])
        self.assertIn("403", error)
        error, sent = self.run_main([NO_CAPTIONS, CAPTION_ADDED])
        self.assertIsNone(error)
        self.assertTrue(all("/captions" in request[0] for request in sent))

    def test_existing_subtitles_are_not_duplicated(self):
        self.record.write_text('{"video_id": "VID1"}')
        self.assertEqual(len(self.run_main([captions("standard")])[1]), 1)

    def test_auto_generated_captions_do_not_block_ours(self):
        self.record.write_text('{"video_id": "VID1"}')
        self.assertEqual(len(self.run_main([captions("asr"), CAPTION_ADDED])[1]), 2)

    def test_videos_without_upload_rights_are_refused(self):
        for source in ('{"rights": "personal"}', "{}"):
            (self.dir / "source.json").write_text(source)
            with self.subTest(source):
                self.assertIn("不能上傳", self.run_main([])[0])
        self.up.login.assert_not_called()

    def test_missing_subtitles_stop_before_login(self):
        (self.dir / "zh-TW.srt").unlink()
        self.assertIn("missing", self.run_main([])[0])
        self.up.login.assert_not_called()
