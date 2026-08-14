#!/usr/bin/env python3
"""Unit tests for karaoke-side Whisper apply-times (no network)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from align import _apply_times  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()
