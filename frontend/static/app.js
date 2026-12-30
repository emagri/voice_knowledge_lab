"use strict";

const $ = (id) => document.getElementById(id);

// run id -> source URL, for runs launched from a URL in this session
const sessionSourceUrls = new Map();
let statusTimer = null;
let activeTurnEls = [];

function fmtTime(seconds) {
  const s = Math.max(0, Math.floor(seconds));
  const m = Math.floor(s / 60);
  return `${m}:${String(s % 60).padStart(2, "0")}`;
}

async function api(path, options) {
  const resp = await fetch(path, options);
  const body = await resp.json().catch(() => ({}));
  if (!resp.ok) throw new Error(body.detail || `HTTP ${resp.status}`);
  return body;
}

// ---------------------------------------------------------------------------
// Health
// ---------------------------------------------------------------------------

async function checkHealth() {
  try {
    await api("/api/health");
    $("health").textContent = "server ok";
  } catch {
    $("health").textContent = "server unreachable";
  }
}

// ---------------------------------------------------------------------------
// Tabs
// ---------------------------------------------------------------------------

function showTab(name) {
  document.querySelectorAll(".tab").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === name);
  });
  document.querySelectorAll(".tab-panel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === `tab-${name}`);
  });
}

document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => showTab(btn.dataset.tab));
});

// ---------------------------------------------------------------------------
// Launch + status
// ---------------------------------------------------------------------------

// Per-mode control visibility (change rationalize-modes-and-target-language):
// each mode shows exactly the controls it uses; hidden controls are never
// sent to the server.
const MODE_CONTROLS = {
  batch: { input: true, language: true, roster: true, target_language: true, stt_engine: true, diarization: true, output: false },
  stream: { input: false, language: true, roster: false, target_language: false, stt_engine: false, diarization: false, output: false },
  download: { input: true, language: false, roster: false, target_language: false, stt_engine: false, diarization: false, output: true },
};

function applyModeVisibility() {
  const visible = MODE_CONTROLS[$("launch-mode").value];
  $("ctl-input").hidden = !visible.input;
  $("launch-input").required = visible.input;
  $("ctl-language").hidden = !visible.language;
  $("ctl-roster").hidden = !visible.roster;
  $("ctl-target-language").hidden = !visible.target_language;
  $("ctl-stt-engine").hidden = !visible.stt_engine;
  $("ctl-diarization").hidden = !visible.diarization;
  $("ctl-output").hidden = !visible.output;
}

// Availability-driven launch defaults (change add-frontend-launch-status-ux):
// TinyASR and diarization default to On/selected when their optional extra
// is importable in the server environment; otherwise the control is locked
// to the fallback (faster-whisper / Off).
async function applyEnvDefaults() {
  let env;
  try {
    env = await api("/api/env");
  } catch {
    return; // server unreachable: keep the static defaults
  }
  const engine = $("launch-stt-engine");
  engine.value = env.tinyasr ? "tinyasr" : "faster-whisper";
  engine.disabled = !env.tinyasr;
  const diarization = $("launch-diarization");
  diarization.value = env.diarization ? "on" : "off";
  diarization.disabled = !env.diarization;
}

$("launch-mode").addEventListener("change", applyModeVisibility);
applyModeVisibility();

$("launch-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  $("launch-error").hidden = true;
  const mode = $("launch-mode").value;
  const visible = MODE_CONTROLS[mode];
  const payload = {
    mode,
    input: visible.input ? $("launch-input").value.trim() || null : null,
    language: visible.language ? $("launch-language").value.trim() || null : null,
    roster: visible.roster ? $("launch-roster").value.trim() || null : null,
    target_language: visible.target_language ? $("launch-target-language").value : null,
    stt_engine: visible.stt_engine ? $("launch-stt-engine").value : null,
    diarization: visible.diarization ? $("launch-diarization").value : null,
    output: visible.output ? $("launch-output").value.trim() || null : null,
  };
  try {
    await api("/api/runs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    startStatusPolling();
  } catch (err) {
    $("launch-error").textContent = err.message;
    $("launch-error").hidden = false;
  }
});

let launchStartedAt = null;
let lastElapsedMs = 0;

function startStatusPolling() {
  if (statusTimer) clearInterval(statusTimer);
  $("status-section").hidden = false;
  launchStartedAt = Date.now();
  lastElapsedMs = 0;
  statusTimer = setInterval(pollStatus, 1000);
  pollStatus();
}

// Status panel rendering (change add-frontend-launch-status-ux): parameters,
// CLI command, triage decision, per-step progress with durations, and the
// stdout tail. Degrades gracefully when a field is absent (old runs).
function renderFact(id, text) {
  const el = $(id);
  el.hidden = !text;
  el.textContent = text || "";
}

function renderStatusFacts(body) {
  const params = body.parameters || {};
  const paramText = Object.entries(params)
    .map(([key, value]) => `${key}: ${value}`)
    .join("  |  ");
  renderFact("status-params", paramText ? `Parameters: ${paramText}` : "");
  renderFact(
    "status-command",
    body.command ? `Command: ${body.command.join(" ")}` : ""
  );
  const triage = body.triage;
  renderFact(
    "status-triage",
    triage
      ? `Triage: ${triage.kind} [${(triage.tags || []).join(", ")}]`
      : ""
  );
}

function renderProgress(body) {
  const wrap = $("status-progress");
  const steps = body.progress && body.progress.steps;
  if (!steps || !steps.length) {
    wrap.hidden = true;
    wrap.textContent = "";
    return;
  }
  wrap.hidden = false;
  wrap.textContent = "";
  for (const step of steps) {
    const line = document.createElement("div");
    let text = `${step.name}: ${step.state}`;
    if (step.seconds != null) text += ` (${fmtTime(step.seconds)})`;
    line.textContent = text;
    wrap.appendChild(line);
  }
  const total = document.createElement("div");
  total.className = "status-total";
  if (body.active) {
    lastElapsedMs = Date.now() - (launchStartedAt || Date.now());
    total.textContent = `Total: ${fmtTime(lastElapsedMs / 1000)}`;
  } else {
    total.textContent = `Total: ${fmtTime(lastElapsedMs / 1000)}`;
  }
  wrap.appendChild(total);
}

async function pollStatus() {
  let body;
  try {
    body = await api("/api/status");
  } catch {
    return;
  }
  if (!body.active && body.run_dir && body.source_url) {
    sessionSourceUrls.set(body.run_dir, body.source_url);
  }
  renderStatusFacts(body);
  renderProgress(body);
  if (body.active) {
    $("status-output").textContent =
      (body.output || []).join("\n") + (body.run_dir ? `\n[run: ${body.run_dir}]` : "");
    $("status-output").scrollTop = $("status-output").scrollHeight;
    return;
  }
  const done = body.exit_code === 0;
  $("status-output").textContent =
    (body.output || []).join("\n") +
    `\n\n[run ${done ? "completed" : "failed"}: ${body.run_dir || "?"} (exit ${body.exit_code})]`;
  clearInterval(statusTimer);
  statusTimer = null;
  loadRuns();
}

// ---------------------------------------------------------------------------
// Run list
// ---------------------------------------------------------------------------

async function loadRuns() {
  const { runs } = await api("/api/runs");
  const list = $("runs-list");
  list.textContent = "";
  for (const run of runs) {
    const li = document.createElement("li");
    const btn = document.createElement("button");
    btn.textContent = run.id;
    const flags = document.createElement("span");
    flags.className = "flags";
    flags.textContent = [
      run.has_summary ? "summary" : null,
      run.has_audio ? "audio" : null,
      ...(run.tags || []),
    ]
      .filter(Boolean)
      .join(", ");
    btn.appendChild(flags);
    btn.addEventListener("click", () => openInspector(run.id));
    li.appendChild(btn);
    list.appendChild(li);
  }
}

// ---------------------------------------------------------------------------
// Inspector
// ---------------------------------------------------------------------------

let turns = [];
let runArtifacts = { raw: null, cleaned: null, manual: null };

async function openInspector(runId) {
  showTab("inspect");
  $("inspector-empty").hidden = true;
  $("inspector-content").hidden = false;
  const tabLabel = [...document.querySelectorAll(".tab")].find(
    (btn) => btn.dataset.tab === "inspect"
  );
  tabLabel.textContent = `Inspecting ${runId}`;
  $("inspector-run-id").textContent = runId;
  $("merge-error").hidden = true;
  const sourceUrl = sessionSourceUrls.get(runId);
  $("source-link").hidden = !sourceUrl;
  if (sourceUrl) $("source-link").href = sourceUrl;

  let body;
  try {
    body = await api(`/api/runs/${encodeURIComponent(runId)}/turns`);
  } catch (err) {
    $("transcript-panel").textContent = err.message;
    return;
  }
  turns = body.turns || [];
  runArtifacts = {
    raw: body.raw_turns || null,
    cleaned: body.cleaned_turns || null,
    manual: body.manual_cleaned_turns || null,
  };
  $("turns-source-label").textContent = `(source: ${body.source})`;
  $("triage-tags").textContent = (body.tags || []).join(", ");
  // Text runs have no audio clock: no media panel, no timestamps, no seek.
  const isText = body.kind === "text" || !body.audio_file;
  $("media-panel").hidden = isText;
  if (!isText) {
    // The run's audio artifact: 00_audio.mp3 for URL runs, the copied
    // input for local media runs (change add-frontend-launch-status-ux).
    $("media-player").src = `/media/${encodeURIComponent(runId)}/${encodeURIComponent(body.audio_file)}`;
  }
  renderTranscript();
  renderMergeOptions();
}

function renderTranscript() {
  const panel = $("transcript-panel");
  panel.textContent = "";
  activeTurnEls = [];
  turns.forEach((turn, i) => {
    const div = document.createElement("div");
    div.className = "turn";
    const meta = document.createElement("div");
    meta.className = "meta";
    if (turn.start_seconds == null || turn.end_seconds == null) {
      meta.textContent = turn.speaker; // text-derived turn: no timestamps
    } else {
      meta.textContent = `${fmtTime(turn.start_seconds)}-${fmtTime(turn.end_seconds)}  ${turn.speaker}`;
    }
    // Per-turn controls: inline text edit + change popup. stopPropagation
    // keeps them from triggering the turn's media seek.
    const controls = document.createElement("span");
    controls.className = "turn-controls";
    const editBtn = document.createElement("button");
    editBtn.type = "button";
    editBtn.className = "turn-btn";
    editBtn.textContent = "edit";
    editBtn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      startTurnEdit(div, text, turn);
    });
    const changesBtn = document.createElement("button");
    changesBtn.type = "button";
    changesBtn.className = "turn-btn";
    changesBtn.textContent = "changes";
    changesBtn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      openChangesPopup(i);
    });
    controls.appendChild(editBtn);
    controls.appendChild(changesBtn);
    meta.appendChild(controls);
    const text = document.createElement("div");
    text.textContent = turn.text;
    div.appendChild(meta);
    div.appendChild(text);
    if (turn.start_seconds != null) {
      div.addEventListener("click", () => {
        followPausedUntil = 0; // an explicit click resumes auto-follow
        const player = $("media-player");
        player.currentTime = turn.start_seconds;
        player.play();
      });
    }
    panel.appendChild(div);
    activeTurnEls.push(div);
  });
}

// ---------------------------------------------------------------------------
// Inline per-turn text editing (manual clean)
// ---------------------------------------------------------------------------

function startTurnEdit(turnEl, textEl, turn) {
  // Only one editor at a time; cancel any previous inline form.
  const existing = turnEl.querySelector(".turn-edit");
  if (existing) existing.remove();
  const form = document.createElement("div");
  form.className = "turn-edit";
  const area = document.createElement("textarea");
  area.value = turn.text;
  area.rows = 3;
  const actions = document.createElement("div");
  actions.className = "turn-edit-actions";
  const saveBtn = document.createElement("button");
  saveBtn.type = "button";
  saveBtn.className = "primary";
  saveBtn.textContent = "Save";
  const cancelBtn = document.createElement("button");
  cancelBtn.type = "button";
  cancelBtn.textContent = "Cancel";
  const err = document.createElement("div");
  err.className = "error";
  err.hidden = true;
  const finish = () => {
    form.remove();
    renderTranscript();
  };
  cancelBtn.addEventListener("click", finish);
  saveBtn.addEventListener("click", async () => {
    const newText = area.value.trim();
    if (!newText) {
      err.textContent = "Turn text must not be empty.";
      err.hidden = false;
      return;
    }
    if (newText === turn.text.trim()) {
      finish();
      return;
    }
    saveBtn.disabled = true;
    const runId = $("inspector-run-id").textContent;
    try {
      // CLI contract: the server proxies --correct-run --edit-turn.
      await api(`/api/runs/${encodeURIComponent(runId)}/correct`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ edits: [`${turn.index}=${newText}`] }),
      });
      await openInspector(runId); // transcript reloads with the edit
    } catch (e) {
      err.textContent = e.message;
      err.hidden = false;
      saveBtn.disabled = false;
    }
  });
  actions.appendChild(saveBtn);
  actions.appendChild(cancelBtn);
  form.appendChild(area);
  form.appendChild(actions);
  form.appendChild(err);
  textEl.replaceWith(form);
  area.focus();
}

// ---------------------------------------------------------------------------
// Per-turn change popup (clean vs manual-clean diffs)
// ---------------------------------------------------------------------------

function diffSection(title, before, after, absentNote) {
  const section = document.createElement("div");
  section.className = "diff-section";
  const h = document.createElement("h4");
  h.textContent = title;
  section.appendChild(h);
  const body = document.createElement("div");
  body.className = "diff-body";
  if (after === null) {
    body.textContent = absentNote;
  } else {
    const { ops, changed } = diffTexts(before, after);
    if (!changed) {
      body.textContent = "no changes";
    } else {
      for (const op of ops) {
        const span = document.createElement("span");
        if (op.type === "equal") span.className = "diff-equal";
        else if (op.type === "del") span.className = "diff-del";
        else span.className = "diff-ins";
        span.textContent = op.text + " ";
        body.appendChild(span);
      }
    }
  }
  section.appendChild(body);
  return section;
}

function openChangesPopup(turnPosition) {
  const turn = turns[turnPosition];
  if (!turn) return;
  $("diff-turn-index").textContent = String(turn.index);
  const body = $("diff-modal-body");
  body.textContent = "";
  const rawText = runArtifacts.raw && runArtifacts.raw[turnPosition] != null
    ? runArtifacts.raw[turnPosition].text
    : null;
  const cleanedText = runArtifacts.cleaned && runArtifacts.cleaned[turnPosition] != null
    ? runArtifacts.cleaned[turnPosition].text
    : null;
  const manualText = runArtifacts.manual && runArtifacts.manual[turnPosition] != null
    ? runArtifacts.manual[turnPosition].text
    : null;
  // Clean step: raw vs cleaned (nothing to compare when the run has no
  // cleaned list at all).
  const cleanSection = diffSection(
    "Clean step (raw \u2192 cleaned)",
    rawText,
    cleanedText,
    "no cleaned list for this run"
  );
  cleanSection.classList.add("clean");
  // Manual-clean step: cleaned vs manual-cleaned.
  const manualSection = diffSection(
    "Manual-clean step (cleaned \u2192 manual-cleaned)",
    cleanedText != null ? cleanedText : rawText,
    manualText,
    "the manual-clean step changed nothing"
  );
  manualSection.classList.add("manual");
  body.appendChild(cleanSection);
  body.appendChild(manualSection);
  $("diff-modal").hidden = false;
}

$("diff-modal-close").addEventListener("click", () => {
  $("diff-modal").hidden = true;
});
$("diff-modal-backdrop").addEventListener("click", () => {
  $("diff-modal").hidden = true;
});
document.addEventListener("keydown", (ev) => {
  if (ev.key === "Escape") $("diff-modal").hidden = true;
});

// Auto-follow pauses while the user scrolls the transcript manually, so the
// highlight never fights the scrollbar. It resumes on a turn click or after
// a short idle period.
const FOLLOW_RESUME_MS = 4000;
let followPausedUntil = 0;
let selfScroll = false;

function pauseFollow() {
  followPausedUntil = Date.now() + FOLLOW_RESUME_MS;
}

$("transcript-panel").addEventListener("wheel", pauseFollow, { passive: true });
$("transcript-panel").addEventListener("touchmove", pauseFollow, { passive: true });
$("transcript-panel").addEventListener(
  "scroll",
  () => {
    if (!selfScroll) pauseFollow();
  },
  { passive: true }
);

function scrollToTurn(el) {
  selfScroll = true;
  el.scrollIntoView({ block: "nearest" });
  setTimeout(() => {
    selfScroll = false;
  }, 100);
}

$("media-player").addEventListener("timeupdate", () => {
  const t = $("media-player").currentTime;
  let active = -1;
  for (let i = 0; i < turns.length; i++) {
    if (t >= turns[i].start_seconds && t < turns[i].end_seconds) {
      active = i;
      break;
    }
  }
  activeTurnEls.forEach((el, i) => el.classList.toggle("active", i === active));
  if (active >= 0 && Date.now() > followPausedUntil) scrollToTurn(activeTurnEls[active]);
});

// ---------------------------------------------------------------------------
// Speaker merge
// ---------------------------------------------------------------------------

function renderMergeOptions() {
  const speakers = [...new Set(turns.map((t) => t.speaker))].sort();
  for (const sel of [$("merge-from"), $("merge-to")]) {
    sel.textContent = "";
    for (const sp of speakers) {
      const opt = document.createElement("option");
      opt.value = sp;
      opt.textContent = sp;
      sel.appendChild(opt);
    }
  }
  if (speakers.length > 1) $("merge-to").selectedIndex = 1;
}

$("merge-button").addEventListener("click", async () => {
  $("merge-error").hidden = true;
  const runId = $("inspector-run-id").textContent;
  const from = $("merge-from").value;
  const to = $("merge-to").value;
  if (!from || !to || from === to) {
    $("merge-error").textContent = "Pick two different speakers.";
    $("merge-error").hidden = false;
    return;
  }
  try {
    await api(`/api/runs/${encodeURIComponent(runId)}/correct`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ merges: [`${from}=${to}`] }),
    });
    await openInspector(runId);
  } catch (err) {
    $("merge-error").textContent = err.message;
    $("merge-error").hidden = false;
  }
});

// ---------------------------------------------------------------------------

checkHealth();
applyEnvDefaults();
loadRuns();
