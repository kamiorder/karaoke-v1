import {
  api,
  escapeHtml,
  activeLyricIndex,
  renderOverlay,
  bindSeekTimeline,
  lyricSkipTarget,
  applyCues,
  voicePalette,
} from "./common.js";

const state = {
  videos: [],
  lyrics: [],
  tracks: [],
  selectedVideoId: null,
  selectedLyricsId: null,
  selectedTrackId: null,
  previewLines: [],
  offset: 0,
  pollTimer: null,
  playerCtl: null,
  userPreviewTrackId: null,
  userPreviewLines: [],
  userPreviewOffset: 0,
  /** YouTube search hits for step 1 pick-list */
  searchResults: [],
  /** Genius search hits for step 2 pick-list */
  geniusResults: [],
  // Delete-mode multi-select (steps 1, 2, 3)
  videoDeleteMode: false,
  videoDeleteChecked: new Set(),
  lyricsDeleteMode: false,
  lyricsDeleteChecked: new Set(),
  deleteMode: false, // tracks
  deleteChecked: new Set(),
  /** "combined" = single LRC textarea; "split" = time | text rows */
  libraryLyricsEditMode: "combined",
  trackLyricsEditMode: "combined",
  alignTimer: null,
  whisper: null,
  existingLines: [],
  proposedLines: [],
  lyricsSource: "existing",
  alignJobId: null,
};

/** Editor configs for library (step 2) and track (step 3) panels */
const LYRICS_EDITORS = {
  library: {
    modeKey: "libraryLyricsEditMode",
    combinedId: "libraryLyricsEditCombined",
    splitId: "libraryLyricsEditSplit",
    textareaId: "editText",
    rowsId: "librarySplitLyricsRows",
    modeBtnId: "btnLibraryLyricsEditMode",
  },
  track: {
    modeKey: "trackLyricsEditMode",
    combinedId: "lyricsEditCombined",
    splitId: "lyricsEditSplit",
    textareaId: "trackEditText",
    rowsId: "splitLyricsRows",
    modeBtnId: "btnLyricsEditMode",
  },
};

const $ = (id) => document.getElementById(id);

// --- Delete-mode helpers (shared by videos, lyrics, tracks) ---
function syncListDeleteModeUi({
  modeKey,
  checkedKey,
  modeBtnId,
  removeBtnId,
  listId,
  singular,
  plural,
}) {
  const mode = state[modeKey];
  const checked = state[checkedKey];
  const btn = $(modeBtnId);
  const removeBtn = $(removeBtnId);
  const ul = $(listId);
  if (btn) {
    btn.textContent = mode ? "Delete mode: On" : "Delete mode: Off";
    btn.classList.toggle("is-on", mode);
    btn.setAttribute("aria-pressed", mode ? "true" : "false");
  }
  if (ul) ul.classList.toggle("delete-mode", mode);
  if (removeBtn) {
    const n = checked.size;
    removeBtn.disabled = !mode || n === 0;
    removeBtn.textContent =
      n > 1 ? `Remove selected ${plural} (${n})` : `Remove selected ${singular}`;
  }
}

function pruneChecked(checkedKey, items) {
  const ids = new Set(items.map((x) => x.id));
  state[checkedKey] = new Set([...state[checkedKey]].filter((id) => ids.has(id)));
}

function bindDeleteModeList(ul, { modeKey, checkedKey, onSelect, syncUi }) {
  ul.querySelectorAll("li[data-id]").forEach((li) => {
    li.addEventListener("click", (e) => {
      if (e.target.closest(".track-check")) return;
      if (state[modeKey]) {
        const id = li.dataset.id;
        const cb = li.querySelector(".track-check");
        if (state[checkedKey].has(id)) state[checkedKey].delete(id);
        else state[checkedKey].add(id);
        if (cb) cb.checked = state[checkedKey].has(id);
        syncUi();
        return;
      }
      onSelect(li.dataset.id);
    });
  });
  ul.querySelectorAll(".track-check").forEach((cb) => {
    cb.addEventListener("click", (e) => e.stopPropagation());
    cb.addEventListener("change", () => {
      const id = cb.getAttribute("data-check");
      if (cb.checked) state[checkedKey].add(id);
      else state[checkedKey].delete(id);
      syncUi();
    });
  });
}

// --- Load lists ---
function syncVideoDeleteModeUi() {
  syncListDeleteModeUi({
    modeKey: "videoDeleteMode",
    checkedKey: "videoDeleteChecked",
    modeBtnId: "btnVideoDeleteMode",
    removeBtnId: "btnRemoveVideos",
    listId: "videoList",
    singular: "MV",
    plural: "MVs",
  });
}

function syncLyricsDeleteModeUi() {
  syncListDeleteModeUi({
    modeKey: "lyricsDeleteMode",
    checkedKey: "lyricsDeleteChecked",
    modeBtnId: "btnLyricsDeleteMode",
    removeBtnId: "btnRemoveLyrics",
    listId: "lyricsList",
    singular: "lyrics",
    plural: "lyrics sets",
  });
}

async function refreshVideos() {
  const data = await api("/api/videos");
  state.videos = data.videos || [];
  pruneChecked("videoDeleteChecked", state.videos);
  const ul = $("videoList");
  syncVideoDeleteModeUi();
  if (!state.videos.length) {
    ul.innerHTML = `<li class="muted">No MVs yet</li>`;
    return;
  }
  ul.innerHTML = state.videos
    .map((v) => {
      const checked = state.videoDeleteChecked.has(v.id) ? "checked" : "";
      const checkHtml = state.videoDeleteMode
        ? `<input type="checkbox" class="track-check" data-check="${escapeHtml(v.id)}" ${checked} aria-label="Mark for removal" />`
        : "";
      return `<li data-id="${escapeHtml(v.id)}" class="${v.id === state.selectedVideoId ? "selected" : ""}">
        <div class="track-row-main">
          ${checkHtml}
          <span>${escapeHtml(v.title)}</span>
        </div>
        <span class="meta">${escapeHtml(v.filename)}</span>
      </li>`;
    })
    .join("");
  bindDeleteModeList(ul, {
    modeKey: "videoDeleteMode",
    checkedKey: "videoDeleteChecked",
    syncUi: syncVideoDeleteModeUi,
    onSelect: (id) => {
      state.selectedVideoId = id;
      const v = state.videos.find((x) => x.id === id);
      $("selVideo").textContent = v ? v.title : "none";
      if (v && !$("trkTitle").value) $("trkTitle").value = v.title;
      refreshVideos();
    },
  });
}

async function refreshLyrics() {
  const data = await api("/api/lyrics");
  state.lyrics = data.lyrics || [];
  pruneChecked("lyricsDeleteChecked", state.lyrics);
  const ul = $("lyricsList");
  syncLyricsDeleteModeUi();
  if (!state.lyrics.length) {
    ul.innerHTML = `<li class="muted">No lyrics yet</li>`;
    return;
  }
  ul.innerHTML = state.lyrics
    .map((l) => {
      const checked = state.lyricsDeleteChecked.has(l.id) ? "checked" : "";
      const checkHtml = state.lyricsDeleteMode
        ? `<input type="checkbox" class="track-check" data-check="${escapeHtml(l.id)}" ${checked} aria-label="Mark for removal" />`
        : "";
      return `<li data-id="${escapeHtml(l.id)}" class="${l.id === state.selectedLyricsId ? "selected" : ""}">
        <div class="track-row-main">
          ${checkHtml}
          <span>${escapeHtml(l.title)} <span class="meta">– ${escapeHtml(l.artist)}</span></span>
        </div>
        <span class="meta">${l.line_count} lines${l.has_timing ? " · timed" : ""}</span>
      </li>`;
    })
    .join("");
  bindDeleteModeList(ul, {
    modeKey: "lyricsDeleteMode",
    checkedKey: "lyricsDeleteChecked",
    syncUi: syncLyricsDeleteModeUi,
    onSelect: async (id) => {
      state.selectedLyricsId = id;
      const l = state.lyrics.find((x) => x.id === id);
      $("selLyrics").textContent = l ? `${l.title} – ${l.artist}` : "none";
      if (l) {
        if (!$("trkTitle").value) $("trkTitle").value = l.title;
        if (!$("trkArtist").value) $("trkArtist").value = l.artist;
      }
      await loadLyricsEditor(state.selectedLyricsId);
      refreshLyrics();
    },
  });
}

async function removeCheckedVideos() {
  const ids = [...state.videoDeleteChecked];
  if (!ids.length) return;
  const n = ids.length;
  if (
    !confirm(
      `Remove ${n} MV${n === 1 ? "" : "s"} from the library? Video files will be deleted. Tracks that use them will also be removed.`
    )
  ) {
    return;
  }
  try {
    let tracksRemoved = 0;
    for (const id of ids) {
      const res = await api(`/api/videos/${id}`, { method: "DELETE" });
      tracksRemoved += (res.removed_tracks || []).length;
      if (state.selectedVideoId === id) {
        state.selectedVideoId = null;
        $("selVideo").textContent = "none";
      }
      if (state.selectedTrackId) {
        const tr = state.tracks.find((t) => t.id === state.selectedTrackId);
        if (tr && tr.video_id === id) clearTrackSelection();
      }
      state.videoDeleteChecked.delete(id);
    }
    setStatus(
      "dlStatus",
      `Removed ${n} MV${n === 1 ? "" : "s"}${tracksRemoved ? ` (and ${tracksRemoved} track match${tracksRemoved === 1 ? "" : "es"})` : ""}.`,
      false,
      true
    );
    await refreshVideos();
    await refreshTracks();
  } catch (e) {
    setStatus("dlStatus", e.message, true);
    await refreshVideos();
    await refreshTracks();
  }
}

async function removeCheckedLyrics() {
  const ids = [...state.lyricsDeleteChecked];
  if (!ids.length) return;
  const n = ids.length;
  if (
    !confirm(
      `Remove ${n} lyrics set${n === 1 ? "" : "s"}? Files will be deleted. Tracks that use them will also be removed.`
    )
  ) {
    return;
  }
  try {
    let tracksRemoved = 0;
    for (const id of ids) {
      const res = await api(`/api/lyrics/${id}`, { method: "DELETE" });
      tracksRemoved += (res.removed_tracks || []).length;
      if (state.selectedLyricsId === id) {
        state.selectedLyricsId = null;
        $("selLyrics").textContent = "none";
        $("editMeta").textContent = "Select a lyrics set above.";
        $("editText").value = "";
        renderSplitFromLines([], "librarySplitLyricsRows");
      }
      if (state.selectedTrackId) {
        const tr = state.tracks.find((t) => t.id === state.selectedTrackId);
        if (tr && tr.lyrics_id === id) clearTrackSelection();
      }
      state.lyricsDeleteChecked.delete(id);
    }
    setStatus(
      "lyrStatus",
      `Removed ${n} lyrics set${n === 1 ? "" : "s"}${tracksRemoved ? ` (and ${tracksRemoved} track match${tracksRemoved === 1 ? "" : "es"})` : ""}.`,
      false,
      true
    );
    await refreshLyrics();
    await refreshTracks();
  } catch (e) {
    setStatus("lyrStatus", e.message, true);
    await refreshLyrics();
    await refreshTracks();
  }
}

/** Format seconds → LRC tag without brackets, e.g. 01:23.45 */
function formatLrcStamp(time) {
  if (time == null || !Number.isFinite(time) || time < 0) return "";
  const m = Math.floor(time / 60);
  const s = time % 60;
  const whole = Math.floor(s);
  const frac = Math.round((s - whole) * 100)
    .toString()
    .padStart(2, "0");
  return `${String(m).padStart(2, "0")}:${String(whole).padStart(2, "0")}.${frac}`;
}

/** Parse "mm:ss.xx", "[mm:ss.xx]", or empty → seconds | null */
function parseLrcStamp(raw) {
  const s = String(raw || "").trim();
  if (!s) return null;
  const m = s.match(/^\[?(\d{1,2}):(\d{2})(?:\.(\d{1,3}))?\]?$/);
  if (!m) return null;
  const min = parseInt(m[1], 10);
  const sec = parseInt(m[2], 10);
  const frac = m[3] || "0";
  const ms = parseInt(frac.padEnd(3, "0").slice(0, 3), 10);
  return min * 60 + sec + ms / 1000;
}

function linesToEditorText(lines) {
  const list = lines || [];
  const timed = list.some((l) => l.time != null);
  if (!timed) return list.map((l) => l.text).join("\n");
  return list
    .map((l) => {
      if (l.time == null) return l.text;
      return `[${formatLrcStamp(l.time)}]${l.text}`;
    })
    .join("\n");
}

/** Parse combined editor text into line objects (LRC or plain). */
function parseEditorText(text) {
  const lines = [];
  const lrcRe = /^\[(\d{1,2}):(\d{2})(?:\.(\d{1,3}))?\](.*)$/;
  let anyTimed = false;
  for (const raw of String(text || "").split(/\r?\n/)) {
    const line = raw; // keep internal spaces in lyric part only after match
    if (!line.trim()) continue;
    const m = line.match(lrcRe);
    if (m) {
      anyTimed = true;
      const min = parseInt(m[1], 10);
      const sec = parseInt(m[2], 10);
      const frac = m[3] || "0";
      const ms = parseInt(frac.padEnd(3, "0").slice(0, 3), 10);
      const time = min * 60 + sec + ms / 1000;
      const content = m[4].trim();
      if (content) lines.push({ time, text: content });
    } else {
      lines.push({ time: null, text: line.trim() });
    }
  }
  // If any LRC tags present, leave untimed lines as null times (section headers ok)
  const parsed = anyTimed ? lines : lines.map((l) => ({ time: null, text: l.text }));
  return applyCues(parsed);
}

function linesToSplitRows(lines) {
  return (lines || []).map((l) => ({
    timeStr: l.time != null ? formatLrcStamp(l.time) : "",
    text: l.text || "",
  }));
}

function splitRowsToLines(rootEl) {
  const root = typeof rootEl === "string" ? $(rootEl) : rootEl;
  if (!root) return [];
  const rows = [...root.querySelectorAll(".split-lyric-row")];
  const lines = [];
  for (const row of rows) {
    const timeStr = row.querySelector(".split-time")?.value ?? "";
    const text = (row.querySelector(".split-text")?.value ?? "").trim();
    if (!text && !String(timeStr).trim()) continue;
    if (!text) continue;
    lines.push({ time: parseLrcStamp(timeStr), text });
  }
  return applyCues(lines);
}

function splitRowsToEditorText(rootEl) {
  return linesToEditorText(splitRowsToLines(rootEl));
}

function rowRoot(row) {
  return row?.parentElement;
}

function updateSplitRowMoveButtons(rootEl) {
  const root = typeof rootEl === "string" ? $(rootEl) : rootEl;
  if (!root) return;
  const rows = [...root.querySelectorAll(".split-lyric-row")];
  rows.forEach((row, i) => {
    const up = row.querySelector(".btn-row-up");
    const down = row.querySelector(".btn-row-down");
    if (up) up.disabled = i === 0;
    if (down) down.disabled = i === rows.length - 1;
  });
}

function moveSplitRow(row, direction) {
  const root = rowRoot(row);
  if (!root) return;
  if (direction < 0 && row.previousElementSibling) {
    root.insertBefore(row, row.previousElementSibling);
  } else if (direction > 0 && row.nextElementSibling) {
    root.insertBefore(row.nextElementSibling, row);
  }
  updateSplitRowMoveButtons(root);
  row.querySelector(".split-text")?.focus();
  pushLivePreviewFromSplitRoot(root);
}

let _dragRow = null;

function bindSplitRowDrag(row) {
  const handle = row.querySelector(".drag-handle");
  if (!handle) return;

  handle.addEventListener("mousedown", () => {
    row.draggable = true;
  });
  handle.addEventListener("mouseup", () => {
    row.draggable = false;
  });
  row.addEventListener("dragstart", (e) => {
    if (!row.draggable) {
      e.preventDefault();
      return;
    }
    _dragRow = row;
    row.classList.add("dragging");
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", "lyric-row");
  });
  row.addEventListener("dragend", () => {
    const root = rowRoot(row);
    row.classList.remove("dragging");
    row.draggable = false;
    _dragRow = null;
    root?.querySelectorAll(".split-lyric-row.drag-over").forEach((el) => {
      el.classList.remove("drag-over");
    });
    if (root) updateSplitRowMoveButtons(root);
  });
  row.addEventListener("dragover", (e) => {
    if (!_dragRow || _dragRow === row) return;
    if (rowRoot(_dragRow) !== rowRoot(row)) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
    row.classList.add("drag-over");
  });
  row.addEventListener("dragleave", () => {
    row.classList.remove("drag-over");
  });
  row.addEventListener("drop", (e) => {
    e.preventDefault();
    row.classList.remove("drag-over");
    if (!_dragRow || _dragRow === row) return;
    const root = rowRoot(row);
    if (!root || rowRoot(_dragRow) !== root) return;
    const rows = [...root.querySelectorAll(".split-lyric-row")];
    const from = rows.indexOf(_dragRow);
    const to = rows.indexOf(row);
    if (from < 0 || to < 0) return;
    if (from < to) {
      root.insertBefore(_dragRow, row.nextElementSibling);
    } else {
      root.insertBefore(_dragRow, row);
    }
    updateSplitRowMoveButtons(root);
    pushLivePreviewFromSplitRoot(root);
  });
}

/**
 * When a row's timestamp changes by Δ, shift every later timed row by the same Δ.
 */
function cascadeTimeDeltaFromRow(row, oldTime, newTime) {
  if (oldTime == null || newTime == null) return;
  const delta = newTime - oldTime;
  if (!Number.isFinite(delta) || Math.abs(delta) < 1e-9) return;

  const root = rowRoot(row);
  if (!root) return;
  const rows = [...root.querySelectorAll(".split-lyric-row")];
  const idx = rows.indexOf(row);
  if (idx < 0) return;

  for (let i = idx + 1; i < rows.length; i++) {
    const input = rows[i].querySelector(".split-time");
    if (!input) continue;
    const t = parseLrcStamp(input.value);
    if (t == null) continue;
    const next = Math.max(0, t + delta);
    input.value = formatLrcStamp(next);
    input.dataset.prevTime = String(next);
  }
  pushLivePreviewFromSplitRoot(root);
}

function bindSplitTimeCascade(row) {
  const input = row.querySelector(".split-time");
  if (!input) return;

  const remember = () => {
    const t = parseLrcStamp(input.value);
    input.dataset.prevTime = t == null ? "" : String(t);
  };
  remember();

  input.addEventListener("focus", remember);

  const apply = () => {
    const newTime = parseLrcStamp(input.value);
    const prevRaw = input.dataset.prevTime;
    const oldTime = prevRaw === "" || prevRaw == null ? null : parseFloat(prevRaw);

    if (newTime != null) {
      input.value = formatLrcStamp(newTime);
    }

    if (oldTime != null && newTime != null) {
      cascadeTimeDeltaFromRow(row, oldTime, newTime);
    }

    remember();
  };

  input.addEventListener("blur", apply);
  input.addEventListener("input", () => {
    // Live preview while typing a timestamp (full parse may fail mid-edit — ok)
    pushLivePreviewFromSplitRoot(rowRoot(row));
  });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      apply();
      input.blur();
    }
  });
}

function makeSplitRow(timeStr = "", text = "") {
  const row = document.createElement("div");
  row.className = "split-lyric-row";
  row.innerHTML = `
    <button type="button" class="drag-handle" title="Drag to reorder" aria-label="Drag to reorder">⠿</button>
    <input type="text" class="split-time" placeholder="mm:ss.xx" value="${escapeHtml(timeStr)}" spellcheck="false" title="Change time: later rows shift by the same amount" />
    <div class="lyric-cell">
      <input type="text" class="split-text" placeholder="Lyric or [who sings]" value="${escapeHtml(text)}" />
      <div class="voice-meta" hidden></div>
    </div>
    <div class="row-actions">
      <button type="button" class="btn-row-up" title="Move up" aria-label="Move up">↑</button>
      <button type="button" class="btn-row-down" title="Move down" aria-label="Move down">↓</button>
      <button type="button" class="btn-row-del" title="Remove row" aria-label="Remove row">×</button>
    </div>
  `;
  row.querySelector(".btn-row-del").addEventListener("click", () => {
    const root = rowRoot(row);
    row.remove();
    if (root && !root.children.length) {
      root.appendChild(makeSplitRow());
    }
    if (root) {
      updateSplitRowMoveButtons(root);
      pushLivePreviewFromSplitRoot(root);
    }
  });
  row.querySelector(".btn-row-up").addEventListener("click", () => moveSplitRow(row, -1));
  row.querySelector(".btn-row-down").addEventListener("click", () => moveSplitRow(row, 1));
  row.querySelector(".split-text").addEventListener("input", () => {
    const root = rowRoot(row);
    paintSplitCueChrome(root);
    pushLivePreviewFromSplitRoot(root);
  });
  bindSplitRowDrag(row);
  bindSplitTimeCascade(row);
  return row;
}

function paintCueRow(row, line, palette) {
  if (!row) return;
  const cue = !!(line && line.cue);
  row.classList.toggle("is-cue", cue);
  const timeInput = row.querySelector(".split-time");
  if (timeInput) {
    timeInput.disabled = cue;
    timeInput.title = cue
      ? "Cue lines ([who] / [section]) are not timed"
      : "Change time: later rows shift by the same amount";
    if (cue) timeInput.value = "";
  }
  const meta = row.querySelector(".voice-meta");
  if (!meta) return;
  const chips = (line?.voices || [])
    .map((name) => {
      const info = palette?.get(name);
      const color = info?.color || "#fde68a";
      const crowd = info?.crowd ? " is-crowd" : "";
      return `<span class="voice-chip${crowd}" style="--voice:${color}">${escapeHtml(name)}</span>`;
    })
    .join("");
  const section = cue && line.section ? `<span class="voice-section">${escapeHtml(line.section)}</span>` : "";
  const prefix = cue ? `<span class="voice-section">cue</span>` : "";
  meta.innerHTML = `${prefix}${section}${chips}`;
  meta.hidden = !meta.innerHTML;
  meta.classList.toggle("is-crowd", line?.voice_kind === "crowd");
}

function paintSplitCueChrome(rootEl) {
  const root = typeof rootEl === "string" ? $(rootEl) : rootEl;
  if (!root) return;
  const rows = [...root.querySelectorAll(".split-lyric-row")];
  const raw = rows.map((row) => ({
    time: parseLrcStamp(row.querySelector(".split-time")?.value ?? ""),
    text: (row.querySelector(".split-text")?.value ?? "").trim(),
  }));
  const lines = applyCues(raw);
  const palette = voicePalette(lines);
  rows.forEach((row, i) => paintCueRow(row, lines[i], palette));
}

function renderSplitFromLines(lines, rootId) {
  const root = $(rootId);
  if (!root) return;
  root.innerHTML = "";
  const rows = linesToSplitRows(lines);
  if (!rows.length) {
    root.appendChild(makeSplitRow());
    updateSplitRowMoveButtons(root);
    paintSplitCueChrome(root);
    return;
  }
  for (const r of rows) {
    root.appendChild(makeSplitRow(r.timeStr, r.text));
  }
  updateSplitRowMoveButtons(root);
  paintSplitCueChrome(root);
}

function syncLyricsEditModeUi(which) {
  const cfg = LYRICS_EDITORS[which];
  if (!cfg) return;
  const combined = state[cfg.modeKey] === "combined";
  $(cfg.combinedId)?.classList.toggle("hidden", !combined);
  $(cfg.splitId)?.classList.toggle("hidden", combined);
  const btn = $(cfg.modeBtnId);
  if (!btn) return;
  btn.textContent = combined ? "View: Combined" : "View: Split time | lyric";
  btn.classList.toggle("is-split", !combined);
  btn.setAttribute("aria-pressed", combined ? "false" : "true");
}

/** Switch combined ↔ split for library or track editor, preserving edits. */
function setLyricsEditMode(which, mode) {
  const cfg = LYRICS_EDITORS[which];
  if (!cfg) return;
  if (mode === state[cfg.modeKey]) {
    syncLyricsEditModeUi(which);
    return;
  }
  if (mode === "split") {
    const lines = parseEditorText($(cfg.textareaId).value);
    renderSplitFromLines(lines, cfg.rowsId);
  } else {
    $(cfg.textareaId).value = splitRowsToEditorText(cfg.rowsId);
  }
  state[cfg.modeKey] = mode;
  syncLyricsEditModeUi(which);
  pushLivePreview(which);
}

function getEditorRawText(which) {
  const cfg = LYRICS_EDITORS[which];
  if (!cfg) return "";
  if (state[cfg.modeKey] === "split") return splitRowsToEditorText(cfg.rowsId);
  return $(cfg.textareaId).value;
}

function fillLyricsEditors(lines) {
  const text = linesToEditorText(lines);
  $("editText").value = text;
  if ($("trackEditText")) $("trackEditText").value = text;
  renderSplitFromLines(lines, "librarySplitLyricsRows");
  if ($("splitLyricsRows")) renderSplitFromLines(lines, "splitLyricsRows");
  syncLyricsEditModeUi("library");
  syncLyricsEditModeUi("track");
}

async function loadLyricsEditor(lyricsId) {
  if (!lyricsId) return;
  const content = await api(`/api/lyrics/${lyricsId}/content`);
  const lines = content.lines || [];
  const meta = `${content.title} – ${content.artist} (${lines.length} lines)`;
  $("editMeta").textContent = meta;
  fillLyricsEditors(lines);
  return content;
}

/** Load lyrics into step-3 editor and show the panel. */
async function loadTrackLyricsEditor(lyricsId) {
  const panel = $("trackLyricsEdit");
  if (!lyricsId) {
    panel.classList.add("hidden");
    return null;
  }
  const content = await api(`/api/lyrics/${lyricsId}/content`);
  const lines = content.lines || [];
  $("trackEditMeta").textContent = `${content.title} – ${content.artist} (${lines.length} lines) · edits preview live on the video; Save keeps them`;
  $("trackEditStatus").textContent = "";
  $("trackEditStatus").classList.remove("error", "ok");
  panel.classList.remove("hidden");
  fillLyricsEditors(lines);
  state.existingLines = lines;
  $("editMeta").textContent = `${content.title} – ${content.artist} (${lines.length} lines)`;
  return content;
}

function applyPreviewLines(lines) {
  state.previewLines = lines || [];
  const video = $("previewVideo");
  const idx = activeLyricIndex(state.previewLines, video.currentTime || 0, state.offset);
  renderOverlay($("previewOverlay"), state.previewLines, idx);
}

function syncLyricsSourceBar() {
  const bar = $("lyricsSourceBar");
  if (!bar) return;
  const hasProposed = (state.proposedLines || []).length > 0;
  bar.classList.toggle("hidden", !hasProposed);
  const existingOn = state.lyricsSource !== "proposed";
  $("btnLyricsExisting")?.classList.toggle("is-on", existingOn);
  $("btnLyricsProposed")?.classList.toggle("is-on", !existingOn);
  $("btnLyricsExisting")?.setAttribute("aria-pressed", existingOn ? "true" : "false");
  $("btnLyricsProposed")?.setAttribute("aria-pressed", existingOn ? "false" : "true");
  const applyBtn = $("btnApplyProposed");
  if (applyBtn) applyBtn.disabled = !hasProposed;
}

function setLyricsSource(source) {
  state.lyricsSource = source === "proposed" ? "proposed" : "existing";
  const lines =
    state.lyricsSource === "proposed" && (state.proposedLines || []).length
      ? state.proposedLines
      : state.existingLines;
  applyPreviewLines(lines);
  syncLyricsSourceBar();
}

/**
 * Update video lyric overlay from editor text without saving to the server.
 * which: "track" | "library"
 */
function pushLivePreview(which) {
  if (!state.selectedTrackId) return;
  if (which === "library") {
    const tr = state.tracks.find((t) => t.id === state.selectedTrackId);
    if (!tr || tr.lyrics_id !== state.selectedLyricsId) return;
  }
  try {
    const parsed = parseEditorText(getEditorRawText(which));
    state.existingLines = parsed;
    if (state.lyricsSource !== "proposed") applyPreviewLines(parsed);
  } catch {
    /* ignore parse blips while typing */
  }
}

function editorWhichForSplitRoot(root) {
  if (!root) return null;
  if (root.id === "splitLyricsRows") return "track";
  if (root.id === "librarySplitLyricsRows") return "library";
  return null;
}

function pushLivePreviewFromSplitRoot(root) {
  paintSplitCueChrome(root);
  const which = editorWhichForSplitRoot(root);
  if (which) pushLivePreview(which);
}

function syncDeleteModeUi() {
  const btn = $("btnDeleteMode");
  const removeBtn = $("btnRemoveTrack");
  const ul = $("trackList");
  if (btn) {
    btn.textContent = state.deleteMode ? "Delete mode: On" : "Delete mode: Off";
    btn.classList.toggle("is-on", state.deleteMode);
    btn.setAttribute("aria-pressed", state.deleteMode ? "true" : "false");
  }
  if (ul) ul.classList.toggle("delete-mode", state.deleteMode);
  if (removeBtn) {
    removeBtn.disabled = !state.deleteMode || state.deleteChecked.size === 0;
    const n = state.deleteChecked.size;
    removeBtn.textContent =
      n > 1 ? `Remove selected tracks (${n})` : "Remove selected track";
  }
}

async function refreshTracks() {
  const data = await api("/api/tracks");
  state.tracks = data.tracks || [];
  // Drop checked ids that no longer exist
  const ids = new Set(state.tracks.map((t) => t.id));
  state.deleteChecked = new Set([...state.deleteChecked].filter((id) => ids.has(id)));

  const ul = $("trackList");
  syncDeleteModeUi();

  if (!state.tracks.length) {
    ul.innerHTML = `<li class="muted">No tracks yet</li>`;
    await refreshUserPreviewList();
    return;
  }
  ul.innerHTML = state.tracks
    .map((t) => {
      const checked = state.deleteChecked.has(t.id) ? "checked" : "";
      const checkHtml = state.deleteMode
        ? `<input type="checkbox" class="track-check" data-check="${escapeHtml(t.id)}" ${checked} aria-label="Mark for removal" />`
        : "";
      return `<li data-id="${escapeHtml(t.id)}" class="${t.id === state.selectedTrackId ? "selected" : ""}">
        <div class="track-row-main">
          ${checkHtml}
          <span>${escapeHtml(t.title)} <span class="meta">– ${escapeHtml(t.artist || "")}</span></span>
        </div>
        <div class="track-actions">
          <span class="badge ${t.status}">${escapeHtml(t.status)}</span>
        </div>
      </li>`;
    })
    .join("");

  ul.querySelectorAll("li[data-id]").forEach((li) => {
    li.addEventListener("click", (e) => {
      if (e.target.closest(".track-check")) return;
      // In delete mode, clicking the row toggles the checkbox
      if (state.deleteMode) {
        const id = li.dataset.id;
        const cb = li.querySelector(".track-check");
        if (state.deleteChecked.has(id)) state.deleteChecked.delete(id);
        else state.deleteChecked.add(id);
        if (cb) cb.checked = state.deleteChecked.has(id);
        syncDeleteModeUi();
        return;
      }
      selectTrack(li.dataset.id);
    });
  });
  ul.querySelectorAll(".track-check").forEach((cb) => {
    cb.addEventListener("click", (e) => e.stopPropagation());
    cb.addEventListener("change", () => {
      const id = cb.getAttribute("data-check");
      if (cb.checked) state.deleteChecked.add(id);
      else state.deleteChecked.delete(id);
      syncDeleteModeUi();
    });
  });
  await refreshUserPreviewList();
}

function clearTrackSelection() {
  state.selectedTrackId = null;
  state.previewLines = [];
  $("trackLyricsEdit").classList.add("hidden");
  $("previewOverlay").innerHTML = `<div class="line">Select a track to preview</div>`;
  $("previewVideo").removeAttribute("src");
  $("previewVideo").load();
  setStatus("previewStatus", "");
}

async function removeCheckedTracks() {
  const ids = [...state.deleteChecked];
  if (!ids.length) {
    setStatus("matchStatus", "Check one or more tracks first.", true);
    return;
  }
  const n = ids.length;
  if (
    !confirm(
      `Remove ${n} track${n === 1 ? "" : "s"}? MV and lyrics files stay in the library; only the match${n === 1 ? " is" : "es are"} deleted.`
    )
  ) {
    return;
  }
  try {
    for (const trackId of ids) {
      await api(`/api/tracks/${trackId}`, { method: "DELETE" });
      if (state.selectedTrackId === trackId) clearTrackSelection();
      if (state.userPreviewTrackId === trackId) clearUserPreview();
      state.deleteChecked.delete(trackId);
    }
    setStatus("matchStatus", `Removed ${n} track${n === 1 ? "" : "s"}.`, false, true);
    await refreshTracks();
  } catch (e) {
    setStatus("matchStatus", e.message, true);
    await refreshTracks();
  }
}

// --- Download ---
function isYoutubeUrl(s) {
  return /^https?:\/\//i.test((s || "").trim());
}

function formatViewCount(n) {
  if (n == null || !Number.isFinite(Number(n))) return "";
  const v = Number(n);
  if (v >= 1_000_000_000) return `${(v / 1_000_000_000).toFixed(1).replace(/\.0$/, "")}B views`;
  if (v >= 1_000_000) return `${(v / 1_000_000).toFixed(1).replace(/\.0$/, "")}M views`;
  if (v >= 1_000) return `${(v / 1_000).toFixed(1).replace(/\.0$/, "")}K views`;
  return `${v} views`;
}

function setDownloadButtonsDisabled(disabled) {
  $("btnDownload").disabled = disabled;
  $("btnSearchDownload").disabled = disabled;
}

function clearSearchResults() {
  state.searchResults = [];
  const panel = $("searchResultsPanel");
  const list = $("searchResultsList");
  const meta = $("searchResultsMeta");
  if (panel) panel.classList.add("hidden");
  if (list) list.innerHTML = "";
  if (meta) meta.textContent = "Pick a video to download.";
}

function renderSearchResults(query, results) {
  state.searchResults = results || [];
  const panel = $("searchResultsPanel");
  const list = $("searchResultsList");
  const meta = $("searchResultsMeta");
  if (!panel || !list) return;

  if (!state.searchResults.length) {
    panel.classList.remove("hidden");
    meta.textContent = `No results for “${query}”.`;
    list.innerHTML = `<li class="muted">No videos found. Try a different search term.</li>`;
    return;
  }

  panel.classList.remove("hidden");
  meta.textContent = `${state.searchResults.length} result${state.searchResults.length === 1 ? "" : "s"} for “${query}” — click Download on the one you want.`;
  list.innerHTML = state.searchResults
    .map((r, i) => {
      const title = escapeHtml(r.title || "Untitled");
      const channel = escapeHtml(r.channel || "Unknown channel");
      const dur = escapeHtml(r.duration_string || "");
      const views = escapeHtml(formatViewCount(r.view_count));
      const metaBits = [channel, dur, views].filter(Boolean).join(" · ");
      const thumb = r.thumbnail
        ? `<img class="search-thumb" src="${escapeHtml(r.thumbnail)}" alt="" loading="lazy" />`
        : `<div class="search-thumb search-thumb-empty"></div>`;
      return `<li class="search-result-item" data-idx="${i}">
        <div class="search-result-main">
          ${thumb}
          <div class="search-result-text">
            <div class="search-result-title">${title}</div>
            <div class="meta">${metaBits}</div>
          </div>
        </div>
        <div class="track-actions">
          <button type="button" class="btn-search-download" data-idx="${i}" style="flex:0">Download</button>
        </div>
      </li>`;
    })
    .join("");
}

async function startDownloadJob(url_or_query, statusMsg) {
  setDownloadButtonsDisabled(true);
  // Disable per-result download buttons while a job runs
  document.querySelectorAll(".btn-search-download").forEach((b) => {
    b.disabled = true;
  });
  $("dlProgressFill").style.width = "0%";
  setStatus("dlStatus", statusMsg);
  try {
    const data = await api("/api/download", { method: "POST", body: { url_or_query } });
    pollDownload(data.job.id);
  } catch (e) {
    setStatus("dlStatus", e.message, true);
    setDownloadButtonsDisabled(false);
    document.querySelectorAll(".btn-search-download").forEach((b) => {
      b.disabled = false;
    });
  }
}

$("btnDownload").addEventListener("click", async () => {
  const value = $("dlInput").value.trim();
  if (!value) {
    setStatus("dlStatus", "Paste a YouTube URL first.", true);
    return;
  }
  if (!isYoutubeUrl(value)) {
    setStatus(
      "dlStatus",
      "That doesn’t look like a URL. Paste a YouTube link, or use Search for a song name.",
      true
    );
    return;
  }
  await startDownloadJob(value, "Downloading from URL via yt-dlp…");
});

$("btnSearchDownload").addEventListener("click", async () => {
  const value = $("dlInput").value.trim();
  if (!value) {
    setStatus("dlStatus", "Enter a song name or search term.", true);
    return;
  }
  if (isYoutubeUrl(value)) {
    setStatus(
      "dlStatus",
      "That looks like a URL. Use Download URL instead of Search.",
      true
    );
    return;
  }
  setDownloadButtonsDisabled(true);
  setStatus("dlStatus", `Searching YouTube for “${value}”…`);
  try {
    const data = await api("/api/youtube/search", {
      method: "POST",
      body: { query: value, limit: 10 },
    });
    const results = data.results || [];
    renderSearchResults(value, results);
    if (results.length) {
      setStatus("dlStatus", `Found ${results.length} result${results.length === 1 ? "" : "s"}. Pick one to download.`, false, true);
    } else {
      setStatus("dlStatus", "No YouTube results for that search.", true);
    }
  } catch (e) {
    setStatus("dlStatus", e.message, true);
  } finally {
    setDownloadButtonsDisabled(false);
  }
});

$("btnClearSearchResults")?.addEventListener("click", () => {
  clearSearchResults();
  setStatus("dlStatus", "Search results cleared.");
});

$("searchResultsList")?.addEventListener("click", async (e) => {
  const btn = e.target.closest(".btn-search-download");
  if (!btn) return;
  const idx = Number(btn.dataset.idx);
  const item = state.searchResults[idx];
  if (!item || !item.url) {
    setStatus("dlStatus", "Invalid search result.", true);
    return;
  }
  await startDownloadJob(item.url, `Downloading “${item.title || item.url}” via yt-dlp…`);
});

function pollDownload(jobId) {
  if (state.pollTimer) clearInterval(state.pollTimer);
  state.pollTimer = setInterval(async () => {
    try {
      const job = await api(`/api/downloads/${jobId}`);
      const pct = job.progress || 0;
      $("dlProgressFill").style.width = `${pct}%`;
      setStatus("dlStatus", `${job.status}: ${job.message || ""}`);
      if (job.status === "done") {
        clearInterval(state.pollTimer);
        setDownloadButtonsDisabled(false);
        document.querySelectorAll(".btn-search-download").forEach((b) => {
          b.disabled = false;
        });
        $("dlProgressFill").style.width = "100%";
        await refreshVideos();
        if (job.video_id) {
          state.selectedVideoId = job.video_id;
          const v = state.videos.find((x) => x.id === job.video_id);
          $("selVideo").textContent = v ? v.title : job.video_id;
          await refreshVideos();
        }
      } else if (job.status === "error") {
        clearInterval(state.pollTimer);
        setDownloadButtonsDisabled(false);
        document.querySelectorAll(".btn-search-download").forEach((b) => {
          b.disabled = false;
        });
        setStatus("dlStatus", job.message || "Download failed", true);
      }
    } catch (e) {
      clearInterval(state.pollTimer);
      setDownloadButtonsDisabled(false);
      document.querySelectorAll(".btn-search-download").forEach((b) => {
        b.disabled = false;
      });
      setStatus("dlStatus", e.message, true);
    }
  }, 1000);
}

// --- Lyrics fetch ---
function setLyricsButtonsDisabled(disabled) {
  if ($("btnFetchLyrics")) $("btnFetchLyrics").disabled = disabled;
  if ($("btnSearchLyrics")) $("btnSearchLyrics").disabled = disabled;
  document.querySelectorAll(".btn-genius-import").forEach((b) => {
    b.disabled = disabled;
  });
}

function clearGeniusResults() {
  state.geniusResults = [];
  const panel = $("geniusResultsPanel");
  const list = $("geniusResultsList");
  const meta = $("geniusResultsMeta");
  if (panel) panel.classList.add("hidden");
  if (list) list.innerHTML = "";
  if (meta) meta.textContent = "Pick a song to import lyrics.";
}

function renderGeniusResults(queryLabel, results) {
  state.geniusResults = results || [];
  const panel = $("geniusResultsPanel");
  const list = $("geniusResultsList");
  const meta = $("geniusResultsMeta");
  if (!panel || !list) return;

  if (!state.geniusResults.length) {
    panel.classList.remove("hidden");
    meta.textContent = `No Genius hits for ${queryLabel}.`;
    list.innerHTML = `<li class="muted">No songs found. Try a shorter title (song name only), a different artist spelling, or paste a genius.com URL.</li>`;
    return;
  }

  panel.classList.remove("hidden");
  meta.textContent = `${state.geniusResults.length} result${state.geniusResults.length === 1 ? "" : "s"} for ${queryLabel} — click Import on the one you want.`;
  list.innerHTML = state.geniusResults
    .map((r, i) => {
      const title = escapeHtml(r.title || "Unknown");
      const artist = escapeHtml(r.artist || "");
      const full = escapeHtml(r.full_title || `${r.title} – ${r.artist}`);
      const badge = r.is_translation
        ? `<span class="badge" title="Community translation / romanization">translation</span>`
        : `<span class="badge completed">original</span>`;
      const thumb = r.thumbnail
        ? `<img class="search-thumb" src="${escapeHtml(r.thumbnail)}" alt="" loading="lazy" />`
        : `<div class="search-thumb search-thumb-empty"></div>`;
      return `<li class="search-result-item" data-idx="${i}">
        <div class="search-result-main">
          ${thumb}
          <div class="search-result-text">
            <div class="search-result-title">${title}${artist ? ` <span class="meta">– ${artist}</span>` : ""}</div>
            <div class="meta">${full}</div>
          </div>
        </div>
        <div class="track-actions">
          ${badge}
          <button type="button" class="btn-genius-import" data-idx="${i}" style="flex:0">Import</button>
        </div>
      </li>`;
    })
    .join("");
}

async function importGeniusLyrics({ title = "", artist = "", url = "" }, statusMsg) {
  setLyricsButtonsDisabled(true);
  setStatus("lyrStatus", statusMsg || "Fetching from Genius.com…");
  try {
    const data = await api("/api/lyrics/fetch", {
      method: "POST",
      body: { title, artist, url },
    });
    setStatus(
      "lyrStatus",
      `Fetched: ${data.lyrics.title} – ${data.lyrics.artist} (${data.lyrics.line_count} lines)`,
      false,
      true
    );
    state.selectedLyricsId = data.lyrics.id;
    $("selLyrics").textContent = `${data.lyrics.title} – ${data.lyrics.artist}`;
    $("trkTitle").value = data.lyrics.title;
    $("trkArtist").value = data.lyrics.artist;
    await refreshLyrics();
    await loadLyricsEditor(data.lyrics.id);
    return data;
  } catch (e) {
    setStatus("lyrStatus", e.message, true);
    throw e;
  } finally {
    setLyricsButtonsDisabled(false);
  }
}

$("btnSearchLyrics")?.addEventListener("click", async () => {
  const title = $("lyrTitle").value.trim();
  const artist = $("lyrArtist").value.trim();
  const url = $("lyrUrl").value.trim();
  if (url && /genius\.com/i.test(url)) {
    setStatus("lyrStatus", "That looks like a Genius URL — use Fetch instead of Search.", true);
    return;
  }
  if (!title && !artist) {
    setStatus("lyrStatus", "Enter a song title and/or artist to search Genius.", true);
    return;
  }
  setLyricsButtonsDisabled(true);
  const label = [artist, title].filter(Boolean).map((s) => `“${s}”`).join(" · ");
  setStatus("lyrStatus", `Searching Genius for ${label}…`);
  try {
    const data = await api("/api/lyrics/search", {
      method: "POST",
      body: { title, artist, limit: 10 },
    });
    const results = data.results || [];
    renderGeniusResults(label, results);
    if (results.length) {
      setStatus(
        "lyrStatus",
        `Found ${results.length} Genius result${results.length === 1 ? "" : "s"}. Pick one to import.`,
        false,
        true
      );
    } else {
      setStatus("lyrStatus", "No Genius results. Try a shorter song title only.", true);
    }
  } catch (e) {
    setStatus("lyrStatus", e.message, true);
  } finally {
    setLyricsButtonsDisabled(false);
  }
});

$("btnClearGeniusResults")?.addEventListener("click", () => {
  clearGeniusResults();
  setStatus("lyrStatus", "Genius results cleared.");
});

$("geniusResultsList")?.addEventListener("click", async (e) => {
  const btn = e.target.closest(".btn-genius-import");
  if (!btn) return;
  const idx = Number(btn.dataset.idx);
  const item = state.geniusResults[idx];
  if (!item || !item.url) {
    setStatus("lyrStatus", "Invalid Genius result.", true);
    return;
  }
  try {
    await importGeniusLyrics(
      { url: item.url },
      `Importing “${item.title || item.full_title}” from Genius…`
    );
  } catch {
    /* status already set */
  }
});

$("btnFetchLyrics").addEventListener("click", async () => {
  const title = $("lyrTitle").value.trim();
  const artist = $("lyrArtist").value.trim();
  const url = $("lyrUrl").value.trim();
  if (!url && !title && !artist) {
    setStatus("lyrStatus", "Enter title/artist or a Genius URL.", true);
    return;
  }
  try {
    await importGeniusLyrics(
      { title, artist, url },
      url ? "Fetching Genius URL…" : "Fetching best Genius match…"
    );
  } catch {
    /* status already set */
  }
});

async function saveLyricsFromRaw(rawText, statusId) {
  if (!state.selectedLyricsId) {
    setStatus(statusId, "Select lyrics / a track first.", true);
    return;
  }
  try {
    // Persist only on Save; preview already reflects live edits
    await api(`/api/lyrics/${state.selectedLyricsId}`, {
      method: "PUT",
      body: { raw_text: rawText },
    });
    setStatus(statusId, "Saved to library.", false, true);
    const content = await api(`/api/lyrics/${state.selectedLyricsId}/content`);
    applyPreviewLines(content.lines || []);
    fillLyricsEditors(content.lines || []);
    const meta = `${content.title} – ${content.artist} (${(content.lines || []).length} lines)`;
    $("editMeta").textContent = meta;
    if ($("trackEditMeta")) {
      $("trackEditMeta").textContent = `${meta} · edits preview live; click Save to keep them`;
    }
    await refreshLyrics();
  } catch (e) {
    setStatus(statusId, e.message, true);
  }
}

$("btnSaveLyrics").addEventListener("click", () =>
  saveLyricsFromRaw(getEditorRawText("library"), "editStatus")
);
$("btnSaveTrackLyrics").addEventListener("click", () =>
  saveLyricsFromRaw(getEditorRawText("track"), "trackEditStatus")
);

// Live preview while editing (not saved until Save is clicked)
$("editText")?.addEventListener("input", () => pushLivePreview("library"));
$("trackEditText")?.addEventListener("input", () => pushLivePreview("track"));

$("btnLibraryLyricsEditMode").addEventListener("click", () => {
  setLyricsEditMode(
    "library",
    state.libraryLyricsEditMode === "combined" ? "split" : "combined"
  );
});
$("btnLyricsEditMode").addEventListener("click", () => {
  setLyricsEditMode(
    "track",
    state.trackLyricsEditMode === "combined" ? "split" : "combined"
  );
});

function addSplitRow(rootId) {
  const root = $(rootId);
  if (!root) return;
  const row = makeSplitRow();
  root.appendChild(row);
  updateSplitRowMoveButtons(root);
  row.querySelector(".split-text")?.focus();
  pushLivePreviewFromSplitRoot(root);
}

$("btnLibraryAddLyricRow").addEventListener("click", () =>
  addSplitRow("librarySplitLyricsRows")
);
$("btnAddLyricRow").addEventListener("click", () => addSplitRow("splitLyricsRows"));

// --- Match ---
$("btnCreateTrack").addEventListener("click", async () => {
  if (!state.selectedVideoId || !state.selectedLyricsId) {
    setStatus("matchStatus", "Select both an MV and lyrics.", true);
    return;
  }
  try {
    const data = await api("/api/tracks", {
      method: "POST",
      body: {
        video_id: state.selectedVideoId,
        lyrics_id: state.selectedLyricsId,
        title: $("trkTitle").value.trim(),
        artist: $("trkArtist").value.trim(),
        offset: state.offset,
      },
    });
    setStatus("matchStatus", `Draft track created: ${data.track.id}`, false, true);
    state.selectedTrackId = data.track.id;
    await refreshTracks();
    await selectTrack(data.track.id);
  } catch (e) {
    setStatus("matchStatus", e.message, true);
  }
});

async function selectTrack(trackId) {
  state.selectedTrackId = trackId;
  const t = state.tracks.find((x) => x.id === trackId);
  if (!t) {
    await refreshTracks();
  }
  const track = state.tracks.find((x) => x.id === trackId);
  if (!track) return;
  state.selectedVideoId = track.video_id;
  state.selectedLyricsId = track.lyrics_id;
  state.offset = track.offset || 0;
  $("offsetRange").value = String(state.offset);
  $("offsetNum").value = String(state.offset);
  $("offsetVal").textContent = Number(state.offset).toFixed(1);
  $("trkTitle").value = track.title || "";
  $("trkArtist").value = track.artist || "";
  $("selVideo").textContent = track.video_title || track.video_id;
  $("selLyrics").textContent = track.lyrics_title
    ? `${track.lyrics_title} – ${track.lyrics_artist || ""}`
    : track.lyrics_id;
  // Load preview + lyrics editor for perfecting (admin can edit drafts/completed)
  try {
    const videoMeta = state.videos.find((v) => v.id === track.video_id);
    const content = await loadTrackLyricsEditor(track.lyrics_id);
    state.existingLines = (content && content.lines) || [];
    state.proposedLines = [];
    state.lyricsSource = "existing";
    applyPreviewLines(state.existingLines);
    syncLyricsSourceBar();
    const video = $("previewVideo");
    if (videoMeta) {
      video.src = `/media/videos/${videoMeta.filename}`;
    } else {
      await refreshVideos();
      const v2 = state.videos.find((v) => v.id === track.video_id);
      if (v2) video.src = `/media/videos/${v2.filename}`;
    }
    const overlay = $("previewOverlay");
    video.onloadeddata = () => {
      const idx = activeLyricIndex(state.previewLines, video.currentTime, state.offset);
      renderOverlay(overlay, state.previewLines, idx);
    };
    video.ontimeupdate = () => {
      const idx = activeLyricIndex(state.previewLines, video.currentTime, state.offset);
      renderOverlay(overlay, state.previewLines, idx);
    };
    setStatus("previewStatus", `Previewing draft/track (${track.status}) — edit lyrics below to perfect timing/text`);
    await resumeAlignJob(trackId);
  } catch (e) {
    setStatus("previewStatus", e.message, true);
    $("trackLyricsEdit").classList.add("hidden");
  }
  await refreshTracks();
}

// Offset controls
function setOffset(val) {
  state.offset = Number(val) || 0;
  $("offsetRange").value = String(state.offset);
  $("offsetNum").value = String(state.offset);
  $("offsetVal").textContent = state.offset.toFixed(1);
  const video = $("previewVideo");
  const idx = activeLyricIndex(state.previewLines, video.currentTime, state.offset);
  renderOverlay($("previewOverlay"), state.previewLines, idx);
}
$("offsetRange").addEventListener("input", (e) => setOffset(e.target.value));
$("offsetNum").addEventListener("input", (e) => setOffset(e.target.value));

const previewVideo = $("previewVideo");
const btnPrevPlayPause = $("btnPrevPlayPause");

function syncPrevPlayPauseLabel() {
  const paused = previewVideo.paused;
  btnPrevPlayPause.textContent = paused ? "▶" : "⏸";
  btnPrevPlayPause.setAttribute("aria-label", paused ? "Play" : "Pause");
  btnPrevPlayPause.title = paused ? "Play" : "Pause";
}
btnPrevPlayPause.addEventListener("click", () => {
  if (previewVideo.paused) previewVideo.play();
  else previewVideo.pause();
});
previewVideo.addEventListener("play", syncPrevPlayPauseLabel);
previewVideo.addEventListener("pause", syncPrevPlayPauseLabel);
previewVideo.addEventListener("ended", syncPrevPlayPauseLabel);
syncPrevPlayPauseLabel();

function seekToLyricLine(direction) {
  const target = lyricSkipTarget(
    state.previewLines,
    previewVideo.currentTime,
    state.offset,
    direction
  );
  if (target == null) {
    setStatus(
      "previewStatus",
      "No timed lyric line to skip to (need timestamps in lyrics).",
      true
    );
    return;
  }
  previewVideo.currentTime = target;
  const idx = activeLyricIndex(state.previewLines, previewVideo.currentTime, state.offset);
  renderOverlay($("previewOverlay"), state.previewLines, idx);
}

$("btnSkipLyricBack").addEventListener("click", () => seekToLyricLine(-1));
$("btnSkipLyricFwd").addEventListener("click", () => seekToLyricLine(1));

$("previewVol").addEventListener("input", (e) => {
  previewVideo.volume = parseFloat(e.target.value);
});
bindSeekTimeline(
  previewVideo,
  $("previewSeek"),
  $("previewTimeCurrent"),
  $("previewTimeRemaining")
);

function stopAlignPoll() {
  if (state.alignTimer) {
    clearInterval(state.alignTimer);
    state.alignTimer = null;
  }
}

function setAlignProgress(pct) {
  const fill = $("alignProgressFill");
  if (fill) fill.style.width = `${Math.max(0, Math.min(100, pct || 0))}%`;
}

function alignBusy(busy) {
  const btn = $("btnAutoTime");
  if (btn) btn.disabled = !!busy;
  const sel = $("alignerSelect");
  if (sel) sel.disabled = !!busy;
}

const ALIGNER_STORAGE = "karaoke.alignerChoice";

function fillAlignerSelect(whisper) {
  const sel = $("alignerSelect");
  if (!sel) return;
  const prev = sel.value || localStorage.getItem(ALIGNER_STORAGE) || "";
  const options = (whisper && whisper.options) || [];
  sel.innerHTML = "";
  if (!options.length) {
    sel.appendChild(new Option("Whisper (worker default)", "whisper"));
    return;
  }
  for (const opt of options) {
    if (!opt || !opt.id) continue;
    const el = new Option(opt.label || opt.id, opt.id);
    el.disabled = opt.available === false;
    sel.appendChild(el);
  }
  const ids = [...sel.options].map((o) => o.value);
  if (prev && ids.includes(prev) && !sel.querySelector(`[value="${prev}"]`)?.disabled) {
    sel.value = prev;
  } else {
    const firstOk = options.find((o) => o.available !== false);
    if (firstOk) sel.value = firstOk.id;
  }
}

function selectedAlignerPayload() {
  const raw = $("alignerSelect")?.value || "whisper";
  localStorage.setItem(ALIGNER_STORAGE, raw);
  if (raw === "whisperx" || raw === "x") return { aligner: "whisperx" };
  if (raw.startsWith("whisper:")) {
    return { aligner: "whisper", model: raw.slice("whisper:".length) };
  }
  return { aligner: "whisper" };
}

function takeProposedFromJob(job) {
  const proposed = job && Array.isArray(job.proposed) ? job.proposed : [];
  state.proposedLines = proposed;
  if (job && job.id) state.alignJobId = job.id;
  if (proposed.length && job.status === "done") {
    setLyricsSource("proposed");
  } else {
    syncLyricsSourceBar();
  }
}

function applyAlignJob(job) {
  if (!job) return job;
  setAlignProgress(job.progress || 0);
  const active = job.status === "queued" || job.status === "extracting" || job.status === "aligning";
  alignBusy(active);
  if (job.status === "done") {
    takeProposedFromJob(job);
    setStatus(
      "previewStatus",
      job.message || "Proposed times ready. Switch overlay to compare, then Apply.",
      false,
      true
    );
  } else if (job.status === "applied") {
    state.proposedLines = [];
    syncLyricsSourceBar();
    setStatus("previewStatus", job.message || "Proposed times applied.", false, true);
  } else if (job.status === "error") {
    setStatus("previewStatus", job.message || "Whisper alignment failed", true);
  } else {
    setStatus("previewStatus", `${job.status}: ${job.message || ""}`);
  }
  return job;
}

function pollAlign(jobId) {
  stopAlignPoll();
  state.alignTimer = setInterval(async () => {
    try {
      const job = await api(`/api/align/${jobId}`);
      applyAlignJob(job);
      if (job.status === "done" || job.status === "applied") {
        stopAlignPoll();
      } else if (job.status === "error") {
        stopAlignPoll();
      }
    } catch (e) {
      stopAlignPoll();
      alignBusy(false);
      setStatus("previewStatus", e.message, true);
    }
  }, 1000);
}

async function resumeAlignJob(trackId) {
  stopAlignPoll();
  setAlignProgress(0);
  try {
    const job = await api(`/api/tracks/${trackId}/align`);
    applyAlignJob(job);
    if (job.status === "queued" || job.status === "extracting" || job.status === "aligning") {
      pollAlign(job.id);
    }
  } catch (e) {
    // 404 = this track has never been auto-timed
    if (e.status !== 404) setStatus("previewStatus", e.message, true);
    alignBusy(false);
  }
}

$("btnLyricsExisting")?.addEventListener("click", () => setLyricsSource("existing"));
$("btnLyricsProposed")?.addEventListener("click", () => {
  if (!(state.proposedLines || []).length) {
    setStatus("previewStatus", "No proposed API lyrics yet. Run Auto-time first.", true);
    return;
  }
  setLyricsSource("proposed");
});
$("btnApplyProposed")?.addEventListener("click", async () => {
  if (!state.alignJobId) {
    setStatus("previewStatus", "No proposed result to apply.", true);
    return;
  }
  try {
    const data = await api(`/api/align/${state.alignJobId}/apply`, { method: "POST", body: {} });
    const job = data.job || {};
    const lines = job.proposed || state.proposedLines || [];
    state.existingLines = lines;
    state.proposedLines = [];
    state.lyricsSource = "existing";
    fillLyricsEditors(lines);
    applyPreviewLines(lines);
    setOffset(0);
    syncLyricsSourceBar();
    setStatus("previewStatus", job.message || "Applied proposed times to existing lyrics.", false, true);
    await refreshTracks();
    await refreshLyrics();
  } catch (e) {
    setStatus("previewStatus", e.message, true);
  }
});

$("btnAutoTime").addEventListener("click", async () => {
  if (!state.selectedTrackId) {
    setStatus("previewStatus", "Select a track first.", true);
    return;
  }
  if (state.whisper && state.whisper.configured === false) {
    setStatus(
      "previewStatus",
      "WHISPER_URL is not set. Start the worker on the other PC and export WHISPER_URL.",
      true
    );
    return;
  }
  alignBusy(true);
  setAlignProgress(0);
  setStatus("previewStatus", "Starting Whisper alignment…");
  try {
    const data = await api(`/api/tracks/${state.selectedTrackId}/align`, {
      method: "POST",
      body: selectedAlignerPayload(),
    });
    applyAlignJob(data.job);
    if (data.job && data.job.id) pollAlign(data.job.id);
  } catch (e) {
    alignBusy(false);
    setStatus("previewStatus", e.message, true);
  }
});

$("btnSaveOffset").addEventListener("click", async () => {
  if (!state.selectedTrackId) {
    setStatus("previewStatus", "Select a track first.", true);
    return;
  }
  try {
    await api(`/api/tracks/${state.selectedTrackId}`, {
      method: "PUT",
      body: { offset: state.offset },
    });
    setStatus("previewStatus", `Offset saved: ${state.offset.toFixed(1)}s`, false, true);
    await refreshTracks();
  } catch (e) {
    setStatus("previewStatus", e.message, true);
  }
});

$("btnComplete").addEventListener("click", async () => {
  if (!state.selectedTrackId) {
    setStatus("previewStatus", "Select a track first.", true);
    return;
  }
  try {
    await api(`/api/tracks/${state.selectedTrackId}`, {
      method: "PUT",
      body: { offset: state.offset, status: "completed" },
    });
    setStatus("previewStatus", "Track marked Completed. Visible to users — check step 4.", false, true);
    await refreshTracks();
  } catch (e) {
    setStatus("previewStatus", e.message, true);
  }
});

$("btnVideoDeleteMode").addEventListener("click", () => {
  state.videoDeleteMode = !state.videoDeleteMode;
  if (!state.videoDeleteMode) state.videoDeleteChecked.clear();
  refreshVideos();
});
$("btnRemoveVideos").addEventListener("click", () => removeCheckedVideos());

$("btnLyricsDeleteMode").addEventListener("click", () => {
  state.lyricsDeleteMode = !state.lyricsDeleteMode;
  if (!state.lyricsDeleteMode) state.lyricsDeleteChecked.clear();
  refreshLyrics();
});
$("btnRemoveLyrics").addEventListener("click", () => removeCheckedLyrics());

$("btnDeleteMode").addEventListener("click", () => {
  state.deleteMode = !state.deleteMode;
  if (!state.deleteMode) state.deleteChecked.clear();
  refreshTracks();
});

$("btnRemoveTrack").addEventListener("click", () => {
  removeCheckedTracks();
});

// --- Step 4: user preview (completed only, same API as User app) ---
async function refreshUserPreviewList() {
  const root = $("userPreviewCards");
  if (!root) return;
  try {
    const data = await api("/api/tracks?status=completed");
    const tracks = data.tracks || [];
    if (!tracks.length) {
      root.innerHTML = `<p class="muted">No completed tracks yet. Mark a track Completed in step 3.</p>`;
      return;
    }
    root.innerHTML = tracks
      .map(
        (t) => `<div class="track-card ${t.id === state.userPreviewTrackId ? "selected-card" : ""}" data-id="${escapeHtml(t.id)}">
          <h3>${escapeHtml(t.title)}</h3>
          <p>${escapeHtml(t.artist || "Unknown artist")}</p>
        </div>`
      )
      .join("");
    root.querySelectorAll(".track-card").forEach((card) => {
      card.addEventListener("click", () => playUserPreview(card.dataset.id));
    });
  } catch (e) {
    setStatus("userPreviewListStatus", e.message, true);
  }
}

function clearUserPreview() {
  state.userPreviewTrackId = null;
  state.userPreviewLines = [];
  state.userPreviewOffset = 0;
  const v = $("userPreviewVideo");
  v.pause();
  v.removeAttribute("src");
  v.load();
  $("userPreviewTitle").textContent = "Select a completed track";
  $("userPreviewOverlay").innerHTML = `<div class="line">User view overlay</div>`;
  setStatus("userPreviewStatus", "");
}

async function playUserPreview(trackId) {
  setStatus("userPreviewStatus", "Loading user view…");
  try {
    // Same endpoint users use — enforces Completed-only
    const data = await api(`/api/tracks/${trackId}/playback`);
    state.userPreviewTrackId = trackId;
    state.userPreviewLines = data.lyrics.lines || [];
    state.userPreviewOffset = data.offset || 0;
    $("userPreviewTitle").textContent = `${data.track.title} – ${data.track.artist || ""}`;
    const video = $("userPreviewVideo");
    video.src = data.video.url;
    video.load();
    const idx = activeLyricIndex(state.userPreviewLines, 0, state.userPreviewOffset);
    renderOverlay($("userPreviewOverlay"), state.userPreviewLines, idx);
    await video.play().catch(() => {});
    setStatus("userPreviewStatus", "Playing as users would see it", false, true);
    await refreshUserPreviewList();
  } catch (e) {
    setStatus("userPreviewStatus", e.message, true);
  }
}

const userPreviewVideo = $("userPreviewVideo");
const btnUserPreviewPlayPause = $("btnUserPreviewPlayPause");

function syncUserPreviewPlayPause() {
  const paused = userPreviewVideo.paused;
  btnUserPreviewPlayPause.textContent = paused ? "▶" : "⏸";
  btnUserPreviewPlayPause.setAttribute("aria-label", paused ? "Play" : "Pause");
  btnUserPreviewPlayPause.title = paused ? "Play" : "Pause";
}
btnUserPreviewPlayPause.addEventListener("click", () => {
  if (userPreviewVideo.paused) userPreviewVideo.play();
  else userPreviewVideo.pause();
});
userPreviewVideo.addEventListener("play", syncUserPreviewPlayPause);
userPreviewVideo.addEventListener("pause", syncUserPreviewPlayPause);
userPreviewVideo.addEventListener("ended", syncUserPreviewPlayPause);
syncUserPreviewPlayPause();

userPreviewVideo.addEventListener("timeupdate", () => {
  const idx = activeLyricIndex(
    state.userPreviewLines,
    userPreviewVideo.currentTime,
    state.userPreviewOffset
  );
  renderOverlay($("userPreviewOverlay"), state.userPreviewLines, idx);
});
userPreviewVideo.addEventListener("seeked", () => {
  const idx = activeLyricIndex(
    state.userPreviewLines,
    userPreviewVideo.currentTime,
    state.userPreviewOffset
  );
  renderOverlay($("userPreviewOverlay"), state.userPreviewLines, idx);
});

$("userPreviewVol").addEventListener("input", (e) => {
  userPreviewVideo.volume = parseFloat(e.target.value);
});
userPreviewVideo.volume = 0.8;
bindSeekTimeline(
  userPreviewVideo,
  $("userPreviewSeek"),
  $("userPreviewTimeCurrent"),
  $("userPreviewTimeRemaining")
);

function setStatus(id, msg, isError = false, isOk = false) {
  const el = $(id);
  if (!el) return;
  el.textContent = msg;
  el.classList.toggle("error", !!isError);
  el.classList.toggle("ok", !!isOk && !isError);
}

// Init
(async function init() {
  try {
    const health = await api("/api/health");
    state.whisper = health.whisper || null;
    fillAlignerSelect(state.whisper);
    if (state.whisper && state.whisper.whisperx === false && state.whisper.whisperx_error) {
      console.warn(state.whisper.whisperx_error);
    }
    const btn = $("btnAutoTime");
    if (btn && state.whisper && state.whisper.configured === false) {
      btn.title = "WHISPER_URL is not set on the karaoke server";
    } else if (btn && state.whisper && state.whisper.reachable === false) {
      btn.title = "Whisper worker is configured but not reachable right now";
    }
    await refreshVideos();
    await refreshLyrics();
    await refreshTracks();
  } catch (e) {
    setStatus("dlStatus", "Cannot reach server: " + e.message, true);
  }
})();
