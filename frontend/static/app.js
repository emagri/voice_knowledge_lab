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
  batch: { input: true, language: true, roster: true, target_language: true, stt_engine: true, output: false },
  stream: { input: false, language: true, roster: false, target_language: false, stt_engine: false, output: false },
  download: { input: true, language: false, roster: false, target_language: false, stt_engine: false, output: true },
};

function applyModeVisibility() {
  const visible = MODE_CONTROLS[$("launch-mode").value];
  $("ctl-input").hidden = !visible.input;
  $("launch-input").required = visible.input;
  $("ctl-language").hidden = !visible.language;
  $("ctl-roster").hidden = !visible.roster;
  $("ctl-target-language").hidden = !visible.target_language;
  $("ctl-stt-engine").hidden = !visible.stt_engine;
  $("ctl-output").hidden = !visible.output;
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

function startStatusPolling() {
  if (statusTimer) clearInterval(statusTimer);
  $("status-section").hidden = false;
  statusTimer = setInterval(pollStatus, 1000);
  pollStatus();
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
  $("turns-source-label").textContent = `(source: ${body.source})`;
  $("triage-tags").textContent = (body.tags || []).join(", ");
  // Text runs have no audio clock: no media panel, no timestamps, no seek.
  const isText = body.kind === "text";
  $("media-panel").hidden = isText;
  if (!isText) {
    $("media-player").src = `/media/${encodeURIComponent(runId)}/00_audio.mp3`;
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
loadRuns();
