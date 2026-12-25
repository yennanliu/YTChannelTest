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

EN = "1\n00:00:01,000 --> 00:00:03,000\nHello\n\n2\n00:00:03,000 --> 00:00:03,500\n???\n\n" \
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
        (self.dir / "source.srt").write_text(EN)
        (self.dir / "source.json").write_text(json.dumps({"title": "T", "page": "https://p", "credit": "NASA"}))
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
        en, zh = self.tr.parse(self.dir / "source.srt"), self.tr.parse(self.zh)
        self.assertEqual([c[:2] for c in en], [c[:2] for c in zh])
        self.assertEqual([(c[0], c[2]) for c in zh], [("1", ["你好"]), ("2", ["再見"]), ("3", ["結束"])])

    def test_claude_gets_no_tools(self):
        self.run_main(answer("你好", None, "再見", "結束"))
        self.assertEqual(self.cmd[self.cmd.index("--tools") + 1], "")

    def test_bad_answers_are_sent_back_then_fixed(self):
        self.run_main(answer("你好"), answer("不採用", None, "再見", "字" * 19), answer("", "", "", "結束"))
        self.assertEqual([[c["n"] for c in p["cues"]] for p in self.sent], [[1, 2, 3, 4], [2, 3, 4], [4]])
        self.assertIn("over", self.sent[2]["problems"][0])
        self.assertEqual([c[2] for c in self.tr.parse(self.zh)], [["你好"], ["再見"], ["結束"]])

    def test_punctuation_is_consistent(self):
        for line, tidied in (("你好,世界。", "你好，世界"), ("開 PR, 然後合併,", "開 PR，然後合併"), ("真的嗎?", "真的嗎？"),
                             ("共 3,000 個", "共 3,000 個"), ("比例 3:1", "比例 3:1"), ("Hello, world", "Hello, world")):
            self.assertEqual(self.tr.tidy(line), tidied)

    def test_cut_off_last_word_joins_its_sentence_and_noise_is_removed(self):
        t = "00:00:0{},000 --> 00:00:0{}".format
        cues = [("1", t(1, "3,000"), ["fewer things in code"]), ("2", t(3, "3,200"), ["review."]),
                ("3", t(3, "3,250"), ["uh"]), ("4", t(5, "6,000"), ["Next"]), ("5", t(8, "8,100"), ["la"])]
        joined, removed = self.tr.join_short(cues)
        self.assertEqual(joined, [("1", t(1, "3,200"), ["fewer things in code", "review."]), cues[3]])
        self.assertEqual([r[1] for r in removed], [["uh"], ["la"]])

    def test_gives_up_without_writing(self):
        with self.assertRaises(SystemExit):
            self.run_main(*[answer(None, None, None, "結束")] * 3)
        self.assertFalse(self.zh.exists())
        self.assertEqual((self.dir / "source.srt").read_text(), EN)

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
        (self.dir / "source.srt").write_text(EN)
        self.run_main(good, args=["--force"])
        self.assertEqual(f.read_text(), "mine")

    def test_imported_video_metadata_does_not_mention_nasa(self):
        meta = self.tr.upload_metadata(answer(), {"title": "T", "channel": "C", "page": "https://p", "rights": "cc-by",
                                                  "language": "ja"})
        self.assertNotIn("NASA", json.dumps(meta))
        self.assertIn("原片頻道：C", meta["description"])
        self.assertIn("CC BY", meta["description"])
        self.assertEqual(meta["audio_language"], "ja")

    def long_video(self, count=172):
        t = lambda s: f"00:{s // 60:02}:{s % 60:02},000"
        (self.dir / "source.srt").write_text("\n".join(
            f"{i}\n{t(i * 2)} --> {t(i * 2 + 2)}\nline {i}{'.' if i % 7 == 0 else ''}\n" for i in range(1, count + 1)))

    def run_long(self, reply):
        sent = []

        def fake(cmd, input, **kwargs):
            payload = json.loads(input)
            sent.append(payload)
            return subprocess.CompletedProcess(cmd, 0, json.dumps({"structured_output": reply(payload)}), "")

        with mock.patch("subprocess.run", fake), mock.patch("sys.argv", ["x", "x"]), \
                contextlib.redirect_stdout(io.StringIO()):
            self.tr.main()
        return sent

    @staticmethod
    def reply(payload):
        if "transcript" in payload:
            return {"title": "標題", "intro": "介紹", "glossary": [{"source": "line", "zh": "行"}]}
        return {"cues": [{"n": c["n"], "text": c["text"].replace("line", "行"), "invented": c["text"] == "line 100"}
                         for c in payload["cues"]]}

    def test_long_video_is_translated_in_parts_and_joined_in_order(self):
        self.long_video()
        sent = self.run_long(self.reply)
        zh, en = self.tr.parse(self.zh), self.tr.parse(self.dir / "source.srt")
        expected = [i for i in range(1, 173) if i != 100]
        self.assertEqual([c[2][0].rstrip(".") for c in zh], [f"行 {i}" for i in expected])
        self.assertEqual([c[:2] for c in zh], [c[:2] for c in en])
        self.assertEqual([c[0] for c in zh], [str(i) for i in range(1, 172)])
        parts = [p for p in sent if "cues" in p]
        self.assertGreater(len(parts), 2)
        self.assertTrue(all(p["glossary"] for p in parts))
        self.assertTrue(all(p["cues"][-1]["text"].endswith(".") for p in parts if p["after"]))

    def test_one_failed_part_means_nothing_is_written(self):
        self.long_video()
        with self.assertRaises(SystemExit):
            self.run_long(lambda p: self.reply(p) if "transcript" in p or p["before"] else {"cues": []})
        self.assertFalse(self.zh.exists())

    def test_claude_failure_is_reported(self):
        failed = subprocess.CompletedProcess([], 1, "", "not signed in")
        with mock.patch("subprocess.run", return_value=failed), self.assertRaisesRegex(SystemExit, "not signed in"):
            self.tr.ask_claude({}, "opus")
