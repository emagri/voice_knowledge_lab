"""Tests for the local web frontend server (frontend/server.py).

Conventions match the rest of the suite: stdlib unittest, fakes where the
real CLI or models would be slow. Skipped when the optional ``frontend``
extra (fastapi/uvicorn) is not installed.
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "frontend"))

try:
    import fastapi  # noqa: F401
    from fastapi.testclient import TestClient

    import server

    FASTAPI_AVAILABLE = True
except ImportError:  # pragma: no cover - depends on the optional extra
    FASTAPI_AVAILABLE = False

STUB_OK = """\
import json, pathlib, sys, time
runs = pathlib.Path(sys.argv[1])
time.sleep(0.2)
print("Saved artifacts to:", runs / "stub_run")
rd = runs / "stub_run"
rd.mkdir(exist_ok=True)
(rd / "run_summary.json").write_text(json.dumps({"stub": True}))
"""

STUB_FAIL = """\
import sys
print("boom", file=sys.stderr)
sys.exit(3)
"""


def wait_status(client, predicate, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = client.get("/api/status").json()
        if predicate(body):
            return body
        time.sleep(0.05)
    raise AssertionError(f"status never satisfied: {client.get('/api/status').json()}")


@unittest.skipUnless(FASTAPI_AVAILABLE, "frontend extra not installed")
class BrowsingApiTest(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(server.app)
        self._tmp = tempfile.TemporaryDirectory()
        self.runs_root = Path(self._tmp.name) / "runs"
        self.runs_root.mkdir()
        # Re-mount static media at the patched root, ahead of the catch-all.
        from starlette.routing import Mount
        from starlette.staticfiles import StaticFiles

        routes = server.app.router.routes
        routes[:] = [r for r in routes if getattr(r, "name", None) != "media"]
        routes.insert(
            next(
                (i for i, r in enumerate(routes) if getattr(r, "name", None) == "static"),
                len(routes),
            ),
            Mount("/media", StaticFiles(directory=self.runs_root), name="media"),
        )
        self._patch = mock.patch.object(server, "RUNS_DIR", self.runs_root)
        self._patch.start()
        self.addCleanup(self._patch.stop)
        self.addCleanup(self._tmp.cleanup)

        self.run_id = "20990101_000000_test"
        self.run_dir = self.runs_root / self.run_id
        self.run_dir.mkdir()
        self.audio_bytes = b"ID3" + bytes(range(256)) * 4
        (self.run_dir / "00_audio.mp3").write_bytes(self.audio_bytes)
        (self.run_dir / "run_summary.json").write_text(json.dumps({"audio_path": str(self.run_dir)}))

    def test_list_runs_includes_fixture_with_flags(self):
        body = self.client.get("/api/runs").json()
        entry = next(r for r in body["runs"] if r["id"] == self.run_id)
        self.assertTrue(entry["has_summary"])
        self.assertTrue(entry["has_audio"])

    def test_turns_prefers_cleaned(self):
        (self.run_dir / "02_cleaned_turns.json").write_text(
            json.dumps([{"index": 0, "speaker": "A", "text": "hi"}])
        )
        body = self.client.get(f"/api/runs/{self.run_id}/turns").json()
        self.assertEqual(body["source"], "cleaned")
        self.assertEqual(body["turns"][0]["speaker"], "A")

    def test_turns_fall_back_to_raw(self):
        (self.run_dir / "01_raw_turns.jsonl").write_text(
            json.dumps({"index": 0, "speaker": "SPEAKER_0", "text": "raw"}) + "\n"
        )
        body = self.client.get(f"/api/runs/{self.run_id}/turns").json()
        self.assertEqual(body["source"], "raw")
        self.assertEqual(body["turns"][0]["text"], "raw")

    def test_turns_missing_returns_404(self):
        self.assertEqual(self.client.get(f"/api/runs/{self.run_id}/turns").status_code, 404)

    def test_unknown_run_returns_404(self):
        self.assertEqual(self.client.get("/api/runs/nope/turns").status_code, 404)

    def test_media_range_request(self):
        url = f"/media/{self.run_id}/00_audio.mp3"
        self.assertEqual(self.client.get(url).status_code, 200)
        part = self.client.get(url, headers={"Range": "bytes=3-10"})
        self.assertEqual(part.status_code, 206)
        self.assertEqual(part.content, self.audio_bytes[3:11])

    def test_text_run_exposes_kind_tags_and_null_timings(self):
        """generalized-text-input tasks 4.2/4.3: text runs are served with
        kind/tags and timestamp-less turns."""
        text_run = self.runs_root / "20990101_000001_text"
        text_run.mkdir()
        (text_run / "triage.json").write_text(
            json.dumps({"kind": "text", "tags": ["input:text", "format:srt"]})
        )
        (text_run / "02_cleaned_turns.json").write_text(
            json.dumps(
                [
                    {
                        "index": 0,
                        "start_seconds": None,
                        "end_seconds": None,
                        "speaker": "Alice",
                        "text": "hi",
                    }
                ]
            )
        )
        entry = next(
            r for r in self.client.get("/api/runs").json()["runs"]
            if r["id"] == text_run.name
        )
        self.assertEqual(entry["kind"], "text")
        self.assertEqual(entry["tags"], ["input:text", "format:srt"])
        body = self.client.get(f"/api/runs/{text_run.name}/turns").json()
        self.assertEqual(body["kind"], "text")
        self.assertEqual(body["tags"], ["input:text", "format:srt"])
        self.assertIsNone(body["turns"][0]["start_seconds"])

    def test_audio_run_without_triage_reports_null_kind(self):
        entry = next(
            r for r in self.client.get("/api/runs").json()["runs"]
            if r["id"] == self.run_id
        )
        self.assertIsNone(entry["kind"])
        self.assertEqual(entry["tags"], [])

    def test_audio_artifact_globs_beyond_mp3(self):
        """Change add-frontend-launch-status-ux: local runs copy the input
        with its own extension; the artifact is discovered by glob."""
        wav_run = self.runs_root / "20990101_000002_wav"
        wav_run.mkdir()
        (wav_run / "00_audio.wav").write_bytes(b"RIFFx")
        entry = next(
            r for r in self.client.get("/api/runs").json()["runs"]
            if r["id"] == wav_run.name
        )
        self.assertTrue(entry["has_audio"])
        self.assertEqual(entry["audio_file"], "00_audio.wav")

    def test_text_run_has_no_audio_artifact(self):
        text_run = self.runs_root / "20990101_000003_notext"
        text_run.mkdir()
        (text_run / "02_cleaned_turns.json").write_text(json.dumps([]))
        entry = next(
            r for r in self.client.get("/api/runs").json()["runs"]
            if r["id"] == text_run.name
        )
        self.assertFalse(entry["has_audio"])
        self.assertIsNone(entry["audio_file"])
        body = self.client.get(f"/api/runs/{text_run.name}/turns").json()
        self.assertIsNone(body["audio_file"])

    def test_turns_report_audio_file(self):
        (self.run_dir / "02_cleaned_turns.json").write_text(json.dumps([]))
        body = self.client.get(f"/api/runs/{self.run_id}/turns").json()
        self.assertEqual(body["audio_file"], "00_audio.mp3")


@unittest.skipUnless(FASTAPI_AVAILABLE, "frontend extra not installed")
class LaunchStatusTest(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(server.app)
        self._tmp = tempfile.TemporaryDirectory()
        self.runs_root = Path(self._tmp.name) / "runs"
        self.runs_root.mkdir()
        self._patches = [
            mock.patch.object(server, "RUNS_DIR", self.runs_root),
        ]
        ok = Path(self._tmp.name) / "stub_ok.py"
        ok.write_text(STUB_OK)
        fail = Path(self._tmp.name) / "stub_fail.py"
        fail.write_text(STUB_FAIL)
        self._patches.append(
            mock.patch.object(server, "CLI_ENTRY", [sys.executable, str(ok), str(self.runs_root)])
        )
        self.fail_entry = [sys.executable, str(fail)]
        for patch in self._patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self._tmp.cleanup)

    def test_launch_completes_and_discovers_run(self):
        resp = self.client.post("/api/runs", json={"input": "x.wav"})
        self.assertEqual(resp.status_code, 202)
        body = wait_status(
            self.client, lambda b: not b["active"] and b["exit_code"] is not None
        )
        self.assertEqual(body["exit_code"], 0)
        self.assertEqual(body["run_dir"], "stub_run")
        self.assertTrue(body["summary_present"])
        self.assertTrue(any("Saved artifacts" in line for line in body["output"]))

    def test_concurrent_launch_rejected(self):
        self.client.post("/api/runs", json={"input": "x.wav"})
        resp = self.client.post("/api/runs", json={"input": "y.wav"})
        self.assertEqual(resp.status_code, 409)
        wait_status(self.client, lambda b: not b["active"])

    def test_failed_run_reported(self):
        with mock.patch.object(server, "CLI_ENTRY", self.fail_entry):
            self.client.post("/api/runs", json={"input": "x.wav"})
            body = wait_status(
                self.client, lambda b: not b["active"] and b["exit_code"] is not None
            )
        self.assertEqual(body["exit_code"], 3)
        self.assertFalse(body["summary_present"])

    def test_text_launch_passes_input_to_cli_argv(self):
        """generalized-text-input task 4.1: a text input is handed to the
        CLI exactly like any other batch input."""
        resp = self.client.post("/api/runs", json={"input": "notes.srt"})
        self.assertEqual(resp.status_code, 202)
        command = resp.json()["command"]
        self.assertIn("notes.srt", command)
        wait_status(self.client, lambda b: not b["active"] and b["exit_code"] is not None)

    def test_argv_batch_mode_includes_only_relevant_flags(self):
        """rationalize-modes-and-target-language task 4.1: argv built from
        the mode table — batch gets input, language, roster, target language."""
        resp = self.client.post(
            "/api/runs",
            json={
                "mode": "batch",
                "input": "x.wav",
                "language": "it",
                "roster": "r.json",
                "target_language": "it",
            },
        )
        self.assertEqual(resp.status_code, 202)
        command = resp.json()["command"]
        self.assertEqual(command[command.index("--mode") + 1], "batch")
        self.assertIn("x.wav", command)
        self.assertEqual(command[command.index("--language") + 1], "it")
        self.assertEqual(command[command.index("--roster") + 1], "r.json")
        self.assertEqual(command[command.index("--target-language") + 1], "it")
        self.assertNotIn("--output", command)
        wait_status(self.client, lambda b: not b["active"] and b["exit_code"] is not None)

    def test_argv_stream_mode_omits_input_and_inapplicable_flags(self):
        resp = self.client.post("/api/runs", json={"mode": "stream", "language": "it"})
        self.assertEqual(resp.status_code, 202)
        command = resp.json()["command"]
        self.assertEqual(command[command.index("--mode") + 1], "stream")
        self.assertEqual(command[command.index("--language") + 1], "it")
        self.assertNotIn("--roster", command)
        self.assertNotIn("--target-language", command)
        self.assertNotIn("--output", command)
        wait_status(self.client, lambda b: not b["active"] and b["exit_code"] is not None)

    def test_argv_download_mode(self):
        url = "https://example.com/watch?v=1"
        resp = self.client.post(
            "/api/runs",
            json={"mode": "download", "input": url, "output": "/tmp/x.mp3"},
        )
        self.assertEqual(resp.status_code, 202)
        command = resp.json()["command"]
        self.assertEqual(command[command.index("--mode") + 1], "download")
        self.assertIn(url, command)
        self.assertEqual(command[command.index("--output") + 1], "/tmp/x.mp3")
        self.assertNotIn("--language", command)
        self.assertNotIn("--roster", command)
        self.assertNotIn("--target-language", command)
        wait_status(self.client, lambda b: not b["active"] and b["exit_code"] is not None)

    def test_stream_with_input_rejected(self):
        resp = self.client.post("/api/runs", json={"mode": "stream", "input": "x.wav"})
        self.assertEqual(resp.status_code, 400)

    def test_batch_without_input_rejected(self):
        resp = self.client.post("/api/runs", json={"mode": "batch"})
        self.assertEqual(resp.status_code, 400)

    def test_diarization_flag_in_batch_argv(self):
        resp = self.client.post(
            "/api/runs", json={"input": "x.wav", "diarization": "off"}
        )
        self.assertEqual(resp.status_code, 202)
        command = resp.json()["command"]
        self.assertEqual(command[command.index("--diarization") + 1], "off")
        wait_status(self.client, lambda b: not b["active"] and b["exit_code"] is not None)

    def test_diarization_rejected_in_stream_and_download(self):
        self.assertEqual(
            self.client.post(
                "/api/runs", json={"mode": "stream", "diarization": "on"}
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                "/api/runs",
                json={"mode": "download", "input": "https://x.test/v", "diarization": "on"},
            ).status_code,
            400,
        )

    def test_status_reports_parameters_command_triage_and_progress(self):
        """Change add-frontend-launch-status-ux: the status payload carries
        the launch facts and the run-directory signals."""
        resp = self.client.post(
            "/api/runs", json={"input": "x.wav", "language": "it"}
        )
        self.assertEqual(resp.status_code, 202)
        wait_status(self.client, lambda b: not b["active"] and b["exit_code"] is not None)
        # The stub run directory now carries triage and progress records.
        stub_run = self.runs_root / "stub_run"
        (stub_run / "triage.json").write_text(
            json.dumps({"kind": "media", "tags": ["input:media", "source:file"]})
        )
        (stub_run / "progress.json").write_text(
            json.dumps(
                {"steps": [{"name": "stt", "state": "done", "seconds": 1.5}]}
            )
        )
        body = self.client.get("/api/status").json()
        self.assertEqual(body["parameters"]["input"], "x.wav")
        self.assertIn("--language", body["command"])
        self.assertEqual(body["triage"]["kind"], "media")
        self.assertEqual(body["progress"]["steps"][0]["name"], "stt")

    def test_status_omits_missing_triage_and_progress(self):
        self.client.post("/api/runs", json={"input": "x.wav"})
        wait_status(self.client, lambda b: not b["active"] and b["exit_code"] is not None)
        body = self.client.get("/api/status").json()
        self.assertIsNone(body["triage"])
        self.assertIsNone(body["progress"])


@unittest.skipUnless(FASTAPI_AVAILABLE, "frontend extra not installed")
class EnvApiTest(unittest.TestCase):
    """GET /api/env (change add-frontend-launch-status-ux): availability
    probes run as subprocesses and are cached per server lifetime."""

    def setUp(self):
        self.client = TestClient(server.app)
        self._saved = dict(server._ENV_CACHE)
        server._ENV_CACHE.clear()

        def restore():
            server._ENV_CACHE.clear()
            server._ENV_CACHE.update(self._saved)

        self.addCleanup(restore)

    def test_env_reports_probe_results(self):
        results = {"import tinyasr": True, "import torch, pyannote.audio": False}
        with mock.patch.object(
            server, "_probe_import", side_effect=lambda code: results[code]
        ) as probe:
            body = self.client.get("/api/env").json()
        self.assertEqual(body, {"tinyasr": True, "diarization": False})
        self.assertEqual(probe.call_count, 2)
        # Cached: a second call does not re-probe.
        body = self.client.get("/api/env").json()
        self.assertEqual(probe.call_count, 2)

    def test_probe_failure_reads_as_unavailable(self):
        with mock.patch.object(server, "_probe_import", return_value=False):
            body = self.client.get("/api/env").json()
        self.assertEqual(body, {"tinyasr": False, "diarization": False})


@unittest.skipUnless(FASTAPI_AVAILABLE, "frontend extra not installed")
class CorrectApiTest(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(server.app)
        self._tmp = tempfile.TemporaryDirectory()
        self.runs_root = Path(self._tmp.name) / "runs"
        self.runs_root.mkdir()
        patch = mock.patch.object(server, "RUNS_DIR", self.runs_root)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self._tmp.cleanup)

        self.run_id = "20990101_000001_correct"
        self.run_dir = self.runs_root / self.run_id
        self.run_dir.mkdir()
        raw = [
            {"index": 0, "start_seconds": 0.0, "end_seconds": 1.0,
             "speaker": "SPEAKER_0", "text": "one"},
            {"index": 1, "start_seconds": 1.0, "end_seconds": 2.0,
             "speaker": "SPEAKER_1", "text": "two"},
        ]
        (self.run_dir / "01_raw_turns.jsonl").write_text(
            "\n".join(json.dumps(t) for t in raw) + "\n"
        )
        (self.run_dir / "02_cleaned_turns.json").write_text(json.dumps(raw))

    def test_correct_run_merges_speakers(self):
        resp = self.client.post(
            f"/api/runs/{self.run_id}/correct", json={"merges": ["SPEAKER_0=SPEAKER_1"]}
        )
        self.assertEqual(resp.status_code, 200)
        overrides = json.loads((self.run_dir / "speaker_overrides.json").read_text())
        self.assertEqual(overrides, {"SPEAKER_0": "SPEAKER_1"})
        cleaned = json.loads((self.run_dir / "02_cleaned_turns.json").read_text())
        self.assertEqual({t["speaker"] for t in cleaned}, {"SPEAKER_1"})

    def test_correct_run_invalid_merge_returns_error(self):
        resp = self.client.post(
            f"/api/runs/{self.run_id}/correct", json={"merges": ["SPEAKER_1=SPEAKER_1"]}
        )
        self.assertEqual(resp.status_code, 422)
        self.assertFalse((self.run_dir / "speaker_overrides.json").exists())


@unittest.skipUnless(FASTAPI_AVAILABLE, "frontend extra not installed")
class ManualTextEditApiTest(unittest.TestCase):
    """add-manual-text-editing tasks 2.1-2.3: the server proxies the CLI's
    --correct-run --edit-turn pair, prefers the manual-cleaned view, and
    exposes the run artifacts the change popup diffs."""

    def setUp(self):
        self.client = TestClient(server.app)
        self._tmp = tempfile.TemporaryDirectory()
        self.runs_root = Path(self._tmp.name) / "runs"
        self.runs_root.mkdir()
        patch = mock.patch.object(server, "RUNS_DIR", self.runs_root)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self._tmp.cleanup)

        self.run_id = "20990101_000002_edit"
        self.run_dir = self.runs_root / self.run_id
        self.run_dir.mkdir()
        self.raw = [
            {"index": 0, "start_seconds": 0.0, "end_seconds": 1.0,
             "speaker": "SPEAKER_0", "text": "raw one"},
            {"index": 1, "start_seconds": 1.0, "end_seconds": 2.0,
             "speaker": "SPEAKER_1", "text": "raw two"},
        ]
        self.cleaned = [
            {**t, "text": t["text"].replace("raw", "clean")} for t in self.raw
        ]
        (self.run_dir / "01_raw_turns.jsonl").write_text(
            "\n".join(json.dumps(t) for t in self.raw) + "\n"
        )
        (self.run_dir / "02_cleaned_turns.json").write_text(json.dumps(self.cleaned))

    def test_correct_run_records_text_edit_via_cli(self):
        resp = self.client.post(
            f"/api/runs/{self.run_id}/correct", json={"edits": ["1=edited two"]}
        )
        self.assertEqual(resp.status_code, 200)
        edits = json.loads((self.run_dir / "text_edits.json").read_text())
        self.assertEqual(edits, {"1": "edited two"})
        view = json.loads((self.run_dir / "03_manual_cleaned_turns.json").read_text())
        self.assertEqual([t["text"] for t in view], ["clean one", "edited two"])
        # Evidence untouched; transcript reload reflects the edit.
        cleaned = json.loads((self.run_dir / "02_cleaned_turns.json").read_text())
        self.assertEqual([t["text"] for t in cleaned], ["clean one", "clean two"])
        body = self.client.get(f"/api/runs/{self.run_id}/turns").json()
        self.assertEqual(body["source"], "manual-cleaned")
        self.assertEqual([t["text"] for t in body["turns"]], ["clean one", "edited two"])

    def test_correct_run_out_of_range_edit_returns_error(self):
        resp = self.client.post(
            f"/api/runs/{self.run_id}/correct", json={"edits": ["5=x"]}
        )
        self.assertEqual(resp.status_code, 422)
        self.assertFalse((self.run_dir / "text_edits.json").exists())
        self.assertFalse((self.run_dir / "03_manual_cleaned_turns.json").exists())

    def test_correct_run_empty_payload_rejected(self):
        resp = self.client.post(f"/api/runs/{self.run_id}/correct", json={})
        self.assertEqual(resp.status_code, 400)

    def test_turns_prefer_manual_cleaned_view(self):
        (self.run_dir / "03_manual_cleaned_turns.json").write_text(
            json.dumps([{**t, "text": "manual"} for t in self.cleaned])
        )
        body = self.client.get(f"/api/runs/{self.run_id}/turns").json()
        self.assertEqual(body["source"], "manual-cleaned")
        self.assertEqual(body["turns"][0]["text"], "manual")

    def test_turns_fall_back_to_cleaned_without_manual_view(self):
        body = self.client.get(f"/api/runs/{self.run_id}/turns").json()
        self.assertEqual(body["source"], "cleaned")
        self.assertIsNone(body["manual_cleaned_turns"])

    def test_turns_expose_artifact_lists_for_popup(self):
        body = self.client.get(f"/api/runs/{self.run_id}/turns").json()
        self.assertEqual([t["text"] for t in body["raw_turns"]], ["raw one", "raw two"])
        self.assertEqual(
            [t["text"] for t in body["cleaned_turns"]], ["clean one", "clean two"]
        )
        self.assertIsNone(body["manual_cleaned_turns"])


@unittest.skipUnless(FASTAPI_AVAILABLE, "frontend extra not installed")
class SttEngineArgvTest(unittest.TestCase):
    """--stt-engine argv construction and mode guards (add-stt-engine-selection)."""

    def test_batch_appends_stt_engine(self):
        cmd = server._build_cmd(
            server.LaunchRequest(mode="batch", input="x.wav", stt_engine="tinyasr")
        )
        self.assertIn("--stt-engine", cmd)
        self.assertEqual(cmd[cmd.index("--stt-engine") + 1], "tinyasr")

    def test_batch_without_engine_omits_flag(self):
        cmd = server._build_cmd(server.LaunchRequest(mode="batch", input="x.wav"))
        self.assertNotIn("--stt-engine", cmd)

    def test_stream_rejects_stt_engine(self):
        with self.assertRaises(server.HTTPException) as ctx:
            server._build_cmd(
                server.LaunchRequest(mode="stream", stt_engine="tinyasr")
            )
        self.assertEqual(ctx.exception.status_code, 400)

    def test_download_rejects_stt_engine(self):
        with self.assertRaises(server.HTTPException) as ctx:
            server._build_cmd(
                server.LaunchRequest(
                    mode="download", input="https://x/y.mp3", stt_engine="tinyasr"
                )
            )
        self.assertEqual(ctx.exception.status_code, 400)


if __name__ == "__main__":
    unittest.main()
