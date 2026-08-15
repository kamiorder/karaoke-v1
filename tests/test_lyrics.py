#!/usr/bin/env python3
"""Unit tests for Genius lyric scrape cleanup (no network)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from lyrics import (  # noqa: E402
    _lyrics_container_text,
    _text_to_lines,
    join_lyric_fragments,
)


class LyricsCleanupTests(unittest.TestCase):
    def test_inline_italics_stay_one_line(self) -> None:
        html = (
            '<div data-lyrics-container="true">'
            "[Bridge]<br/>"
            "(<i>Ooh, give you up</i>)<br/>"
            '(<a href="/x"><i>Ooh-ooh, give you up</i></a>)<br/>'
            "Never gonna give, never gonna give<br/>"
            "</div>"
        )
        soup = BeautifulSoup(html, "html.parser")
        text = _lyrics_container_text(soup.select_one("div"))
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        self.assertEqual(
            lines,
            [
                "[Bridge]",
                "(Ooh, give you up)",
                "(Ooh-ooh, give you up)",
                "Never gonna give, never gonna give",
            ],
        )

    def test_join_ooh_paren_fragments(self) -> None:
        raw = [
            {"text": "Ooh", "time": None},
            {"text": "(", "time": None},
            {"text": "Give you up", "time": None},
            {"text": ")", "time": None},
            {"text": "Never gonna give, never gonna give", "time": None},
        ]
        out = join_lyric_fragments(raw)
        self.assertEqual(
            [l["text"] for l in out],
            ["Ooh (Give you up)", "Never gonna give, never gonna give"],
        )

    def test_text_to_lines_joins_fragments(self) -> None:
        lines = _text_to_lines("Ooh\n(\nGive you up\n)\nWe've known each other for so long\n")
        self.assertEqual(lines[0]["text"], "Ooh (Give you up)")
        self.assertEqual(lines[1]["text"], "We've known each other for so long")


if __name__ == "__main__":
    unittest.main()
