#!/usr/bin/env python3
"""Unit tests for karaoke-side Whisper apply-times (no network)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from align import _apply_times, normalize_aligner, normalize_model  # noqa: E402


class ApplyTimesTests(unittest.TestCase):
    def test_copies_times_keeps_official_text(self) -> None:
        original = [{"text": "Official A", "time": 1.0}, {"text": "Official B", "time": 2.0}]
        timed = [{"text": "whisper a", "time": 9.5}, {"text": "whisper b", "time": 10.25}]
        out = _apply_times(original, timed)
        self.assertEqual(out[0]["text"], "Official A")
        self.assertAlmostEqual(out[0]["time"], 9.5)
        self.assertAlmostEqual(out[1]["time"], 10.25)

    def test_empty_worker_lines_yield_no_times(self) -> None:
        original = [{"text": "keep me", "time": 4.0}]
        out = _apply_times(original, [])
        self.assertEqual(out[0]["text"], "keep me")
        self.assertIsNone(out[0]["time"])
        self.assertEqual(sum(1 for l in out if l.get("time") is not None), 0)

    def test_apply_times_keeps_line_count_for_proposal(self) -> None:
        original = [{"text": "A", "time": 1.0}, {"text": "B", "time": None}]
        timed = [{"text": "A", "time": 9.0}, {"text": "B", "time": 10.0}]
        out = _apply_times(original, timed)
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0]["text"], "A")
        self.assertAlmostEqual(out[1]["time"], 10.0)

    def test_normalize_aligner_and_model(self) -> None:
        self.assertEqual(normalize_aligner("whisperx"), "whisperx")
        self.assertEqual(normalize_aligner("faster-whisper"), "whisper")
        self.assertIsNone(normalize_aligner("nope"))
        self.assertEqual(normalize_model("large-v3"), "large-v3")
        self.assertIsNone(normalize_model("gpt-4"))


if __name__ == "__main__":
    unittest.main()
