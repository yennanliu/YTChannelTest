import http.client
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from helpers import load

T1, T2 = "00:00:01,000 --> 00:00:03,000", "00:00:03,000 --> 00:00:05,000"
EN, ZH = f"1\n{T1}\none\n\n2\n{T2}\ntwo\n", f"1\n{T1}\n一\n\n2\n{T2}\n二\n"
UI = {"X-Subtitle-UI": "1"}


def python(code):
    return lambda video, replace: [sys.executable, "-c", code, video]


class UiTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ui = load("ui")
        self.ui.ROOT = Path(tmp.name)
        self.ui.import_video.ROOT = self.ui.ROOT
        self.dir = self.ui.ROOT / "videos" / "My Clip"
        self.dir.mkdir(parents=True)
        (self.dir / "source.srt").write_text(EN)
        (self.dir / "zh-TW.srt").write_text(ZH)
        (self.dir / "video.mp4").write_bytes(b"0123456789")
        (self.ui.ROOT / "secret.txt").write_text("secret")
        self.ui.STEPS = {"check": python("import sys; print('hi', sys.argv[1])"), "burn": python("raise SystemExit(1)"),
                         "transcribe": python("import time; print('go'); time.sleep(60)"), "upload": python("")}
        self.server = self.ui.make_server(0)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.server.jobs.kill)

    def request(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(c.close)
        c.request(method, path, None if body is None else json.dumps(body), headers or {})
        r = c.getresponse()
        self.headers = r.headers
        return r.status, r.read()

    def get(self, path, **headers):
        return self.request("GET", path, headers={k.replace("_", "-"): v for k, v in headers.items()})

    def post(self, path, body, headers=UI):
        status, data = self.request("POST", path, body, headers)
        return status, json.loads(data)

    def job(self, n=1, until=("done", "failed", "cancelled")):
        for _ in range(500):
            job = next(j for j in json.loads(self.get("/api/state")[1])["jobs"] if j["n"] == n)
            if job["status"] in until:
                return job
            time.sleep(0.02)
        self.fail(f"job stuck: {job}")

    def test_page_and_state(self):
        self.assertIn("字幕工作台", self.get("/")[1].decode())
        v = json.loads(self.get("/api/state")[1])["videos"][0]
        self.assertEqual((v["id"], v["fetch"], v["translate"], v["burn"]), ("My Clip", True, True, False))

    def test_opens_only_known_files_and_places(self):
        opened = []
        self.ui.open_path = lambda path, reveal=False: opened.append((path, reveal))
        (self.dir / "youtube.json").write_text("{}")
        for body in ({"video": "My Clip", "name": "video.mp4", "reveal": True}, {"video": "My Clip"}, {"place": "videos"}):
            self.assertEqual(self.post("/api/open", body)[0], 200)
        self.assertEqual(opened, [(self.dir / "video.mp4", True), (self.dir, False), (self.ui.ROOT / "videos", False)])
        for body in ({"video": "My Clip", "name": "../../secret.txt"}, {"video": "My Clip", "name": "youtube.json"},
                     {"video": "My Clip", "name": "*"}, {"video": "My Clip", "name": ["video.mp4"]}, {"video": "..", "name": "secret.txt"},
                     {"place": "/etc"}, {"place": ["videos"]}, {}):
            self.assertEqual(self.post("/api/open", body)[0], 404, body)
        self.assertEqual(self.post("/api/open", {"video": "My Clip"}, headers={})[0], 403)
        self.assertEqual(len(opened), 3)

    def test_file_without_an_app_opens_in_the_text_editor(self):
        calls = []

        def run(cmd, **kwargs):
            calls.append(cmd)
            return mock.Mock(returncode=0 if "-t" in cmd else 1)

        with mock.patch.object(self.ui.sys, "platform", "darwin"), mock.patch.object(self.ui.subprocess, "run", run):
            self.ui.open_path(self.dir / "zh-TW.srt")
            self.assertEqual(calls[-1][:2], ["open", "-t"])
            with self.assertRaises(self.ui.Refused):
                self.ui.open_path(self.dir / "video.mp4")

    def test_thumbnail_is_made_once_and_again_for_a_new_video(self):
        calls = []

        def run(cmd, **kwargs):
            calls.append(cmd)
            Path(cmd[-1]).write_bytes(b"jpeg %d" % len(calls))
            return mock.Mock(returncode=0)

        with mock.patch.object(self.ui.subprocess, "run", run), mock.patch.object(self.ui, "video_seconds", lambda *a: 100):
            for _ in range(2):
                self.assertEqual(self.get("/thumb/My%20Clip"), (200, b"jpeg 1"))
            self.assertIn("20.00", calls[0])
            os.utime(self.dir / "thumb.jpg", (1, 1))
            self.assertEqual(self.get("/thumb/My%20Clip")[1], b"jpeg 2")
        self.assertEqual([f.name for f in self.dir.glob("thumb*")], ["thumb.jpg"])

    def test_no_thumbnail_without_a_readable_video(self):
        for result in ({"return_value": mock.Mock(returncode=1, stdout="")}, {"side_effect": FileNotFoundError}):
            with mock.patch.object(self.ui.subprocess, "run", **result):
                self.assertIn(self.get("/thumb/My%20Clip")[0], (404, 500))
        self.assertEqual(self.get("/thumb/..")[0], 404)
        self.assertEqual(list(self.dir.glob("thumb*")), [])

    def test_deletes_whole_folders_and_nothing_if_one_is_refused(self):
        other = self.ui.ROOT / "videos" / "other"
        other.mkdir()
        self.ui.move_to_trash = lambda path: path.rename(self.ui.ROOT / f"trash {path.name}")
        for bad, status in ((["My Clip", ".."], 404), (["My Clip", "nope"], 404), (["My Clip", ""], 404), ([], 400), ("My Clip", 400), (None, 400)):
            self.assertEqual(self.post("/api/delete", {"videos": bad})[0], status, bad)
        self.assertEqual(self.post("/api/delete", {"videos": ["other"]}, headers={})[0], 403)
        self.post("/api/jobs", {"video": "other", "steps": ["transcribe"]})
        self.assertEqual(self.post("/api/delete", {"videos": ["My Clip", "other"]})[0], 409)
        self.assertTrue(self.dir.is_dir() and other.is_dir())
        self.assertEqual(self.post("/api/delete", {"videos": ["My Clip", "My Clip"]}), (200, {"deleted": ["My Clip"], "failed": []}))
        self.assertFalse(self.dir.exists())
        self.assertTrue((self.ui.ROOT / "trash My Clip" / "zh-TW.srt").is_file())

    def test_video_that_cannot_go_to_the_trash_is_kept(self):
        with mock.patch.object(self.ui.subprocess, "run", side_effect=FileNotFoundError):
            self.assertEqual(self.post("/api/delete", {"videos": ["My Clip"]})[1], {"deleted": [], "failed": ["My Clip"]})
        self.assertTrue((self.dir / "video.mp4").is_file())

    def test_files_are_listed_with_folder(self):
        v = json.loads(self.get("/api/state")[1])["videos"][0]
        self.assertEqual(v["folder"], str(self.dir))
        self.assertEqual([f["name"] for f in v["files"]], ["video.mp4", "source.srt", "zh-TW.srt"])

    def test_settings_report_missing_tools_and_no_secrets(self):
        info = self.ui.system_info
        with mock.patch.object(info, "output", lambda *cmd: None if cmd[0] == "node" else "tool 1.2.3 x"), \
                mock.patch.object(info.upload_youtube, "CONFIG", self.ui.ROOT / "none"):
            status, data = self.get("/api/settings")
        self.assertEqual(status, 200)
        s = json.loads(data)
        self.assertEqual({t["name"]: t["version"] for t in s["tools"]}["node"], None)
        self.assertEqual({t["name"]: t["version"] for t in s["tools"]}["uv"], "1.2.3")
        self.assertEqual(s["disk"]["videos"], 10 + len(EN) + len(ZH.encode()))
        self.assertEqual({p["key"]: p["exists"] for p in s["places"]}["google"], False)

    def test_says_when_the_code_changed_since_it_started(self):
        self.assertFalse(json.loads(self.get("/api/state")[1])["outdated"])
        self.ui.STARTED_WITH["ui.py"] = 0
        self.assertTrue(json.loads(self.get("/api/state")[1])["outdated"])

    def test_redone_transcript_means_translation_is_outdated(self):
        (self.dir / "source.srt").write_text(f"1\n{T1}\none\n")
        self.assertFalse(json.loads(self.get("/api/state")[1])["videos"][0]["translate"])

    def test_progress_is_shown_but_not_logged(self):
        for line, value in (("@progress 0.42", 0.42), ("[download]  37.5% of 9MiB", 0.375)):
            self.ui.STEPS["check"] = python(f"print('{line}')")
            n = self.post("/api/jobs", {"video": "My Clip", "steps": ["check"]})[1]["n"]
            job = self.job(n)
            self.assertEqual(job["progress"], value)
            self.assertNotIn("@progress", json.loads(self.get(f"/api/jobs/{n}")[1])["log"])

    def test_job_runs_and_logs(self):
        self.assertEqual(self.post("/api/jobs", {"video": "My Clip", "steps": ["check"]}), (200, {"n": 1}))
        self.assertEqual(self.job()["status"], "done")
        self.assertIn("hi My Clip", json.loads(self.get("/api/jobs/1")[1])["log"])

    def test_failed_step_stops_the_rest(self):
        self.post("/api/jobs", {"video": "My Clip", "steps": ["burn", "check"]})
        job = self.job()
        self.assertEqual((job["status"], job["step"]), ("failed", "burn"))

    def test_busy_video_refuses_second_job_and_edits_then_cancels(self):
        self.post("/api/jobs", {"video": "My Clip", "steps": ["transcribe"]})
        self.job(until=("running",))
        self.assertEqual(self.post("/api/jobs", {"video": "My Clip", "steps": ["check"]})[0], 409)
        self.assertEqual(self.post("/api/cues/My%20Clip", {"texts": ["a", "b"]})[0], 409)
        self.assertEqual(self.post("/api/jobs/1/cancel", {})[0], 200)
        self.assertEqual(self.job()["status"], "cancelled")
        self.post("/api/jobs", {"video": "My Clip", "steps": ["check"]})  # the worker is free again
        self.assertEqual(self.job(2)["status"], "done")

    def test_invalid_jobs_are_refused(self):
        for body in ({"video": "My Clip", "steps": ["rm"]}, {"video": "My Clip", "steps": []},
                     {"video": "../x", "steps": ["check"]}, {"video": "--help", "steps": ["check"]},
                     {"video": "missing", "steps": ["check"]}, {"video": "My Clip", "steps": ["check", "upload"]}):
            with self.subTest(body):
                self.assertIn(self.post("/api/jobs", body)[0], (400, 404))

    def test_saving_subtitles(self):
        status, r = self.post("/api/cues/My%20Clip", {"texts": ["新\n\n字幕", "二"]})
        self.assertEqual((status, r["saved"]), (200, True))
        self.assertEqual((self.dir / "zh-TW.srt").read_text(), f"1\n{T1}\n新\n字幕\n\n2\n{T2}\n二\n")
        self.assertIn("00:00:01.000 --> 00:00:03.000\n新\n字幕", self.get("/vtt/My%20Clip")[1].decode())

    def test_invalid_subtitles_are_not_saved(self):
        self.assertFalse(self.post("/api/cues/My%20Clip", {"texts": ["字" * 19, "二"]})[1]["saved"])
        self.assertEqual(self.post("/api/cues/My%20Clip", {"texts": ["一"]})[0], 409)
        self.assertEqual((self.dir / "zh-TW.srt").read_text(), ZH)

    def test_other_websites_are_refused(self):
        job = {"video": "My Clip", "steps": ["check"]}
        self.assertEqual(self.post("/api/jobs", job, headers={})[0], 403)
        self.assertEqual(self.post("/api/jobs", job, headers={**UI, "Host": "evil.example"})[0], 403)
        self.assertEqual(self.get("/api/state", Host="evil.example")[0], 403)

    def test_files_outside_the_video_folder_are_not_served(self):
        for path in ("/media/..%2f..%2fsecret.txt/video.mp4", "/media/My%20Clip/..%2f..%2fsecret.txt",
                     "/media/My%20Clip/source.srt", "/secret.txt"):
            with self.subTest(path):
                self.assertEqual(self.get(path)[0], 404)

    def upload(self, query, body=b"", headers=UI):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(c.close)
        c.request("POST", "/api/import?" + query, body, headers)
        r = c.getresponse()
        return r.status, json.loads(r.read())

    def test_importing_a_file(self):
        status, r = self.upload("rights=personal&lang=ja&name=My%20talk.MOV", b"movie")
        self.assertEqual(status, 200)
        d = self.ui.ROOT / "videos" / r["id"]
        self.assertEqual((d / "original.mov").read_bytes(), b"movie")
        source = json.loads((d / "source.json").read_text())
        self.assertEqual((source["title"], source["rights"], source["language"]), ("My talk", "personal", "ja"))
        v = next(v for v in json.loads(self.get("/api/state")[1])["videos"] if v["id"] == r["id"])
        self.assertFalse(v["may_upload"])

    def test_bad_imports_leave_nothing_behind(self):
        for query, body in (("lang=ja&name=a.mp4", b"x"), ("rights=own&name=a.exe", b"x"), ("rights=own", b""),
                            ("rights=own&url=https://evil.example/watch?v=Dt92cs6Swks", b"")):
            with self.subTest(query):
                self.assertEqual(self.upload(query, body)[0], 400)
        self.assertEqual(self.upload("rights=own&name=a.mp4", b"x", {})[0], 403)
        self.assertEqual([p.name for p in (self.ui.ROOT / "videos").iterdir()], ["My Clip"])

    def test_video_ranges(self):
        path = "/media/My%20Clip/video.mp4"
        self.assertEqual(self.get(path), (200, b"0123456789"))
        self.assertEqual(self.get(path, Range="bytes=2-4"), (206, b"234"))
        self.assertEqual(self.headers["Content-Range"], "bytes 2-4/10")
        self.assertEqual(self.get(path, Range="bytes=7-"), (206, b"789"))
        self.assertEqual(self.get(path, Range="bytes=-2"), (206, b"89"))
        self.assertEqual(self.get(path, Range="bytes=99-")[0], 416)
