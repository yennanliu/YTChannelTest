import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import load

ID = "Dt92cs6Swks"


class ImportTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.iv = load("import_video")
        self.iv.ROOT = Path(tmp.name)
        self.iv.lookup = lambda video_id: {"title": "標題", "channel": "頻道"}

    def test_youtube_links(self):
        for url in (f"https://www.youtube.com/watch?v={ID}", f"https://m.youtube.com/watch?list=PL1&v={ID}&t=3s",
                    f"https://youtu.be/{ID}?si=x", f"https://www.youtube.com/shorts/{ID}", f" https://youtube.com/live/{ID} "):
            with self.subTest(url):
                self.assertEqual(self.iv.youtube_id(url), ID)

    def test_other_links_are_refused(self):
        for url in (f"https://evil.example/watch?v={ID}", f"https://youtube.com.evil.example/watch?v={ID}",
                    f"https://youtube.com@evil.example/watch?v={ID}", f"file:///watch?v={ID}", "https://youtu.be/",
                    "https://www.youtube.com/watch?v=--exec=rm", "https://www.youtube.com/@foxh", "http://[bad", "x"):
            with self.subTest(url):
                self.assertIsNone(self.iv.youtube_id(url))

    def test_register_link(self):
        new_id = self.iv.register(f"https://youtu.be/{ID}", "personal", "ja")
        self.assertEqual(new_id, f"yt-{ID}")
        source = json.loads((self.iv.ROOT / "videos" / new_id / "source.json").read_text())
        self.assertEqual((source["title"], source["channel"], source["page"]),
                         ("標題", "頻道", f"https://www.youtube.com/watch?v={ID}"))
        with self.assertRaises(FileExistsError):
            self.iv.register(f"https://youtu.be/{ID}", "personal", "ja")

    def test_rights_must_be_chosen(self):
        with self.assertRaises(ValueError):
            self.iv.register(f"https://youtu.be/{ID}", "", "ja")

    def test_download_command_ignores_user_config_and_ends_options(self):
        cmd = self.iv.download("-abcdefghij", Path("/x/video.part.mp4"))
        self.assertIn("--ignore-config", cmd)
        self.assertEqual(cmd[-2:], ["--", "https://www.youtube.com/watch?v=-abcdefghij"])

    def fetch(self, new_id, code=0):
        def fake(cmd, **kwargs):
            self.cmd = cmd
            (self.iv.ROOT / "videos" / new_id / "video.part.mp4").write_text("new")
            return subprocess.CompletedProcess(cmd, code)

        with mock.patch("subprocess.run", fake):
            self.iv.fetch(new_id)

    def test_failed_download_keeps_nothing(self):
        new_id = self.iv.register(f"https://youtu.be/{ID}", "personal", "ja")
        with self.assertRaises(SystemExit):
            self.fetch(new_id, code=1)
        self.assertEqual([p.name for p in (self.iv.ROOT / "videos" / new_id).iterdir()], ["source.json"])

    def test_own_file_is_used_instead_of_downloading(self):
        f = self.iv.ROOT / "in"
        f.write_text("x")
        new_id = self.iv.register(f"https://youtu.be/{ID}", "own", "ja", f, "talk.mp4")
        self.iv.convert = lambda original, out: ["ffmpeg", str(original)]
        self.fetch(new_id)
        self.assertEqual(self.cmd[0], "ffmpeg")
        self.assertEqual((self.iv.ROOT / "videos" / new_id / "video.mp4").read_text(), "new")
