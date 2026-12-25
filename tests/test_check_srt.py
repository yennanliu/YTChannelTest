import tempfile
import unittest
from pathlib import Path

from helpers import ROOT, load

srt = load("check_srt")
T1 = "00:00:01,000 --> 00:00:03,000"
T2 = "00:00:03,000 --> 00:00:05,500"


class ParseTest(unittest.TestCase):
    def parse(self, data):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.srt"
            p.write_bytes(data)
            return srt.parse(p)

    def test_multiline_cues(self):
        self.assertEqual(self.parse(f"1\n{T1}\na\nb\n\n2\n{T2}\nc\n".encode()),
                         [("1", T1, ["a", "b"]), ("2", T2, ["c"])])

    def test_bom_and_windows_newlines(self):
        self.assertEqual(self.parse(f"\ufeff1\r\n{T1}\r\n黑洞\r\n".encode()), [("1", T1, ["黑洞"])])

    def test_malformed_timestamp_is_rejected(self):
        with self.assertRaises(SystemExit):
            self.parse(b"1\n00:01 --> 00:02\na\n")


class CheckTest(unittest.TestCase):
    src = [("1", T1, ["one"]), ("2", T2, ["two"])]

    def errors(self, *dst):
        return srt.check(self.src, list(dst))[0]

    def test_matching_file_passes(self):
        self.assertEqual(srt.check(self.src, [("1", T1, ["一"]), ("2", T2, ["二"])]), ([], []))

    def test_missing_cue(self):
        self.assertIn("cue count differs", self.errors(("1", T1, ["一"]))[0])

    def test_changed_timestamp(self):
        self.assertIn("timestamp changed", self.errors(("1", T2, ["一"]), ("2", T2, ["二"]))[0])

    def test_empty_cue(self):
        self.assertIn("empty", self.errors(("1", T1, [""]), ("2", T2, ["二"]))[0])

    def test_line_length_boundary(self):
        self.assertEqual(self.errors(("1", T1, ["字" * 18]), ("2", T2, ["二"])), [])
        self.assertIn("over", self.errors(("1", T1, ["字" * 19]), ("2", T2, ["二"]))[0])

    def test_too_many_lines(self):
        self.assertIn("over", self.errors(("1", T1, ["一", "二", "三"]), ("2", T2, ["二"]))[0])

    def test_fast_cue_only_warns(self):
        errors, warnings = srt.check([("1", T1, ["x"])], [("1", T1, ["字" * 18, "字" * 5])])
        self.assertEqual(errors, [])
        self.assertIn("11.5 chars/s", warnings[0])

    def test_non_positive_duration(self):
        t = "00:00:03,000 --> 00:00:03,000"
        self.assertIn("non-positive", srt.check([("1", t, ["x"])], [("1", t, ["一"])])[0][0])

    def test_tiny_cue_is_rejected(self):
        t = "00:01:12,740 --> 00:01:12,820"  # seen in a real Whisper run
        self.assertIn("invented", srt.check([("1", t, ["x"])], [("1", t, ["一"])])[0][0])

    def test_ascii_counts_as_half_width(self):
        self.assertEqual(srt.width("NASA黑洞"), 4)


class RepoSubtitlesTest(unittest.TestCase):
    def test_every_translated_video_passes(self):
        files = sorted((ROOT / "videos").glob("*/zh-TW.srt"))
        self.assertTrue(files)
        for f in files:
            if f.parent.name.startswith(("yt-", "file-")):
                continue  # imported videos stay on this computer
            with self.subTest(video=f.parent.name):
                self.assertEqual(srt.check(srt.parse(f.with_name("source.srt")), srt.parse(f))[0], [])
