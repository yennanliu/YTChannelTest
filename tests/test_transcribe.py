import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT

FAKE_UV = """#!/usr/bin/env bash
if [[ "$*" == *" python "* ]]; then
  while [[ "$1" != python ]]; do shift; done
  exec "$REAL_PYTHON" "${@:2}"
fi
[[ -n "${FAKE_FAIL:-}" ]] && exit 3
echo "$@" > "$ARGS_FILE"
while [[ $# -gt 0 ]]; do [[ "$1" == --output_dir ]] && out="$2"; shift; done
echo new > "$out/video.srt"
echo '{"language": "ja"}' > "$out/video.json"
"""


class TranscribeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for d in ("scripts", "bin", "videos/x"):
            (self.root / d).mkdir(parents=True)
        shutil.copy(ROOT / "scripts/transcribe.sh", self.root / "scripts")
        (self.root / "bin/uv").write_text(FAKE_UV)
        (self.root / "bin/uv").chmod(0o755)
        self.dir = self.root / "videos/x"

    def run_script(self, *args, **env):
        return subprocess.run(
            ["bash", str(self.root / "scripts/transcribe.sh"), *args], capture_output=True, text=True,
            env={**os.environ, "PATH": f"{self.root / 'bin'}:{os.environ['PATH']}",
                 "REAL_PYTHON": sys.executable, "ARGS_FILE": str(self.root / "args"), **env})

    def test_writes_en_srt_with_default_model(self):
        (self.dir / "video.mp4").touch()
        self.assertEqual(self.run_script("x").returncode, 0)
        self.assertEqual((self.dir / "source.srt").read_text(), "new\n")
        self.assertIn("--model turbo", (self.root / "args").read_text())

    def test_model_can_be_chosen(self):
        (self.dir / "video.mp4").touch()
        self.run_script("x", "small")
        self.assertIn("--model small", (self.root / "args").read_text())

    def test_language_comes_from_source_or_is_detected(self):
        (self.dir / "video.mp4").touch()
        source = self.dir / "source.json"
        for language, flag in (("ko", True), ("auto", False)):
            source.write_text(json.dumps({"title": "標題", "language": language}))
            self.assertEqual(self.run_script("x").returncode, 0)
            self.assertEqual("--language ko" in (self.root / "args").read_text(), flag)
        self.assertEqual(json.loads(source.read_text()), {"title": "標題", "language": "ja"})

    def test_missing_id_or_video_fails(self):
        self.assertNotEqual(self.run_script().returncode, 0)
        self.assertIn("missing", self.run_script("x").stderr)

    def test_failure_keeps_existing_subtitles(self):
        (self.dir / "video.mp4").touch()
        (self.dir / "source.srt").write_text("old\n")
        self.assertNotEqual(self.run_script("x", FAKE_FAIL="1").returncode, 0)
        self.assertEqual((self.dir / "source.srt").read_text(), "old\n")
