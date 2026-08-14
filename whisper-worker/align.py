"""Align official Genius lyric lines to Whisper word timestamps.

Never rewrites line text. Section headers like [Chorus] stay untimed.
Repeated choruses are handled by walking the word stream in order.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any

_SECTION = re.compile(r"^\[.*\]$")
_TOKEN = re.compile(r"[a-z0-9]+")

# First window at/above this ratio is accepted (earliest match wins).
_MIN_RATIO = 0.55


def is_section_header(text: str) -> bool:
    return bool(_SECTION.match((text or "").strip()))


def _strip_apostrophes(text: str) -> str:
    return re.sub(r"['’`]", "", text or "")


def normalize_token(word: str) -> str:
    return "".join(_TOKEN.findall(_strip_apostrophes(word).lower()))


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(_strip_apostrophes(text).lower()) if t]


def _norm_words(words: list[dict]) -> list[dict]:
    out: list[dict] = []
    for w in words:
        if not isinstance(w, dict):
            continue
        token = normalize_token(str(w.get("word") or ""))
        if not token:
            continue
        try:
            start = float(w.get("start"))
        except (TypeError, ValueError):
            continue
        end = w.get("end")
        try:
            end_f = float(end) if end is not None else start
        except (TypeError, ValueError):
            end_f = start
        out.append({"word": token, "start": start, "end": end_f})
    return out


def _ratio(a: list[str], b: list[str]) -> float:
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def find_line(
    words: list[dict],
    cursor: int,
    tokens: list[str],
    min_ratio: float = _MIN_RATIO,
) -> tuple[int, int, float] | None:
    """Return (start_index, end_index_exclusive, start_time) for the next match."""
    if not tokens or cursor >= len(words):
        return None
    n = len(tokens)
    remaining = len(words) - cursor
    for i in range(remaining):
        best_ratio = -1.0
        best_wlen = n
        for wlen in range(max(1, n - 2), n + 5):
            window = words[cursor + i : cursor + i + wlen]
            if not window:
                continue
            wtoks = [w["word"] for w in window]
            r = _ratio(tokens, wtoks)
            if r > best_ratio:
                best_ratio = r
                best_wlen = len(window)
        if best_ratio >= min_ratio:
            start_i = cursor + i
            end_i = start_i + best_wlen
            return start_i, end_i, float(words[start_i]["start"])
    return None


def spread_over_words(lines: list[dict], words: list[dict]) -> list[dict]:
    """Assign singable lines evenly from first word start to last word end."""
    if not words:
        return lines
    t0 = float(words[0]["start"])
    t1 = float(words[-1].get("end") or words[-1]["start"])
    if t1 <= t0:
        t1 = t0 + max(len(lines), 1) * 2.0
    singable = [
        l
        for l in lines
        if not is_section_header(str(l.get("text") or "")) and tokenize(str(l.get("text") or ""))
    ]
    if not singable:
        return lines
    step = (t1 - t0) / max(len(singable), 1)
    for i, line in enumerate(singable):
        if line.get("time") is None:
            line["time"] = round(t0 + i * step, 3)
    return lines


def interpolate_unmatched(lines: list[dict]) -> list[dict]:
    """Fill unmatched singable lines between two timed neighbors. Headers stay None."""
    n = len(lines)
    for i, line in enumerate(lines):
        if line.get("time") is not None:
            continue
        if is_section_header(str(line.get("text") or "")):
            continue
        prev_i = None
        next_i = None
        for j in range(i - 1, -1, -1):
            if lines[j].get("time") is not None:
                prev_i = j
                break
        for j in range(i + 1, n):
            if lines[j].get("time") is not None:
                next_i = j
                break
        if prev_i is None or next_i is None:
            continue
        gap = [
            k
            for k in range(prev_i + 1, next_i)
            if not is_section_header(str(lines[k].get("text") or ""))
        ]
        if not gap:
            continue
        t0 = float(lines[prev_i]["time"])
        t1 = float(lines[next_i]["time"])
        pos = gap.index(i) + 1
        line["time"] = round(t0 + (t1 - t0) * pos / (len(gap) + 1), 3)
    return lines


def align_lines(lines: list[dict], words: list[dict]) -> dict[str, Any]:
    """
    Stamp times onto a copy of `lines` using Whisper words.

    Returns {lines, matched, unmatched} where unmatched counts singable lines
    that never matched a word window (before interpolation).
    """
    official = []
    for raw in lines or []:
        if isinstance(raw, dict):
            official.append({"text": str(raw.get("text") or ""), "time": None})
        else:
            official.append({"text": str(raw), "time": None})

    stream = _norm_words(words or [])
    cursor = 0
    matched = 0
    unmatched = 0

    for line in official:
        text = line["text"]
        if is_section_header(text):
            continue
        tokens = tokenize(text)
        if not tokens:
            continue
        hit = find_line(stream, cursor, tokens)
        if hit is None:
            unmatched += 1
            continue
        _start_i, end_i, start_t = hit
        line["time"] = round(float(start_t), 3)
        cursor = end_i
        matched += 1

    interpolate_unmatched(official)
    method = "match"
    timed_n = sum(1 for l in official if l.get("time") is not None)
    if timed_n == 0 and stream:
        # Token match failed (different wording, language, etc.) — still
        # stamp singable lines across the detected vocal span.
        spread_over_words(official, stream)
        method = "spread"
        timed_n = sum(1 for l in official if l.get("time") is not None)
    return {
        "lines": official,
        "matched": matched,
        "unmatched": unmatched,
        "method": method,
        "timed": timed_n,
    }
