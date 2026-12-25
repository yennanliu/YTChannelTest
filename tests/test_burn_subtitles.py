import contextlib
import io
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from helpers import load


class BurnTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.burn = load("burn_subtitles")
        self.burn.ROOT = Path(tmp.name)
        self.dir = self.burn.ROOT / "videos/x"
        self.dir.mkdir(parents=True)
        (self.dir / "video.mp4").touch()
        (self.dir / "zh-TW.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\n字幕\n")
        self.burn.display_size = lambda video: (1280, 720)
        self.out = self.dir / "zh-TW.mp4"

    def run_main(self, *args, code=0):
        def fake_run(cmd, cwd):
            self.cmd = cmd
            (cwd / cmd[-1]).write_text("new")
            return types.SimpleNamespace(returncode=code)

        fake = types.SimpleNamespace(get_ffmpeg_exe=lambda: "ffmpeg")
        with mock.patch.dict(sys.modules, imageio_ffmpeg=fake), mock.patch("subprocess.run", fake_run), \
                mock.patch("sys.argv", ["x", "x", *args]), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.burn.main()

    def test_writes_output_with_chosen_font(self):
        self.run_main("--font", "My Font")
        self.assertEqual(self.out.read_text(), "new")
        self.assertIn("subtitles=zh-TW.srt:force_style='FontName=My Font,", " ".join(self.cmd))

    def test_longest_line_always_fits(self):
        cues = [("1", "", ["字" * 18, "短"])]
        self.assertEqual(self.burn.font_size(1920, 1080, cues), 17)
        for w, h in ((480, 854), (1080, 1920), (1080, 1080)):
            with self.subTest(size=(w, h)):
                self.assertLess(18 * self.burn.font_size(w, h, cues), 288 * w / h)

    def test_rotated_phone_video_counts_as_vertical(self):
        probe = '{"streams": [{"width": 1920, "height": 1080, "side_data_list": [{"rotation": -90}]}]}'
        with mock.patch("subprocess.run", return_value=types.SimpleNamespace(stdout=probe, stderr="")):
            self.assertEqual(load("burn_subtitles").display_size("x"), (1080, 1920))

    def test_failure_keeps_old_output_and_cleans_up(self):
        self.out.write_text("old")
        with self.assertRaises(SystemExit):
            self.run_main(code=1)
        self.assertEqual(self.out.read_text(), "old")
        self.assertEqual(list(self.dir.glob("*.part.*")), [])

    def test_each_run_uses_its_own_temporary_file(self):
        self.run_main()
        first = self.cmd[-1]
        self.run_main()
        self.assertNotEqual(first, self.cmd[-1])

    def test_missing_subtitles_and_unsafe_font_fail(self):
        with self.assertRaises(SystemExit):
            self.run_main("--font", "a',drawtext=x")
        (self.dir / "zh-TW.srt").unlink()
        with self.assertRaises(SystemExit):
            self.run_main()
        self.assertFalse(self.out.exists())
