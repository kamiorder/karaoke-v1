#!/usr/bin/env python3
"""Unit tests for WhisperX helpers (no GPU / no whisperx package required)."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "whisper-worker"))

from aligner import preferred, requested, resolve  # noqa: E402
from whisperx_align import (  # noqa: E402
    cuda_torch_install_message,
    flatten_words,
    official_texts,
)


class WhisperXHelperTests(unittest.TestCase):
    def test_official_texts_skips_cues_and_backing(self) -> None:
        lines = [
            {"text": "[Verse 1: Ruka]"},
            {"text": "(Ooh, give you up)"},
            {"text": "I woke up in Tokyo"},
            {"text": "Ding-dong, ding-dong"},
        ]
        self.assertEqual(
            official_texts(lines),
            ["I woke up in Tokyo", "Ding-dong, ding-dong"],
        )

    def test_flatten_words(self) -> None:
        result = {
            "segments": [
                {
                    "words": [
                        {"word": "woke", "start": 1.0, "end": 1.2},
                        {"word": "up", "start": 1.2, "end": 1.4},
                        {"word": "", "start": 1.4},
                    ]
                }
            ]
        }
        words = flatten_words(result)
        self.assertEqual(len(words), 2)
        self.assertEqual(words[0]["word"], "woke")
        self.assertAlmostEqual(words[1]["end"], 1.4)

    def test_preferred_is_whisper_without_package(self) -> None:
        os.environ["WHISPER_ALIGNER"] = "whisper"
        self.assertEqual(preferred(), "whisper")
        self.assertEqual(requested(), "whisper")
        self.assertEqual(resolve("whisper"), "whisper")
        # Explicit request stays whisperx so the worker can return a 422 + install hint
        self.assertEqual(resolve("whisperx"), "whisperx")

    def test_cuda_torch_message_is_for_the_gpu_pc(self) -> None:
        msg = cuda_torch_install_message()
        self.assertIn("not compiled with CUDA", msg)
        self.assertIn("not the karaoke PC", msg)
        self.assertIn("download.pytorch.org/whl/cu126", msg)
        self.assertIn("force-reinstall", msg)
        self.assertIn("system python", msg)


if __name__ == "__main__":
    unittest.main()
