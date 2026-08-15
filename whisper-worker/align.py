"""Align official Genius lyric lines to Whisper word timestamps.

Never rewrites line text. Section headers like [Chorus] stay untimed.
Repeated choruses are handled by walking the word stream in order.
Backing / parenthetical lines must not steal the next sung line.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any

_SECTION = re.compile(r"^\[.*\]$")
# Latin words plus Japanese/CJK runs so mixed lyrics stay matchable.
_TOKEN = re.compile(r"[a-z0-9]+|[\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff]+")
_VOCABLE = re.compile(r"^(ooh+|oh+|ah+|uh+|hmm+|mm+|la+|na+|yeah|yea|yo|hey|ho+|woo+)$")

# Whisper writes "ooo" / "oh" for backing "Ooh"
_VOCABLE_CANON = {
    "oh": "ooh",
    "ohh": "ooh",
    "ooo": "ooh",
    "oooo": "ooh",
    "oooh": "ooh",
    "oohh": "ooh",
}

# First window at/above this ratio is accepted (earliest match wins).
# Lower than a strict ASR match — sung words are often slightly wrong.
_MIN_RATIO = 0.42
# Second "blur" pass over unused word gaps for unmatched main lines.
_BLUR_RATIO = 0.36
# How many later singable lines can veto a match that jumped into them.
_LOOKAHEAD = 6


def is_section_header(text: str) -> bool:
    return bool(_SECTION.match((text or "").strip()))


def is_parenthetical(text: str) -> bool:
    """Backing-vocal lines: (Ooh, give you up) or vocable-only."""
    s = (text or "").strip()
    if s.startswith("(") and s.endswith(")"):
        return True
    if s.startswith("*") and s.endswith("*"):
        return True
    toks = tokenize(s)
    return bool(toks) and all(_VOCABLE.match(t) for t in toks)


def is_nonsingable(text: str) -> bool:
    if is_section_header(text):
        return True
    return not tokenize(text)


def _strip_apostrophes(text: str) -> str:
    return re.sub(r"['’`]", "", text or "")


def normalize_token(word: str) -> str:
    raw = "".join(_TOKEN.findall(_strip_apostrophes(word).lower()))
    return _VOCABLE_CANON.get(raw, raw)


def tokenize(text: str) -> list[str]:
    out: list[str] = []
    for t in _TOKEN.findall(_strip_apostrophes(text).lower()):
        if not t:
            continue
        out.append(_VOCABLE_CANON.get(t, t))
    return out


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


def _tokens_close(a: str, b: str) -> bool:
    """True when Whisper likely heard the same word, just a bit wrong."""
    if a == b:
        return True
    if not a or not b:
        return False
    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
    if len(shorter) >= 4 and longer.startswith(shorter):
        return True
    if len(a) >= 5 and len(b) >= 5 and a[0] == b[0] and abs(len(a) - len(b)) <= 1:
        # cheap Levenshtein ≤ 1
        i = j = edits = 0
        while i < len(a) and j < len(b):
            if a[i] == b[j]:
                i += 1
                j += 1
                continue
            edits += 1
            if edits > 1:
                return False
            if len(a) > len(b):
                i += 1
            elif len(b) > len(a):
                j += 1
            else:
                i += 1
                j += 1
        edits += (len(a) - i) + (len(b) - j)
        return edits <= 1
    return False


def _fuzzy_score(need: list[str], have: list[str]) -> float:
    """Blurred similarity: exact sequence ratio, or in-order fuzzy F1."""
    if not need or not have:
        return 0.0
    exact = _ratio(need, have)
    j = 0
    hits = 0
    for t in need:
        for k in range(j, len(have)):
            if _tokens_close(t, have[k]):
                hits += 1
                j = k + 1
                break
    coverage = hits / len(need)
    precision = hits / len(have)
    if coverage <= 0 or precision <= 0:
        return exact
    f1 = 2 * coverage * precision / (coverage + precision)
    return max(exact, f1)


def _starts_ok(tokens: list[str], wtoks: list[str], require_first: bool) -> bool:
    if not wtoks:
        return False
    if wtoks[0] == tokens[0] or _tokens_close(wtoks[0], tokens[0]):
        return True
    if require_first:
        return False
    # Allow dropping a leading "I"/"the" — not a suffix match buried later.
    if len(tokens) > 1 and (wtoks[0] == tokens[1] or _tokens_close(wtoks[0], tokens[1])):
        return True
    return False


def find_line(
    words: list[dict],
    cursor: int,
    tokens: list[str],
    min_ratio: float = _MIN_RATIO,
    require_first: bool = False,
    end_limit: int | None = None,
) -> tuple[int, int, float, float] | None:
    """Return (start_index, end_index_exclusive, start_time, ratio) or None."""
    if not tokens or cursor >= len(words):
        return None
    limit = len(words) if end_limit is None else min(end_limit, len(words))
    if cursor >= limit:
        return None
    n = len(tokens)
    remaining = limit - cursor
    for i in range(remaining):
        best_ratio = -1.0
        best_wlen = n
        best_toks: list[str] = []
        for wlen in range(max(1, n - 2), n + 5):
            window = words[cursor + i : min(cursor + i + wlen, limit)]
            if not window:
                continue
            wtoks = [w["word"] for w in window]
            r = _fuzzy_score(tokens, wtoks)
            if r > best_ratio:
                best_ratio = r
                best_wlen = len(window)
                best_toks = wtoks
        if best_ratio < min_ratio or not best_toks:
            continue
        if not _starts_ok(tokens, best_toks, require_first):
            continue
        start_i = cursor + i
        end_i = start_i + best_wlen
        return start_i, end_i, float(words[start_i]["start"]), best_ratio
    return None


def _later_line_owns_span(
    official: list[dict],
    index: int,
    stream: list[dict],
    cursor: int,
    hit: tuple[int, int, float, float],
) -> bool:
    """True if a later official line matches earlier in the same leftover stream.

    Stops backing fragments like "Give you up" from eating the next chorus.
    """
    c_start = hit[0]
    seen = 0
    for j in range(index + 1, len(official)):
        text = str(official[j].get("text") or "")
        if is_nonsingable(text):
            continue
        toks = tokenize(text)
        later = find_line(stream, cursor, toks)
        if later is not None and later[0] < c_start:
            return True
        seen += 1
        if seen >= _LOOKAHEAD:
            break
    return False


def spread_over_words(lines: list[dict], words: list[dict]) -> list[dict]:
    """Assign singable lines evenly from first word start to last word end."""
    if not words:
        return lines
    t0 = float(words[0]["start"])
    t1 = float(words[-1].get("end") or words[-1]["start"])
    if t1 <= t0:
        t1 = t0 + max(len(lines), 1) * 2.0
    singable = [l for l in lines if not is_nonsingable(str(l.get("text") or ""))]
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
        if is_nonsingable(str(line.get("text") or "")):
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
            if not is_nonsingable(str(lines[k].get("text") or ""))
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
    that never matched a word window. Unmatched lines stay untimed so the
    admin can fill them in between correctly timed main lines.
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
    spans: dict[int, tuple[int, int]] = {}

    for i, line in enumerate(official):
        text = line["text"]
        if is_nonsingable(text):
            continue
        tokens = tokenize(text)
        parenthetical = is_parenthetical(text)
        hit = find_line(
            stream,
            cursor,
            tokens,
            min_ratio=0.70 if parenthetical else _MIN_RATIO,
            require_first=parenthetical,
        )
        if hit is not None and _later_line_owns_span(official, i, stream, cursor, hit):
            hit = None
        if hit is None:
            unmatched += 1
            continue
        start_i, end_i, start_t, _ratio_v = hit
        line["time"] = round(float(start_t), 3)
        spans[i] = (start_i, end_i)
        cursor = end_i
        matched += 1

    # Second pass: unmatched *main* lines only, inside unused word gaps.
    # Backing / parentheticals stay blank for manual timing.
    for i, line in enumerate(official):
        if line.get("time") is not None:
            continue
        text = line["text"]
        if is_nonsingable(text) or is_parenthetical(text):
            continue
        tokens = tokenize(text)
        if len(tokens) < 3:
            continue
        lo, hi = 0, len(stream)
        for j in range(i - 1, -1, -1):
            if j in spans:
                lo = spans[j][1]
                break
        for j in range(i + 1, len(official)):
            if j in spans:
                hi = spans[j][0]
                break
        if hi - lo < 2:
            continue
        hit = find_line(
            stream,
            lo,
            tokens,
            min_ratio=_BLUR_RATIO,
            require_first=False,
            end_limit=hi,
        )
        if hit is None:
            continue
        if _later_line_owns_span(official, i, stream, lo, hit):
            continue
        start_i, end_i, start_t, _ratio_v = hit
        if end_i > hi:
            continue
        line["time"] = round(float(start_t), 3)
        spans[i] = (start_i, end_i)
        matched += 1
        unmatched = max(0, unmatched - 1)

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
