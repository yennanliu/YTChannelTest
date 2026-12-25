import contextlib
import io
import unittest
from unittest import mock

from helpers import load


class ProgressTest(unittest.TestCase):
    def output(self, enabled, *values):
        p = load("progress")
        p.ENABLED = enabled
        with contextlib.redirect_stdout(io.StringIO()) as out:
            for v in values:
                p.progress(v)
        return out.getvalue()

    def test_prints_each_new_percentage_once(self):
        self.assertEqual(self.output(True, 0.1, 0.101, 0.5, 7), "@progress 0.10\n@progress 0.50\n@progress 1.00\n")

    def test_silent_on_the_command_line(self):
        self.assertEqual(self.output(False, 0.1), "")

    def test_length_is_unknown_without_ffprobe(self):
        with mock.patch("subprocess.run", side_effect=FileNotFoundError):
            self.assertEqual(load("progress").duration("x"), 0)
