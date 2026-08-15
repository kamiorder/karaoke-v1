"""Square-bracket lyric cues: who sings, and which section.

Genius (and karaoke charts) use a full line like:

    [Verse 1: Ruka, Asa]
    [Chorus]
    [All]
    [Crowd]

These are not sung. They apply to the lines that follow until the next cue.
A later karaoke display can restyle parts from `voices` / `voice_kind`.
"""

from __future__ import annotations

import re
from typing import Any

# LRC timestamps: [01:23.45]text — not a singer cue.
_LRC = re.compile(r"^\[(\d{1,2}):(\d{2})(?:\.(\d{1,3}))?\]")
_BRACKETS = re.compile(r"^\[(.+)\]$")
_SECTION = re.compile(
    r"^(intro|verse|pre-?chorus|chorus|post-?chorus|bridge|outro|hook|refrain|"
    r"interlude|breakdown|drop|instrumental|inst|solo|spoken|skit|ending|coda|"
    r"middle\s*8)(\s+\d+)?$",
    re.I,
)
_CROWD = frozenset(
    {
        "all",
        "crowd",
        "everyone",
        "everybody",
        "audience",
        "both",
        "all together",
        "everybody sing",
        "sing along",
    }
)


def is_lrc_prefix(text: str) -> bool:
    return bool(_LRC.match((text or "").strip()))


def is_cue_line(text: str) -> bool:
    s = (text or "").strip()
    m = _BRACKETS.match(s)
    if not m:
        return False
    inner = m.group(1).strip()
    if not inner:
        return False
    # [01:23.45] or [01:23.45]lyric
    if re.match(r"^\d{1,2}:\d{2}", inner):
        return False
    return True


def is_section_label(text: str) -> bool:
    return bool(_SECTION.match((text or "").strip()))


def split_voices(raw: str) -> list[str]:
    """Split 'Ruka & Asa, Asa' → ['Ruka & Asa', 'Asa']. Keep '&' groups intact."""
    out: list[str] = []
    for part in re.split(r"\s*,\s*", raw or ""):
        name = part.strip()
        if name:
            out.append(name)
    return out


def voice_kind(voices: list[str]) -> str | None:
    if not voices:
        return None
    if any(v.lower().strip() in _CROWD for v in voices):
        return "crowd"
    return "parts"


def parse_cue(text: str) -> dict[str, Any]:
    """Parse a `[...]` line into {section, voices}."""
    s = (text or "").strip()
    m = _BRACKETS.match(s)
    if not m:
        return {"section": None, "voices": []}
    inner = m.group(1).strip()
    if ":" in inner:
        left, right = inner.split(":", 1)
        return {
            "section": left.strip() or None,
            "voices": split_voices(right),
        }
    if is_section_label(inner):
        return {"section": inner, "voices": []}
    return {"section": None, "voices": split_voices(inner)}


def apply_cues(lines: list[dict] | None) -> list[dict]:
    """Stamp cue / section / voices onto a copy of `lines`. Cue rows stay untimed."""
    section: str | None = None
    voices: list[str] = []
    out: list[dict] = []
    for raw in lines or []:
        if isinstance(raw, dict):
            text = str(raw.get("text") or "")
            time = raw.get("time")
        else:
            text = str(raw)
            time = None
        item: dict[str, Any] = {
            "time": time,
            "text": text,
            "cue": False,
            "section": section,
            "voices": list(voices),
            "voice_kind": voice_kind(voices),
        }
        if is_cue_line(text):
            parsed = parse_cue(text)
            if parsed["section"] is not None:
                section = parsed["section"]
                if not parsed["voices"]:
                    voices = []
            if parsed["voices"]:
                voices = list(parsed["voices"])
            item["cue"] = True
            item["time"] = None
            item["section"] = section
            item["voices"] = list(voices)
            item["voice_kind"] = voice_kind(voices)
        out.append(item)
    return out
