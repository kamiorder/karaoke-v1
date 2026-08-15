#!/usr/bin/env python3
"""Unit tests for square-bracket singer / section cues."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from cues import apply_cues, is_cue_line, parse_cue, voice_kind  # noqa: E402


class CueTests(unittest.TestCase):
    def test_lrc_stamp_is_not_a_cue(self) -> None:
        self.assertFalse(is_cue_line("[01:23.45]Never gonna give you up"))
        self.assertFalse(is_cue_line("[1:02]hello"))
        self.assertTrue(is_cue_line("[Verse 1: Ruka, Asa]"))
        self.assertTrue(is_cue_line("[All]"))

    def test_parse_section_and_voices(self) -> None:
        self.assertEqual(
            parse_cue("[Verse 1: Ruka, Asa]"),
            {"section": "Verse 1", "voices": ["Ruka", "Asa"]},
        )
        self.assertEqual(
            parse_cue("[Chorus: Ruka & Asa, Asa]"),
            {"section": "Chorus", "voices": ["Ruka & Asa", "Asa"]},
        )
        self.assertEqual(parse_cue("[Pre-Chorus]"), {"section": "Pre-Chorus", "voices": []})
        self.assertEqual(parse_cue("[All]"), {"section": None, "voices": ["All"]})
        self.assertEqual(parse_cue("[Crowd]"), {"section": None, "voices": ["Crowd"]})

    def test_apply_cues_inherits_until_next(self) -> None:
        lines = apply_cues(
            [
                {"text": "[Verse 1: Ruka, Asa]"},
                {"text": "Ding-dong, ding-dong", "time": 10.0},
                {"text": "[Asa]"},
                {"text": "Are you ready for this?", "time": 12.0},
                {"text": "[Chorus]"},
                {"text": "I woke up in Tokyo", "time": 20.0},
                {"text": "[All]"},
                {"text": "Everybody rock and roll", "time": 24.0},
            ]
        )
        self.assertTrue(lines[0]["cue"])
        self.assertIsNone(lines[0]["time"])
        self.assertEqual(lines[1]["voices"], ["Ruka", "Asa"])
        self.assertEqual(lines[1]["section"], "Verse 1")
        self.assertFalse(lines[1]["cue"])
        self.assertAlmostEqual(lines[1]["time"], 10.0)
        self.assertEqual(lines[3]["voices"], ["Asa"])
        self.assertEqual(lines[3]["section"], "Verse 1")
        self.assertEqual(lines[5]["voices"], [])
        self.assertEqual(lines[5]["section"], "Chorus")
        self.assertEqual(lines[7]["voices"], ["All"])
        self.assertEqual(lines[7]["voice_kind"], "crowd")
        self.assertEqual(voice_kind(["Ruka", "Asa"]), "parts")


if __name__ == "__main__":
    unittest.main()
