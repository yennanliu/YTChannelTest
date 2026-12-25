import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import load

ASSETS = ["http://images-assets.nasa.gov/video/My Clip/My Clip~medium.mp4",
          "http://images-assets.nasa.gov/video/My Clip/My Clip.srt"]
META = {"nasa_id": "My Clip", "title": "T", "date_created": "2020", "center": "HQ", "description": "D"}


class FetchTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.nasa = load("fetch_nasa")
        self.nasa.ROOT = Path(tmp.name)
        self.out = self.nasa.ROOT / "videos" / "My Clip"
        self.urls = []

    def run_main(self, *args, found=True, assets=ASSETS):
        def urlopen(url, timeout):
            self.urls.append(url)
            if "/search?" in url:
                items = [{"data": [META]}] if found else []
            elif "/asset/" in url:
                items = [{"href": a} for a in assets]
            else:
                r = io.BytesIO(b"data")
                r.headers = {"Content-Length": "4"}
                return r
            return io.BytesIO(json.dumps({"collection": {"items": items}}).encode())

        with mock.patch("urllib.request.urlopen", urlopen), mock.patch("sys.argv", ["x", *args]), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.nasa.main()

    def test_saves_video_captions_and_source(self):
        self.run_main("My Clip")
        self.assertEqual(sorted(p.name for p in self.out.iterdir()),
                         ["source.json", "source.official.srt", "video.mp4"])
        source = json.loads((self.out / "source.json").read_text())
        self.assertEqual((source["credit"], source["page"]),
                         ("NASA", "https://images.nasa.gov/details/My%20Clip"))

    def test_uses_https_and_escapes_spaces(self):
        self.run_main("My Clip")
        self.assertIn("https://images-assets.nasa.gov/video/My%20Clip/My%20Clip~medium.mp4", self.urls)

    def test_captions_are_optional(self):
        self.run_main("My Clip", assets=ASSETS[:1])
        self.assertFalse((self.out / "source.official.srt").exists())

    def test_unknown_id_and_missing_size_fail(self):
        with self.assertRaises(SystemExit):
            self.run_main("nope", found=False)
        with self.assertRaises(SystemExit):
            self.run_main("My Clip", "--size", "orig")

    def test_path_in_id_is_rejected_before_any_request(self):
        for bad in ("../x", "..", "a/b"):
            with self.subTest(bad), self.assertRaises(SystemExit):
                self.run_main(bad)
        self.assertEqual(self.urls, [])
