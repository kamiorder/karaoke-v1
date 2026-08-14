#!/usr/bin/env python3
"""Unit tests for whisper-worker/align.py (no GPU / no faster-whisper required)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "whisper-worker"))

from align import align_lines, interpolate_unmatched, is_section_header, tokenize  # noqa: E402


def words_from(*pairs: tuple[str, float]) -> list[dict]:
    """(word, start) → word dicts with 0.4s duration."""
    return [{"word": w, "start": t, "end": t + 0.4} for w, t in pairs]


class AlignTests(unittest.TestCase):
    def test_section_headers_untimed(self) -> None:
        self.assertTrue(is_section_header("[Chorus]"))
        self.assertTrue(is_section_header("[Verse 1]"))
        self.assertFalse(is_section_header("We're no strangers to love"))

    def test_simple_sequential_match(self) -> None:
        lines = [
            {"text": "[Verse 1]", "time": None},
            {"text": "hello world", "time": None},
            {"text": "foo bar", "time": None},
        ]
        words = words_from(
            ("hello", 1.0),
            ("world", 1.4),
            ("foo", 5.0),
            ("bar", 5.3),
        )
        out = align_lines(lines, words)
        timed = out["lines"]
        self.assertEqual(timed[0]["text"], "[Verse 1]")
        self.assertIsNone(timed[0]["time"])
        self.assertEqual(timed[1]["text"], "hello world")
        self.assertAlmostEqual(timed[1]["time"], 1.0)
        self.assertEqual(timed[2]["text"], "foo bar")
        self.assertAlmostEqual(timed[2]["time"], 5.0)
        self.assertEqual(out["matched"], 2)
        self.assertEqual(out["unmatched"], 0)

    def test_never_rewrites_text(self) -> None:
        official = "We're no strangers to love"
        lines = [{"text": official, "time": None}]
        words = words_from(("were", 2.0), ("no", 2.2), ("strangers", 2.4), ("to", 2.8), ("love", 3.0))
        timed = align_lines(lines, words)["lines"]
        self.assertEqual(timed[0]["text"], official)

    def test_repeated_chorus_walks_forward(self) -> None:
        chorus = "never gonna give you up"
        lines = [
            {"text": chorus, "time": None},
            {"text": "gonna make you cry", "time": None},
            {"text": chorus, "time": None},
        ]
        words = words_from(
            ("never", 10.0),
            ("gonna", 10.3),
            ("give", 10.6),
            ("you", 10.9),
            ("up", 11.2),
            ("gonna", 20.0),
            ("make", 20.3),
            ("you", 20.6),
            ("cry", 20.9),
            ("never", 30.0),
            ("gonna", 30.3),
            ("give", 30.6),
            ("you", 30.9),
            ("up", 31.2),
        )
        timed = align_lines(lines, words)["lines"]
        self.assertAlmostEqual(timed[0]["time"], 10.0)
        self.assertAlmostEqual(timed[1]["time"], 20.0)
        self.assertAlmostEqual(timed[2]["time"], 30.0)

    def test_unmatched_interpolated_between_neighbors(self) -> None:
        lines = [
            {"text": "one two", "time": None},
            {"text": "missing line that whisper skipped", "time": None},
            {"text": "three four", "time": None},
        ]
        words = words_from(("one", 4.0), ("two", 4.3), ("three", 10.0), ("four", 10.4))
        timed = align_lines(lines, words)["lines"]
        self.assertAlmostEqual(timed[0]["time"], 4.0)
        self.assertAlmostEqual(timed[2]["time"], 10.0)
        self.assertIsNotNone(timed[1]["time"])
        self.assertGreater(timed[1]["time"], 4.0)
        self.assertLess(timed[1]["time"], 10.0)

    def test_unmatched_without_both_neighbors_stays_null(self) -> None:
        lines = [
            {"text": "zzzz not in audio at all", "time": None},
            {"text": "hello world", "time": None},
        ]
        words = words_from(("hello", 3.0), ("world", 3.4))
        timed = align_lines(lines, words)["lines"]
        self.assertIsNone(timed[0]["time"])
        self.assertAlmostEqual(timed[1]["time"], 3.0)

    def test_interpolate_helper_skips_headers(self) -> None:
        lines = [
            {"text": "aaa", "time": 1.0},
            {"text": "[Chorus]", "time": None},
            {"text": "gap", "time": None},
            {"text": "bbb", "time": 5.0},
        ]
        interpolate_unmatched(lines)
        self.assertIsNone(lines[1]["time"])
        self.assertAlmostEqual(lines[2]["time"], 3.0)

    def test_tokenize_strips_punctuation(self) -> None:
        self.assertEqual(tokenize("Don't stop!"), ["dont", "stop"])

    def test_spread_when_words_do_not_match_lyrics(self) -> None:
        lines = [
            {"text": "[Verse 1]", "time": None},
            {"text": "totally different wording", "time": None},
            {"text": "also not in the audio", "time": None},
        ]
        words = words_from(("la", 8.0), ("la", 8.4), ("la", 20.0))
        out = align_lines(lines, words)
        self.assertEqual(out["method"], "spread")
        self.assertIsNone(out["lines"][0]["time"])
        self.assertIsNotNone(out["lines"][1]["time"])
        self.assertIsNotNone(out["lines"][2]["time"])
        self.assertGreaterEqual(out["lines"][1]["time"], 8.0)
        self.assertLessEqual(out["lines"][2]["time"], 20.5)


if __name__ == "__main__":
    unittest.main()
