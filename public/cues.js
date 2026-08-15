/** Square-bracket cues: who sings the following lines. Keep in sync with backend/cues.py. */

const LRC = /^\[(\d{1,2}):(\d{2})(?:\.(\d{1,3}))?\]/;
const BRACKETS = /^\[(.+)\]$/;
const SECTION =
  /^(intro|verse|pre-?chorus|chorus|post-?chorus|bridge|outro|hook|refrain|interlude|breakdown|drop|instrumental|inst|solo|spoken|skit|ending|coda|middle\s*8)(\s+\d+)?$/i;
const CROWD = new Set([
  "all",
  "crowd",
  "everyone",
  "everybody",
  "audience",
  "both",
  "all together",
  "everybody sing",
  "sing along",
]);

export function isCueLine(text) {
  const s = String(text || "").trim();
  const m = s.match(BRACKETS);
  if (!m) return false;
  const inner = m[1].trim();
  if (!inner) return false;
  if (/^\d{1,2}:\d{2}/.test(inner)) return false;
  return true;
}

export function isSectionLabel(text) {
  return SECTION.test(String(text || "").trim());
}

export function splitVoices(raw) {
  return String(raw || "")
    .split(/\s*,\s*/)
    .map((p) => p.trim())
    .filter(Boolean);
}

export function voiceKind(voices) {
  const list = voices || [];
  if (!list.length) return null;
  if (list.some((v) => CROWD.has(String(v).toLowerCase().trim()))) return "crowd";
  return "parts";
}

export function parseCue(text) {
  const s = String(text || "").trim();
  const m = s.match(BRACKETS);
  if (!m) return { section: null, voices: [] };
  const inner = m[1].trim();
  if (inner.includes(":")) {
    const idx = inner.indexOf(":");
    return {
      section: inner.slice(0, idx).trim() || null,
      voices: splitVoices(inner.slice(idx + 1)),
    };
  }
  if (isSectionLabel(inner)) return { section: inner, voices: [] };
  return { section: null, voices: splitVoices(inner) };
}

export function applyCues(lines) {
  let section = null;
  let voices = [];
  return (lines || []).map((raw) => {
    const text = raw && typeof raw === "object" ? String(raw.text || "") : String(raw ?? "");
    const time = raw && typeof raw === "object" ? raw.time : null;
    const item = {
      time,
      text,
      cue: false,
      section,
      voices: [...voices],
      voice_kind: voiceKind(voices),
    };
    if (!isCueLine(text)) return item;
    const parsed = parseCue(text);
    if (parsed.section != null) {
      section = parsed.section;
      if (!parsed.voices.length) voices = [];
    }
    if (parsed.voices.length) voices = [...parsed.voices];
    item.cue = true;
    item.time = null;
    item.section = section;
    item.voices = [...voices];
    item.voice_kind = voiceKind(voices);
    return item;
  });
}

export function formatVoices(voices) {
  return (voices || []).join(" · ");
}

export function isCrowdVoice(voices) {
  return voiceKind(voices) === "crowd";
}

export const VOICE_COLORS = [
  "#fbbf24",
  "#38bdf8",
  "#f472b6",
  "#a78bfa",
  "#fb923c",
  "#22d3ee",
  "#e879f9",
  "#4ade80",
];
export const CROWD_COLOR = "#86efac";

/** Stable colors for whatever names this song’s [brackets] introduced. */
export function voicePalette(lines) {
  const map = new Map();
  let n = 0;
  for (const line of lines || []) {
    for (const raw of line.voices || []) {
      const name = String(raw || "").trim();
      if (!name || map.has(name)) continue;
      const crowd = CROWD.has(name.toLowerCase());
      map.set(name, {
        name,
        crowd,
        color: crowd ? CROWD_COLOR : VOICE_COLORS[n++ % VOICE_COLORS.length],
      });
    }
  }
  return map;
}

export function voicesKey(voices) {
  return (voices || []).join("|");
}
