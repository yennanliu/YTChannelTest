"""Claude is replaced by a fake; nothing is sent."""
import contextlib
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import load

EN = "1\n00:00:01,000 --> 00:00:03,000\nHello\n\n2\n00:00:03,000 --> 00:00:03,050\n???\n\n" \
     "3\n00:00:04,000 --> 00:00:06,000\nBye\n\n4\n00:00:07,000 --> 00:00:09,000\nEnd\n"


def answer(*texts):
    """None marks a cue as invented."""
    return {"cues": [{"n": i, "text": t or "", "invented": t is None} for i, t in enumerate(texts, 1)],
            "title": "標題<b>", "intro": "介紹"}


class TranslateTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tr = load("translate")
        self.tr.ROOT = Path(tmp.name)
        self.dir = self.tr.ROOT / "videos/x"
        self.dir.mkdir(parents=True)
        (self.tr.ROOT / "docs").mkdir()
        (self.tr.ROOT / "docs/translation-rules.md").write_text("rules")
        (self.dir / "en.srt").write_text(EN)
        (self.dir / "source.json").write_text(json.dumps({"title": "T", "page": "https://p"}))
        self.zh = self.dir / "zh-TW.srt"

    def run_main(self, *answers, args=()):
        self.sent = []

        def fake(cmd, input, **kwargs):
            self.cmd = cmd
            self.sent.append(json.loads(input))
            reply = {"structured_output": answers[len(self.sent) - 1]}
            return subprocess.CompletedProcess(cmd, 0, json.dumps(reply), "")

        with mock.patch("subprocess.run", fake), mock.patch("sys.argv", ["x", "x", *args]), \
                contextlib.redirect_stdout(io.StringIO()):
            self.tr.main()

    def test_drops_invented_cues_from_both_files(self):
        self.run_main(answer("你好", None, "再見", "結束"))
        en, zh = self.tr.parse(self.dir / "en.srt"), self.tr.parse(self.zh)
        self.assertEqual([c[:2] for c in en], [c[:2] for c in zh])
        self.assertEqual([(c[0], c[2]) for c in zh], [("1", ["你好"]), ("2", ["再見"]), ("3", ["結束"])])

    def test_claude_gets_no_tools(self):
        self.run_main(answer("你好", None, "再見", "結束"))
        self.assertEqual(self.cmd[self.cmd.index("--tools") + 1], "")

    def test_bad_answers_are_sent_back_then_fixed(self):
        self.run_main(answer("只有一段"), answer("字" * 19, None, "再見", "結束"), answer("你好", None, "再見", "結束"))
        self.assertEqual(len(self.sent), 3)
        self.assertIn("over", self.sent[2]["problems"][0])

    def test_gives_up_without_writing(self):
        with self.assertRaises(SystemExit):
            self.run_main(*[answer(None, None, None, "結束")] * 3)
        self.assertFalse(self.zh.exists())
        self.assertEqual((self.dir / "en.srt").read_text(), EN)

    def test_existing_translation_needs_force(self):
        self.zh.write_text("proofread")
        with self.assertRaises(SystemExit):
            self.run_main()
        self.assertEqual(self.zh.read_text(), "proofread")
        self.run_main(answer("你好", None, "再見", "結束"), args=["--force"])
        self.assertIn("你好", self.zh.read_text())

    def test_upload_metadata_is_valid_and_never_overwritten(self):
        good = answer("你好", None, "再見", "結束")
        self.run_main(good)
        f = self.dir / "upload.json"
        meta = json.loads(f.read_text())
        load("upload_youtube").video_body(meta)
        self.assertIn("影片來源：NASA", meta["description"])
        f.write_text("mine")
        (self.dir / "en.srt").write_text(EN)
        self.run_main(good, args=["--force"])
        self.assertEqual(f.read_text(), "mine")

    def test_claude_failure_is_reported(self):
        failed = subprocess.CompletedProcess([], 1, "", "not signed in")
        with mock.patch("subprocess.run", return_value=failed), self.assertRaisesRegex(SystemExit, "not signed in"):
            self.tr.ask_claude({}, "opus")
