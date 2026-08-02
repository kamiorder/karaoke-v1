"""Fetch lyrics primarily from Genius.com."""

from __future__ import annotations

import re
from urllib.parse import quote_plus, urljoin

import requests
from bs4 import BeautifulSoup

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept-Language": "en-US,en;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
    "Referer": "https://genius.com/",
}
API_HEADERS = {
    **HEADERS,
    "Accept": "application/json, text/plain, */*",
    "X-Requested-With": "XMLHttpRequest",
}


class GeniusError(Exception):
    pass


def fetch_lyrics(title: str = "", artist: str = "", url: str = "") -> dict:
    """
    Fetch lyrics from Genius.
    Returns: {title, artist, source_url, lines: [{time, text}], raw_text}
    times are None unless timed lyrics are available (Genius plain lyrics usually untimed).
    """
    song_url = url.strip() if url else ""
    if not song_url:
        title = (title or "").strip()
        artist = (artist or "").strip()
        if not title and not artist:
            raise GeniusError("Provide title+artist or a Genius URL")
        song_url = _resolve_song_url(title=title, artist=artist)
        if not song_url:
            raise GeniusError(f"No Genius result for: {artist} {title}".strip())

    if "genius.com" not in song_url:
        raise GeniusError("URL must be a genius.com song page")

    return _scrape_song_page(song_url)


def _slugify(text: str) -> str:
    s = text.lower().strip()
    s = re.sub(r"['’]", "", s)
    s = re.sub(r"&", " and ", s)
    s = re.sub(r"[^a-z0-9]+", "-", s)
    return s.strip("-")


def _resolve_song_url(title: str, artist: str) -> str | None:
    """Find a Genius song page via API search, then slug guess."""
    query = " ".join(p for p in [artist, title] if p).strip()

    # 1) Genius internal search API (used by the website)
    api_url = f"https://genius.com/api/search/song?page=1&q={quote_plus(query)}"
    try:
        r = requests.get(api_url, headers=API_HEADERS, timeout=30)
        if r.ok:
            data = r.json()
            sections = data.get("response", {}).get("sections") or []
            hits = []
            for sec in sections:
                if sec.get("type") == "song" or not hits:
                    hits.extend(sec.get("hits") or [])
            if not hits:
                hits = data.get("response", {}).get("hits") or []
            for hit in hits:
                if hit.get("type") and hit.get("type") != "song":
                    continue
                result = hit.get("result") or {}
                path = result.get("url") or result.get("path")
                if path:
                    if path.startswith("/"):
                        return "https://genius.com" + path
                    return path.split("?")[0]
    except Exception:
        pass

    # 2) Direct slug guess: genius.com/{artist}-{title}-lyrics
    if artist and title:
        slug = f"{_slugify(artist)}-{_slugify(title)}-lyrics"
        candidate = f"https://genius.com/{slug}"
        try:
            r = requests.get(candidate, headers=HEADERS, timeout=20, allow_redirects=True)
            if r.ok and "data-lyrics-container" in r.text:
                return r.url.split("?")[0]
        except Exception:
            pass

    # 3) HTML search is SPA-heavy and often shows trending songs — skip it.
    return None


def _looks_like_song_url(href: str) -> bool:
    if "genius.com" not in href:
        return False
    bad = ("/search", "/artists/", "/tags/", "/albums/", "/users/", "/api", "/signup", "/login")
    if any(b in href for b in bad):
        return False
    # Song pages typically: https://genius.com/Artist-song-lyrics
    path = href.split("genius.com", 1)[-1]
    return path.count("/") == 1 and path.endswith("-lyrics")


def _scrape_song_page(url: str) -> dict:
    resp = requests.get(url, headers=HEADERS, timeout=30)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    # Title / artist from page
    title = ""
    artist = ""
    h1 = soup.select_one("h1")
    if h1:
        title = h1.get_text(" ", strip=True)
        # Genius often appends " Lyrics"
        title = re.sub(r"\s+Lyrics\s*$", "", title, flags=re.I)

    artist_el = soup.select_one('a[href*="/artists/"]')
    if artist_el:
        artist = artist_el.get_text(" ", strip=True)
    if not artist:
        # meta tags
        meta_artist = soup.find("meta", property="og:title")
        if meta_artist and meta_artist.get("content"):
            # "Song by Artist"
            content = meta_artist["content"]
            if " by " in content:
                parts = content.rsplit(" by ", 1)
                if not title:
                    title = parts[0].strip()
                artist = parts[1].strip()

    # Lyrics containers (Genius current markup)
    containers = soup.select('[data-lyrics-container="true"]')
    if not containers:
        containers = soup.select(".lyrics")

    raw_chunks: list[str] = []
    for c in containers:
        # Drop in-lyric UI chrome (annotations/embeds)
        for junk in c.select("[data-exclude-from-selection], .InlineAnnotation, .RightSidebar__Container"):
            junk.decompose()
        for br in c.find_all("br"):
            br.replace_with("\n")
        text = c.get_text("\n", strip=False)
        raw_chunks.append(text)

    raw_text = _clean_lyrics_text("\n".join(raw_chunks).strip())
    if not raw_text:
        raise GeniusError("Could not extract lyrics from Genius page (page structure may have changed)")

    lines = _text_to_lines(raw_text)
    return {
        "title": title or "Unknown Title",
        "artist": artist or "Unknown Artist",
        "source_url": url.split("?")[0],
        "lines": lines,
        "raw_text": raw_text,
    }


_JUNK_LINE = re.compile(
    r"^("
    r"\d+\s*Contributors?"
    r"|Translations?"
    r"|Embed"
    r"|You might also like"
    r"|See .* Live"
    r"|Get tickets"
    r"|Sign Up"
    r"|Türkçe|Español|Português|Français|Deutsch|Italiano|Русский|日本語|한국어|中文"
    r")$",
    re.I,
)


def _clean_lyrics_text(raw_text: str) -> str:
    cleaned: list[str] = []
    for line in raw_text.splitlines():
        text = line.strip()
        if not text:
            continue
        if _JUNK_LINE.match(text):
            continue
        # Drop lone contributor/header noise sometimes glued on first container
        if re.match(r"^\d+\s+Contributors?\b", text, re.I):
            continue
        cleaned.append(text)
    return "\n".join(cleaned)


def _text_to_lines(raw_text: str) -> list[dict]:
    """Convert plain lyrics text into line objects (untimed)."""
    lines: list[dict] = []
    for line in raw_text.splitlines():
        text = line.strip()
        if not text:
            continue
        # Keep section headers like [Verse 1] as non-singable markers
        lines.append({"time": None, "text": text})
    return lines


def lines_from_plain_text(text: str) -> list[dict]:
    return _text_to_lines(text)


def apply_even_timing(lines: list[dict], duration_sec: float, start: float = 0.0) -> list[dict]:
    """Optional helper: distribute untimed lines evenly across duration (admin can still offset)."""
    singable = [l for l in lines if not (l.get("text", "").startswith("[") and l.get("text", "").endswith("]"))]
    if not singable or duration_sec <= 0:
        return lines
    step = max(0.5, (duration_sec - start) / max(len(singable), 1))
    t = start
    out = []
    si = 0
    for l in lines:
        text = l.get("text", "")
        if text.startswith("[") and text.endswith("]"):
            out.append({"time": None, "text": text})
        else:
            out.append({"time": round(t, 3), "text": text})
            t += step
            si += 1
    return out


def parse_lrc(text: str) -> list[dict]:
    """Parse LRC timed lyrics into line objects."""
    lines = []
    regex = re.compile(r"\[(\d{1,2}):(\d{2})(?:\.(\d{1,3}))?\](.*)")
    for raw in text.splitlines():
        m = regex.match(raw.strip())
        if not m:
            continue
        minutes = int(m.group(1))
        seconds = int(m.group(2))
        frac = m.group(3) or "0"
        ms = int(frac.ljust(3, "0")[:3])
        time_s = minutes * 60 + seconds + ms / 1000.0
        content = m.group(4).strip()
        if content:
            lines.append({"time": time_s, "text": content})
    lines.sort(key=lambda x: x["time"] if x["time"] is not None else 0)
    return lines
