"""Local web frontend for voice-knowledge-lab.

Standalone FastAPI server. Couples to the CLI only through subprocess
invocation and the run-directory artifacts (see the frontend-app spec);
never imports the backend package.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RUNS_DIR = PROJECT_ROOT / "data" / "runs"
STATIC_DIR = Path(__file__).resolve().parent / "static"
CLI_ENTRY = [sys.executable, "-m", "voice_knowledge_lab.cli"]

app = FastAPI(title="voice-knowledge-lab frontend")


# --------------------------------------------------------------------------
# Run state (single active run at a time)
# --------------------------------------------------------------------------


@dataclass
class LaunchState:
    process: subprocess.Popen[str] | None = None
    output: deque[str] = field(default_factory=lambda: deque(maxlen=200))
    run_dirs_snapshot: set[str] = field(default_factory=set)
    discovered_run: str | None = None
    started_at: float = 0.0
    finished_at: float | None = None
    exit_code: int | None = None
    source_url: str | None = None
    # Launch facts for the status panel (change add-frontend-launch-status-ux):
    # the parameters the user set and the exact CLI argv invoked.
    parameters: dict | None = None
    command: list[str] | None = None


_state = LaunchState()
_lock = threading.Lock()


def _run_dirs() -> set[str]:
    if not RUNS_DIR.is_dir():
        return set()
    return {p.name for p in RUNS_DIR.iterdir() if p.is_dir()}


def _reader_loop(proc: subprocess.Popen[str]) -> None:
    assert proc.stdout is not None
    for line in proc.stdout:
        with _lock:
            _state.output.append(line.rstrip("\n"))
    proc.stdout.close()
    code = proc.wait()
    with _lock:
        _state.exit_code = code
        _state.finished_at = time.time()


def _discover_run_dir() -> None:
    """Attribute a newly appeared run directory to the active launch."""
    if _state.discovered_run is not None or _state.process is None:
        return
    new_dirs = _run_dirs() - _state.run_dirs_snapshot
    if len(new_dirs) == 1:
        _state.discovered_run = new_dirs.pop()
    elif len(new_dirs) > 1:
        # Ambiguous: pick the most recently created.
        _state.discovered_run = max(
            new_dirs, key=lambda name: (RUNS_DIR / name).stat().st_mtime
        )


# --------------------------------------------------------------------------
# API
# --------------------------------------------------------------------------


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}


class LaunchRequest(BaseModel):
    mode: str = "batch"
    input: str | None = None
    language: str | None = None
    roster: str | None = None
    target_language: str | None = None
    stt_engine: str | None = None
    diarization: str | None = None  # "on" | "off" (batch mode only)
    output: str | None = None


# Per-mode CLI argv construction (change rationalize-modes-and-target-language):
# each mode gets its input and only the options that apply to it.
MODES = ("batch", "stream", "download")


def _build_cmd(req: LaunchRequest) -> list[str]:
    if req.mode not in MODES:
        raise HTTPException(status_code=400, detail=f"Unknown mode: {req.mode}")
    cmd = list(CLI_ENTRY)
    if req.mode == "stream":
        if req.input:
            raise HTTPException(status_code=400, detail="Stream mode takes no input")
        if req.stt_engine:
            raise HTTPException(
                status_code=400,
                detail="Stream mode takes no --stt-engine (streaming stays on faster-whisper)",
            )
        if req.diarization:
            raise HTTPException(
                status_code=400, detail="Stream mode takes no --diarization"
            )
        cmd += ["--mode", "stream"]
        if req.language:
            cmd += ["--language", req.language]
        return cmd
    if not req.input:
        raise HTTPException(status_code=400, detail=f"{req.mode} mode requires an input")
    if req.mode == "download":
        if req.stt_engine:
            raise HTTPException(
                status_code=400, detail="Download mode takes no --stt-engine"
            )
        if req.diarization:
            raise HTTPException(
                status_code=400, detail="Download mode takes no --diarization"
            )
        cmd += ["--mode", "download", req.input]
        if req.output:
            cmd += ["--output", req.output]
        return cmd
    # batch
    cmd += ["--mode", "batch", req.input]
    if req.language:
        cmd += ["--language", req.language]
    if req.roster:
        cmd += ["--roster", req.roster]
    if req.target_language:
        cmd += ["--target-language", req.target_language]
    if req.stt_engine:
        cmd += ["--stt-engine", req.stt_engine]
    if req.diarization:
        cmd += ["--diarization", req.diarization]
    return cmd


@app.post("/api/runs")
def launch_run(req: LaunchRequest) -> JSONResponse:
    with _lock:
        if _state.process is not None and _state.process.poll() is None:
            raise HTTPException(status_code=409, detail="A run is already active")
        RUNS_DIR.mkdir(parents=True, exist_ok=True)
        cmd = _build_cmd(req)
        proc = subprocess.Popen(
            cmd,
            cwd=PROJECT_ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        _state.process = proc
        _state.output.clear()
        _state.run_dirs_snapshot = _run_dirs()
        _state.discovered_run = None
        _state.started_at = time.time()
        _state.finished_at = None
        _state.exit_code = None
        _state.source_url = req.input if req.mode != "stream" else None
        _state.parameters = req.model_dump(exclude_none=True)
        _state.command = cmd
        threading.Thread(target=_reader_loop, args=(proc,), daemon=True).start()
    return JSONResponse({"started": True, "command": cmd}, status_code=202)


@app.get("/api/status")
def status() -> dict:
    with _lock:
        proc = _state.process
        if proc is None:
            return {"active": False}
        _discover_run_dir()
        active = proc.poll() is None
        summary_present = bool(
            _state.discovered_run
            and (RUNS_DIR / _state.discovered_run / "run_summary.json").exists()
        )
        run_dir = (
            RUNS_DIR / _state.discovered_run if _state.discovered_run else None
        )
        return {
            "active": active,
            "exit_code": _state.exit_code if not active else None,
            "run_dir": _state.discovered_run,
            "summary_present": summary_present,
            "output": list(_state.output)[-40:],
            "source_url": _state.source_url,
            # Launch facts and run-directory signals for the status panel
            # (change add-frontend-launch-status-ux); null until available.
            "parameters": _state.parameters,
            "command": _state.command,
            "triage": _read_triage(run_dir) if run_dir else None,
            "progress": _read_progress(run_dir) if run_dir else None,
        }


def _read_triage(run_dir: Path) -> dict | None:
    """Triage record of a run ({kind, tags}), or None when absent."""
    path = run_dir / "triage.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def _read_progress(run_dir: Path) -> dict | None:
    """Step-progress record of a run ({steps: [...]}), or None when absent
    (old runs lack progress.json; unparseable content reads as absent)."""
    path = run_dir / "progress.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


# --------------------------------------------------------------------------
# Environment availability (optional extras)
# --------------------------------------------------------------------------

# Probed once per server lifetime via subprocesses (the frontend never
# imports the backend package): {"tinyasr": bool, "diarization": bool}.
_ENV_CACHE: dict[str, bool] = {}


def _probe_import(code: str) -> bool:
    try:
        proc = subprocess.run(
            [sys.executable, "-c", code], capture_output=True, timeout=60
        )
        return proc.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _availability() -> dict[str, bool]:
    if not _ENV_CACHE:
        _ENV_CACHE["tinyasr"] = _probe_import("import tinyasr")
        _ENV_CACHE["diarization"] = _probe_import("import torch, pyannote.audio")
    return dict(_ENV_CACHE)


@app.get("/api/env")
def env() -> dict:
    return _availability()


def _audio_artifact(run_dir: Path) -> str | None:
    """Name of the run's audio artifact (00_audio.*), or None for text runs."""
    matches = sorted(run_dir.glob("00_audio.*"))
    return matches[0].name if matches else None


@app.get("/api/runs")
def list_runs() -> dict:
    if not RUNS_DIR.is_dir():
        return {"runs": []}
    runs = []
    for path in sorted(RUNS_DIR.iterdir(), key=lambda p: p.name, reverse=True):
        if not path.is_dir():
            continue
        triage = _read_triage(path)
        runs.append(
            {
                "id": path.name,
                "has_summary": (path / "run_summary.json").exists(),
                "has_audio": _audio_artifact(path) is not None,
                "audio_file": _audio_artifact(path),
                "kind": triage["kind"] if triage else None,
                "tags": triage["tags"] if triage else [],
            }
        )
    return {"runs": runs}


def _validate_run_id(run_id: str) -> Path:
    if not run_id or "/" in run_id or run_id.startswith("."):
        raise HTTPException(status_code=400, detail="Invalid run id")
    run_dir = RUNS_DIR / run_id
    if not run_dir.is_dir():
        raise HTTPException(status_code=404, detail="Run not found")
    return run_dir


MANUAL_CLEANED_FILENAME = "03_manual_cleaned_turns.json"


def _read_cleaned_json(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return data
    return data.get("turns", [])


def _load_turns(run_dir: Path) -> tuple[list[dict], str]:
    # The manual-cleaned view wins when present (change
    # add-manual-text-editing): it is the final artifact of the run.
    manual = run_dir / MANUAL_CLEANED_FILENAME
    if manual.exists():
        return _read_cleaned_json(manual), "manual-cleaned"
    cleaned = run_dir / "02_cleaned_turns.json"
    if cleaned.exists():
        return _read_cleaned_json(cleaned), "cleaned"
    raw = run_dir / "01_raw_turns.jsonl"
    if raw.exists():
        turns = [
            json.loads(line)
            for line in raw.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        return turns, "raw"
    raise HTTPException(status_code=404, detail="No turns available for this run")


def _optional_turn_list(run_dir: Path, filename: str) -> list[dict] | None:
    path = run_dir / filename
    if not path.exists():
        return None
    try:
        if filename.endswith(".jsonl"):
            return [
                json.loads(line)
                for line in path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
        return _read_cleaned_json(path)
    except (json.JSONDecodeError, OSError):
        return None


@app.get("/api/runs/{run_id}/turns")
def get_turns(run_id: str) -> dict:
    run_dir = _validate_run_id(run_id)
    turns, source = _load_turns(run_dir)
    triage = _read_triage(run_dir)
    return {
        "run_id": run_id,
        "source": source,
        "kind": triage["kind"] if triage else None,
        "tags": triage["tags"] if triage else [],
        "audio_file": _audio_artifact(run_dir),
        "turns": turns,
        # Run artifacts for the per-turn change popup (word-level diffs are
        # computed client-side); None when the artifact is absent.
        "raw_turns": _optional_turn_list(run_dir, "01_raw_turns.jsonl"),
        "cleaned_turns": _optional_turn_list(run_dir, "02_cleaned_turns.json"),
        "manual_cleaned_turns": _optional_turn_list(run_dir, MANUAL_CLEANED_FILENAME),
    }


class CorrectRequest(BaseModel):
    merges: list[str] = []
    edits: list[str] = []


@app.post("/api/runs/{run_id}/correct")
def correct_run(run_id: str, req: CorrectRequest) -> dict:
    run_dir = _validate_run_id(run_id)
    if not req.merges and not req.edits:
        raise HTTPException(
            status_code=400, detail="At least one merge or edit is required"
        )
    cmd = list(CLI_ENTRY) + ["--correct-run", str(run_dir)]
    for pair in req.merges:
        cmd += ["--merge", pair]
    for item in req.edits:
        cmd += ["--edit-turn", item]
    proc = subprocess.run(cmd, cwd=PROJECT_ROOT, capture_output=True, text=True)
    if proc.returncode != 0:
        raise HTTPException(status_code=422, detail=proc.stderr.strip() or proc.stdout.strip())
    return {"ok": True, "output": proc.stdout.strip()}


# --------------------------------------------------------------------------
# Static UI and media
# --------------------------------------------------------------------------

app.mount("/media", StaticFiles(directory=RUNS_DIR), name="media")
app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")


def main() -> None:
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8321)


if __name__ == "__main__":
    main()
