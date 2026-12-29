"use strict";

// Word-level diff (LCS over whitespace tokens) for the per-turn change
// popup. Pure logic, no DOM: app.js consumes it in the browser and the
// manual-check harness loads it directly under node.

function diffTokenize(text) {
  return String(text == null ? "" : text).split(/\s+/).filter(Boolean);
}

// Longest-common-subsequence walk producing ordered ops:
// {type: "equal"|"del"|"ins", text} with same-type runs merged.
function diffTokens(before, after) {
  const n = before.length;
  const m = after.length;
  const dp = Array.from({ length: n + 1 }, () => new Array(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--) {
    for (let j = m - 1; j >= 0; j--) {
      dp[i][j] =
        before[i] === after[j]
          ? dp[i + 1][j + 1] + 1
          : Math.max(dp[i + 1][j], dp[i][j + 1]);
    }
  }
  const ops = [];
  const push = (type, word) => {
    const last = ops[ops.length - 1];
    if (last && last.type === type) last.text += " " + word;
    else ops.push({ type, text: word });
  };
  let i = 0;
  let j = 0;
  while (i < n && j < m) {
    if (before[i] === after[j]) {
      push("equal", before[i]);
      i++;
      j++;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      push("del", before[i]);
      i++;
    } else {
      push("ins", after[j]);
      j++;
    }
  }
  while (i < n) {
    push("del", before[i]);
    i++;
  }
  while (j < m) {
    push("ins", after[j]);
    j++;
  }
  return ops;
}

// Diff two texts at word level; changed=false when the token sequences are
// identical (whitespace-only differences count as unchanged).
function diffTexts(beforeText, afterText) {
  const before = diffTokenize(beforeText);
  const after = diffTokenize(afterText);
  const changed = before.join("\u0000") !== after.join("\u0000");
  return { ops: diffTokens(before, after), changed };
}