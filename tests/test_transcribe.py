"""Whisper is replaced by a fake; no model is loaded."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import load

SEGMENTS = [{"start": 0.0, "end": 1.5, "text": " Hello  there"}, {"start": 1.5, "end": 1.6, "text": " "},
            {"start": 3661.0004, "end": 3662.25, "text": " Bye"}]


class TranscribeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.t = load("transcribe")
        self.t.ROOT = Path(tmp.name)
        self.t.duration = lambda video: 100
        self.dir = self.t.ROOT / "videos/x"
        self.dir.mkdir(parents=True)
        self.video, self.srt = self.dir / "video.mp4", self.dir / "source.srt"
        self.video.touch()

    def run_main(self, *args, segments=SEGMENTS):
        self.t.run_whisper = mock.Mock(return_value={"language": "ja", "segments": segments})
        with mock.patch("sys.argv", ["x", "x", *args]), contextlib.redirect_stdout(io.StringIO()):
            self.t.main()
        return self.t.run_whisper.call_args.args

    def test_writes_numbered_srt_without_empty_cues(self):
        self.assertEqual(self.run_main(), (self.video, "turbo", "en"))
        self.assertEqual(self.srt.read_text(), "1\n00:00:00,000 --> 00:00:01,500\nHello there\n\n"
                                               "2\n01:01:01,000 --> 01:01:02,250\nBye\n")

    def test_model_can_be_chosen(self):
        self.assertEqual(self.run_main("--model", "small")[1], "small")

    def test_language_comes_from_source_or_is_detected(self):
        source = self.dir / "source.json"
        for language, passed in (("ko", "ko"), ("auto", None)):
            source.write_text(json.dumps({"title": "標題", "language": language}))
            self.assertEqual(self.run_main()[2], passed)
        self.assertEqual(json.loads(source.read_text()), {"title": "標題", "language": "ja"})

    def test_no_video_or_no_speech_keeps_existing_subtitles(self):
        self.srt.write_text("old\n")
        with self.assertRaisesRegex(SystemExit, "no speech"):
            self.run_main(segments=[])
        self.video.unlink()
        with self.assertRaisesRegex(SystemExit, "missing"):
            self.run_main()
        self.assertEqual(self.srt.read_text(), "old\n")

    def test_position_in_whisper_output_becomes_progress(self):
        out, seen = io.StringIO(), []
        self.t.progress = seen.append
        w = self.t.Watcher(out, 7200)
        for text in ("[00:01.000 --> 12:", "00.000] Hi\n", "other\n", "[59:00.000 --> 01:00:00.000] Yo\n"):
            w.write(text)
        self.assertEqual(seen, [0.1, 0.5])
        self.assertIn("Hi\nother\n", out.getvalue())
