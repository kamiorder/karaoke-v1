/** Shared helpers for Admin and User UIs */

import { applyCues, isCueLine, voicePalette, voicesKey } from "./cues.js";

export { applyCues, formatVoices, isCueLine, voicePalette, voicesKey } from "./cues.js";

export async function api(path, options = {}) {
  const opts = { ...options };
  opts.headers = { ...(options.headers || {}) };
  if (opts.body && typeof opts.body === "object" && !(opts.body instanceof FormData)) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(opts.body);
  }
  const res = await fetch(path, opts);
  let data = null;
  const text = await res.text();
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = { error: text || "Invalid response" };
  }
  if (!res.ok) {
    const err = new Error((data && data.error) || res.statusText || "Request failed");
    err.status = res.status;
    err.data = data;
    throw err;
  }
  return data;
}

export function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

/**
 * Format seconds as m:ss.mmm or h:mm:ss.mmm (includes milliseconds).
 */
export function formatTime(sec) {
  if (!Number.isFinite(sec) || sec < 0) sec = 0;
  const totalMs = Math.floor(sec * 1000);
  const h = Math.floor(totalMs / 3600000);
  const m = Math.floor((totalMs % 3600000) / 60000);
  const s = Math.floor((totalMs % 60000) / 1000);
  const ms = totalMs % 1000;
  const mm = h > 0 ? String(m).padStart(2, "0") : String(m);
  const ss = String(s).padStart(2, "0");
  const mmm = String(ms).padStart(3, "0");
  return h > 0 ? `${h}:${mm}:${ss}.${mmm}` : `${mm}:${ss}.${mmm}`;
}

/**
 * Keep seek bar + current / remaining time labels in sync with a video element.
 * Times include milliseconds (m:ss.mmm). Remaining has a leading minus, like VLC.
 */
export function bindSeekTimeline(video, seek, currentEl, remainingEl) {
  let rafId = 0;

  const update = () => {
    const dur = Number.isFinite(video.duration) ? video.duration : 0;
    const cur = Number.isFinite(video.currentTime) ? video.currentTime : 0;
    if (seek && !seek.matches(":active") && dur > 0) {
      seek.value = String((cur / dur) * 100);
    } else if (seek && dur <= 0) {
      seek.value = "0";
    }
    if (currentEl) currentEl.textContent = formatTime(cur);
    if (remainingEl) {
      const left = dur > 0 ? Math.max(0, dur - cur) : 0;
      remainingEl.textContent = dur > 0 ? `-${formatTime(left)}` : "-0:00.000";
    }
  };

  const tick = () => {
    update();
    if (!video.paused && !video.ended) {
      rafId = requestAnimationFrame(tick);
    } else {
      rafId = 0;
    }
  };

  const startSmooth = () => {
    if (!rafId) rafId = requestAnimationFrame(tick);
  };
  const stopSmooth = () => {
    if (rafId) {
      cancelAnimationFrame(rafId);
      rafId = 0;
    }
    update();
  };

  video.addEventListener("timeupdate", update);
  video.addEventListener("seeked", update);
  video.addEventListener("loadedmetadata", update);
  video.addEventListener("durationchange", update);
  video.addEventListener("ended", stopSmooth);
  video.addEventListener("play", startSmooth);
  video.addEventListener("pause", stopSmooth);

  if (seek) {
    seek.addEventListener("input", () => {
      if (!video.duration) return;
      video.currentTime = (parseFloat(seek.value) / 100) * video.duration;
      update();
    });
  }

  update();
  if (!video.paused && !video.ended) startSmooth();
  return { update };
}

/**
 * Find active lyric index for time t (seconds), applying offset.
 * lines: [{time, text}], offset: number (seconds added to line times)
 * Active when t >= line.time + offset
 */
export function activeLyricIndex(lines, t, offset = 0) {
  let idx = -1;
  for (let i = 0; i < lines.length; i++) {
    if (lines[i].cue || isCueLine(lines[i].text)) continue;
    const lt = lines[i].time;
    if (lt == null) continue;
    if (t >= lt + offset) idx = i;
    else break;
  }
  return idx;
}

/**
 * Timed lyric cue times in video clock (line.time + offset), sorted ascending.
 * @returns {{ index: number, time: number, text: string }[]}
 */
export function timedLyricCues(lines, offset = 0) {
  const cues = [];
  for (let i = 0; i < (lines || []).length; i++) {
    if (lines[i].cue || isCueLine(lines[i].text)) continue;
    const lt = lines[i].time;
    if (lt == null || !Number.isFinite(lt)) continue;
    cues.push({ index: i, time: lt + offset, text: lines[i].text || "" });
  }
  cues.sort((a, b) => a.time - b.time);
  return cues;
}

/**
 * Target seek time for lyric skip.
 * direction > 0 → next line timestamp; < 0 → previous (or restart current if >1s into it).
 * Returns null if no timed cue available.
 */
export function lyricSkipTarget(lines, currentTime, offset = 0, direction = 1) {
  const cues = timedLyricCues(lines, offset);
  if (!cues.length) return null;
  const t = Number.isFinite(currentTime) ? currentTime : 0;
  const eps = 0.05;

  if (direction > 0) {
    const next = cues.find((c) => c.time > t + eps);
    return next ? Math.max(0, next.time) : null;
  }

  // Backward: restart current line if well into it; else go to previous line
  let active = -1;
  for (let i = 0; i < cues.length; i++) {
    if (t + eps >= cues[i].time) active = i;
    else break;
  }
  if (active < 0) return Math.max(0, cues[0].time);
  if (t - cues[active].time > 1.0) return Math.max(0, cues[active].time);
  if (active > 0) return Math.max(0, cues[active - 1].time);
  return Math.max(0, cues[0].time);
}

/**
 * Render a small window of lyrics around the active line into overlayEl.
 */
function nearestSingable(lines, from, dir) {
  let i = from + dir;
  while (i >= 0 && i < lines.length) {
    if (!lines[i].cue && !isCueLine(lines[i].text)) return i;
    i += dir;
  }
  return -1;
}

function voiceChipsHtml(voices, palette, extraClass = "") {
  const names = voices || [];
  if (!names.length) return "";
  const chips = names
    .map((name) => {
      const info = palette.get(name);
      const color = info?.color || "#fde68a";
      const crowd = info?.crowd ? " is-crowd" : "";
      return `<span class="voice-chip${crowd}" style="--voice:${color}">${escapeHtml(name)}</span>`;
    })
    .join("");
  return `<div class="voice-tag ${extraClass}">${chips}</div>`;
}

function lineVoiceStyle(line, palette) {
  const names = line?.voices || [];
  if (!names.length) return "";
  const c1 = palette.get(names[0])?.color;
  const c2 = names[1] ? palette.get(names[1])?.color : null;
  if (!c1) return "";
  return `--voice:${c1}${c2 ? `;--voice-2:${c2}` : ""}`;
}

function overlayLineHtml(line, cls, palette, showChips) {
  const kind = line?.voice_kind || "";
  const style = lineVoiceStyle(line, palette);
  const chips = showChips ? voiceChipsHtml(line?.voices, palette) : "";
  return `<div class="line ${cls}${kind ? ` is-${kind}` : ""}"${style ? ` style="${style}"` : ""}>${chips}${escapeHtml(line?.text || "")}</div>`;
}

/**
 * Render lyrics around the active line. Voice colors come from this song’s
 * [bracket] names and update only when the line or singer changes.
 */
export function renderOverlay(overlayEl, lines, activeIndex) {
  if (!overlayEl) return;
  const annotated = applyCues(lines || []);
  if (!annotated.length) {
    overlayEl.innerHTML = `<div class="line active">No lyrics</div>`;
    overlayEl.dataset.stamp = "";
    return;
  }
  const palette = voicePalette(annotated);
  let html = "";
  let nowLine = null;
  if (activeIndex < 0) {
    const firstIdx = annotated.findIndex((l) => l.time != null && !l.cue && !isCueLine(l.text));
    nowLine = firstIdx >= 0 ? annotated[firstIdx] : annotated.find((l) => !l.cue) || annotated[0];
    html = overlayLineHtml(nowLine, "next", palette, false);
  } else {
    nowLine = annotated[activeIndex] || null;
    const prev = nearestSingable(annotated, activeIndex, -1);
    const next = nearestSingable(annotated, activeIndex, 1);
    if (prev >= 0) html += overlayLineHtml(annotated[prev], "prev", palette, false);
    html += overlayLineHtml(nowLine, "active", palette, false);
    if (next >= 0) html += overlayLineHtml(annotated[next], "next", palette, false);
  }

  const key = voicesKey(nowLine?.voices);
  const stamp = `${activeIndex}|${key}|${nowLine?.text || ""}`;
  const switched = overlayEl.dataset.voiceKey !== key;
  if (overlayEl.dataset.stamp === stamp && !switched) return;
  overlayEl.dataset.stamp = stamp;
  overlayEl.dataset.voiceKey = key;

  const now = voiceChipsHtml(
    nowLine?.voices,
    palette,
    `overlay-now${nowLine?.voice_kind ? ` is-${nowLine.voice_kind}` : ""}${switched ? " voice-switch" : ""}`
  );
  overlayEl.innerHTML = `${now}${html}`;
}

export function bindPlayerControls({
  video,
  overlay,
  lines,
  getOffset,
  btnPlayPause,
  volume,
  seek,
  currentEl,
  remainingEl,
}) {
  const timeline = bindSeekTimeline(video, seek, currentEl, remainingEl);

  const update = () => {
    const offset = typeof getOffset === "function" ? getOffset() : 0;
    const idx = activeLyricIndex(lines, video.currentTime, offset);
    renderOverlay(overlay, lines, idx);
    timeline.update();
  };

  const syncLabel = () => {
    if (!btnPlayPause) return;
    const paused = video.paused;
    btnPlayPause.textContent = paused ? "▶" : "⏸";
    btnPlayPause.setAttribute("aria-label", paused ? "Play" : "Pause");
    btnPlayPause.title = paused ? "Play" : "Pause";
  };

  video.addEventListener("timeupdate", update);
  video.addEventListener("seeked", update);
  video.addEventListener("play", syncLabel);
  video.addEventListener("pause", syncLabel);
  video.addEventListener("ended", syncLabel);

  if (btnPlayPause) {
    btnPlayPause.addEventListener("click", () => {
      if (video.paused) video.play();
      else video.pause();
    });
    syncLabel();
  }
  if (volume) {
    video.volume = parseFloat(volume.value || "0.8");
    volume.addEventListener("input", () => {
      video.volume = parseFloat(volume.value);
    });
  }

  update();
  return { update };
}
