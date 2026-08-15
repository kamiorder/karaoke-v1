"""Fetch lyrics primarily from Genius.com."""

from __future__ import annotations

import re
from urllib.parse import quote_plus

import requests
from bs4 import BeautifulSoup

from cues import apply_cues, is_cue_line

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

# YouTube / MV title junk Genius search usually rejects (0 hits).
_YT_NOISE_PAREN = re.compile(
    r"""
    [\(\[\{]\s*
    (
        official(\s+music)?\s*(video|audio|mv|m/?v)?
        | official
        | music\s*video
        | lyrics?\s*video
        | lyric\s*video
        | audio
        | visuali[sz]er
        | (4k|8k|hd|hq|uhd)(\s*remaster(ed)?)?
        | remaster(ed)?(\s*\d{2,4})?
        | color\s*coded(\s*lyrics?)?
        | with\s*lyrics?
        | full\s*(hd|version|video|mv)?
        | mv | m/?v
        | topic
        | performance\s*video
        | live(\s+at|\s+from|\s+on)?[^\)\]\}]*
        | slowed(\s*&\s*reverb)?
        | nightcore
        | sped\s*up
    )
    [^\)\]\}]*
    [\)\]\}]
    """,
    re.I | re.X,
)
_YT_NOISE_TRAIL = re.compile(
    r"""
    \s*[-–—|]\s*
    (
        official(\s+music)?\s*(video|audio|mv)?
        | lyrics?\s*video
        | music\s*video
        | audio
        | visuali[sz]er
        | (4k|hd)\s*remaster(ed)?
    )
    \s*$
    """,
    re.I | re.X,
)
_ALL_PARENS = re.compile(r"[\(\[\{][^\)\]\}]*[\)\]\}]")

# Concert / tour / video-page junk often pasted from YouTube titles
_TOUR_LIVE_NOISE = re.compile(
    r"""
    \b(
        world\s+tour
        | hello\s+monster
        | official\s+(music\s+)?video
        | live(\s+(in|at|from|on)\b.*)?
        | concert
        | festival
        | tour(\s+\d{2,4})?
        | performance
        | kanagawa|tokyo\s+dome|seoul|osaka|jakarta|manila|bangkok
        | fan\s*cam|fancam
        | color\s*coded
        | full\s+(ver(sion)?|hd|4k|mv)
    )\b.*$
    """,
    re.I | re.X,
)

# Genius community translation / romanization pages — prefer originals
_TRANSLATION_MARKERS = re.compile(
    r"""
    (
        romaniz
        | traduction
        | tradução
        | traducción
        | traduzione
        | translation
        | traducciones?
        | traduzioni
        | перевод
        | แปล
        | 翻译
        | 한국어\s*번역
        | genius[-_]?(english|romanizations?|translations?|traductions?|traducciones?|traduzioni)
        | \(english\s+translation\)
        | \(romanized\)
        | \(traduction
        | \(traducci
        | \(traduzion
    )
    """,
    re.I | re.X,
)


class GeniusError(Exception):
    pass


def fetch_lyrics(title: str = "", artist: str = "", url: str = "") -> dict:
    """
    Fetch lyrics from Genius.
    Returns: {title, artist, source_url, lines: [{time, text}], raw_text}
    times are None unless timed lyrics are available (Genius plain lyrics usually untimed).
    """
    song_url = (url or "").strip()
    if not song_url:
        title, artist = _normalize_title_artist(title, artist)
        if not title and not artist:
            raise GeniusError("Provide title+artist or a Genius URL")
        song_url = _resolve_song_url(title=title, artist=artist)
        if not song_url:
            cleaned = _clean_song_title(title) if title else ""
            hint = f" (tried cleaned title: {cleaned})" if cleaned and cleaned != title else ""
            raise GeniusError(
                f"No Genius result for: {artist} {title}".strip()
                + hint
                + ". Use Search to pick a result, try a shorter title "
                "(e.g. just the song name in quotes), or paste a genius.com lyrics URL."
            )

    if "genius.com" not in song_url:
        raise GeniusError("URL must be a genius.com song page")

    return _scrape_song_page(song_url)


def search_genius(title: str = "", artist: str = "", limit: int = 10) -> list[dict]:
    """
    Search Genius without scraping full lyrics.
    Returns candidates: {title, artist, url, full_title, thumbnail, is_translation}
    """
    title, artist = _normalize_title_artist(title, artist)
    if not title and not artist:
        raise GeniusError("Provide title and/or artist to search")

    results = _collect_search_results(title=title, artist=artist)
    ranked = _rank_results(results, title=title, artist=artist)
    out: list[dict] = []
    seen_urls: set[str] = set()
    for res in ranked:
        url = _path_to_url(res.get("url") or res.get("path") or "")
        if not url or url in seen_urls:
            continue
        seen_urls.add(url)
        res_title = res.get("title") or res.get("title_with_featured") or "Unknown"
        res_artist = _result_artist(res)
        full = res.get("full_title") or f"{res_title} by {res_artist}"
        thumb = (
            res.get("song_art_image_thumbnail_url")
            or res.get("header_image_thumbnail_url")
            or ""
        )
        path = (res.get("path") or url or "").lower()
        out.append(
            {
                "title": res_title,
                "artist": res_artist,
                "url": url,
                "full_title": full,
                "thumbnail": thumb,
                "is_translation": bool(_TRANSLATION_MARKERS.search(path + " " + full)),
            }
        )
        if len(out) >= max(1, min(int(limit or 10), 25)):
            break
    return out


def _normalize_title_artist(title: str, artist: str) -> tuple[str, str]:
    title = (title or "").strip()
    artist = (artist or "").strip()
    # "Artist - Song" pasted into title only
    if title and not artist and " - " in title:
        left, right = title.split(" - ", 1)
        if left.strip() and right.strip():
            # Prefer treating left as artist when right looks like a song title
            artist, title = left.strip(), right.strip()
    return title, artist


def _slugify(text: str) -> str:
    s = text.lower().strip()
    s = re.sub(r"['’]", "", s)
    s = re.sub(r"&", " and ", s)
    s = re.sub(r"[^a-z0-9]+", "-", s)
    return s.strip("-")


def _clean_song_title(title: str) -> str:
    """Strip YouTube/MV/tour noise so Genius search can match the real song."""
    t = (title or "").strip()
    if not t:
        return t
    # Prefer quoted core title: 'Woke Up In Tokyo' HELLO MONSTER ...
    m = re.search(r"[\"“”'‘’](.+?)[\"“”'‘’]", t)
    if m and len(m.group(1).strip()) >= 2:
        t = m.group(1).strip()
    # Drop common trailing " - Official Video" style suffixes
    prev = None
    while prev != t:
        prev = t
        t = _YT_NOISE_TRAIL.sub("", t).strip()
        t = _YT_NOISE_PAREN.sub(" ", t)
        t = _TOUR_LIVE_NOISE.sub("", t).strip()
        t = re.sub(r"\s+", " ", t).strip(" -–—|")
    return t


def _title_search_variants(title: str) -> list[str]:
    """Progressively simpler title strings for Genius search."""
    seen: set[str] = set()
    out: list[str] = []

    def add(s: str) -> None:
        s = re.sub(r"\s+", " ", (s or "").strip(" -–—|"))
        # strip leftover quote marks
        s = s.strip("\"'“”‘’")
        key = s.lower()
        if s and key not in seen:
            seen.add(key)
            out.append(s)

    add(title)
    cleaned = _clean_song_title(title)
    add(cleaned)
    # Drop all remaining parentheticals / brackets
    add(_ALL_PARENS.sub(" ", cleaned))
    add(_ALL_PARENS.sub(" ", title))
    # First segment before " feat." / " ft."
    for base in (cleaned, title):
        parts = re.split(r"\s+[\(\[]?\s*(feat\.?|ft\.?|featuring)\s+", base, maxsplit=1, flags=re.I)
        if parts:
            add(parts[0])
    # Progressive shorter forms (drop trailing words) for long tour titles.
    # Keep at least 3 words to avoid overly vague queries ("Woke Up" → junk hits).
    words = cleaned.split()
    if len(words) > 4:
        for n in range(len(words) - 1, 2, -1):
            add(" ".join(words[:n]))
            if n <= 3:
                break
    return out


def _artist_search_variants(artist: str) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []

    def add(s: str) -> None:
        s = re.sub(r"\s+", " ", (s or "").strip(" -–—|"))
        key = s.lower()
        if s and key not in seen:
            seen.add(key)
            out.append(s)

    if not artist:
        return out
    add(artist)
    # "RUKA & ASA" → also try each name and without &
    if "&" in artist or " and " in artist.lower():
        parts = re.split(r"\s*(?:&| and )\s*", artist, flags=re.I)
        for p in parts:
            add(p)
        add(" ".join(p for p in parts if p))
    if re.search(r"vevo|topic|official", artist, re.I):
        add(re.sub(r"\b(vevo|topic|official)\b", "", artist, flags=re.I))
    return out


def _path_to_url(path: str) -> str | None:
    if not path:
        return None
    path = path.split("?")[0].strip()
    if path.startswith("/"):
        return "https://genius.com" + path
    if "genius.com" in path:
        return path
    return None


def _result_artist(res: dict) -> str:
    return (
        res.get("primary_artist_names")
        or res.get("artist_names")
        or ((res.get("primary_artist") or {}).get("name") if isinstance(res.get("primary_artist"), dict) else "")
        or ""
    )


def _search_genius_api(query: str) -> list[dict]:
    """Return song hit result dicts from Genius search API (song + multi fallback)."""
    q = (query or "").strip()
    if not q:
        return []
    results: list[dict] = []
    seen_ids: set[str] = set()

    def add_hits(hits: list) -> None:
        for hit in hits or []:
            if hit.get("type") and hit.get("type") != "song":
                # multi endpoint may index non-songs
                if hit.get("index") and hit.get("index") != "song":
                    continue
                if hit.get("type") not in ("song", None, ""):
                    continue
            result = hit.get("result") or {}
            if not result:
                continue
            rid = str(result.get("id") or result.get("path") or result.get("url") or "")
            if rid and rid in seen_ids:
                continue
            if rid:
                seen_ids.add(rid)
            # only song-like
            path = result.get("path") or ""
            if path and not str(path).endswith("-lyrics") and result.get("_type") not in (None, "song"):
                continue
            results.append(result)

    endpoints = [
        f"https://genius.com/api/search/song?page=1&q={quote_plus(q)}",
        f"https://genius.com/api/search?q={quote_plus(q)}",
    ]
    for api_url in endpoints:
        try:
            r = requests.get(api_url, headers=API_HEADERS, timeout=25)
            if not r.ok:
                continue
            data = r.json()
            resp = data.get("response") or {}
            # /api/search/song → sections; /api/search → hits
            sections = resp.get("sections") or []
            if sections:
                for sec in sections:
                    if sec.get("type") in ("song", "top_hit", None) or not results:
                        add_hits(sec.get("hits") or [])
            add_hits(resp.get("hits") or [])
            if results:
                break
        except Exception:
            continue
    return results


def _rank_results(results: list[dict], title: str, artist: str) -> list[dict]:
    """Prefer original song pages matching title/artist; demote translations."""
    if not results:
        return []
    title_l = (title or "").lower().strip()
    artist_l = (artist or "").lower().strip()
    # Also score against cleaned title
    title_clean = _clean_song_title(title).lower().strip() if title else ""

    def score(res: dict) -> tuple:
        res_title = (res.get("title") or res.get("title_with_featured") or "").lower()
        res_artist = _result_artist(res).lower()
        full = (res.get("full_title") or "").lower()
        path = (res.get("path") or "").lower()
        blob = f"{path} {full} {res_title} {res_artist}"

        is_trans = 1 if _TRANSLATION_MARKERS.search(blob) else 0
        is_deleted = 1 if "deleted-artist" in path or res_title.startswith("deleted") else 0
        title_exact = 3 if title_l and res_title == title_l else 0
        if not title_exact and title_clean and res_title == title_clean:
            title_exact = 3
        title_in = 0
        for t in (title_clean, title_l):
            if not t:
                continue
            if t == res_title:
                title_in = max(title_in, 3)
            elif t in res_title or res_title in t:
                title_in = max(title_in, 2)
            else:
                # token overlap (ignore tiny words)
                tw = {w for w in re.findall(r"[a-z0-9]+", t) if len(w) > 2}
                rw = {w for w in re.findall(r"[a-z0-9]+", res_title) if len(w) > 2}
                if tw and rw:
                    overlap = len(tw & rw) / max(len(tw), 1)
                    if overlap >= 0.6:
                        title_in = max(title_in, 2)
                    elif overlap >= 0.35:
                        title_in = max(title_in, 1)
        artist_exact = 3 if artist_l and artist_l == res_artist else 0
        artist_in = 0
        if artist_l:
            # partial: "ruka" in "babymonster" won't match, but "ruka" in "asa & ruka" will
            parts = re.split(r"\s*(?:&| and |,)\s*", artist_l)
            if artist_l in res_artist or res_artist in artist_l:
                artist_in = 2
            elif any(p and p in res_artist for p in parts if len(p) > 1):
                artist_in = 1
            # member name often appears in full_title even when primary artist is group
            elif any(p and p in full for p in parts if len(p) > 1):
                artist_in = 1
        lyrics_path = 1 if path.endswith("-lyrics") else 0
        # Higher is better; demote translations / deleted stubs
        return (
            -is_deleted,
            -is_trans,
            title_exact + title_in,  # title match is most important when title given
            artist_exact + artist_in,
            lyrics_path,
        )

    ranked = sorted(results, key=score, reverse=True)
    # If a title was provided, prefer results that actually match it
    if title_clean or title_l:
        matched = [
            r
            for r in ranked
            if score(r)[2] > 0  # title_exact + title_in
        ]
        if matched:
            return matched
    return ranked


def _pick_best_result(results: list[dict], title: str, artist: str) -> str | None:
    """Prefer artist + title match; demote translations; fall back to first song path."""
    for res in _rank_results(results, title, artist):
        url = _path_to_url(res.get("url") or res.get("path") or "")
        if url:
            return url
    return None


def _slug_candidates(title: str, artist: str) -> list[str]:
    if not artist or not title:
        return []
    urls = []
    for a in _artist_search_variants(artist)[:3]:
        for t in _title_search_variants(title)[:4]:
            slug = f"{_slugify(a)}-{_slugify(t)}-lyrics"
            candidate = f"https://genius.com/{slug}"
            if slug and candidate not in urls:
                urls.append(candidate)
    return urls


def _collect_search_results(title: str, artist: str) -> list[dict]:
    """Run several cleaned queries and merge unique song hits."""
    title_variants = _title_search_variants(title) if title else []
    artist_variants = _artist_search_variants(artist) if artist else []

    queries: list[str] = []
    # Combined first (best signal), then title-only, then artist-only
    for t in title_variants[:6]:
        for a in (artist_variants[:3] or [""]):
            q = " ".join(p for p in [a, t] if p).strip()
            if q:
                queries.append(q)
        queries.append(t)
    for a in artist_variants[:3]:
        queries.append(a)

    # Dedup queries preserving order
    tried: set[str] = set()
    ordered_q: list[str] = []
    for q in queries:
        key = q.lower()
        if key not in tried:
            tried.add(key)
            ordered_q.append(q)

    merged: list[dict] = []
    seen_ids: set[str] = set()
    for query in ordered_q[:12]:  # cap network calls
        for res in _search_genius_api(query):
            rid = str(res.get("id") or res.get("path") or res.get("url") or "")
            if rid and rid in seen_ids:
                continue
            if rid:
                seen_ids.add(rid)
            merged.append(res)
        # Early exit if we already have strong non-translation hits
        if len(merged) >= 8:
            ranked = _rank_results(merged, title, artist)
            top = ranked[0] if ranked else None
            if top and not _TRANSLATION_MARKERS.search(
                f"{top.get('path', '')} {top.get('full_title', '')}"
            ):
                break
    return merged


def _resolve_song_url(title: str, artist: str) -> str | None:
    """Find a Genius song page via cleaned search queries, then slug guess."""
    results = _collect_search_results(title=title, artist=artist)
    url = _pick_best_result(results, title, artist)
    if url:
        return url

    # Direct slug guess: genius.com/{artist}-{title}-lyrics
    for candidate in _slug_candidates(title, artist):
        try:
            r = requests.get(candidate, headers=HEADERS, timeout=20, allow_redirects=True)
            if not r.ok:
                continue
            body = r.text
            if "data-lyrics-container" in body or "Lyrics__Container" in body:
                return r.url.split("?")[0]
            # Some pages still embed lyrics only in preloaded state
            if "lyrics" in body.lower() and "-lyrics" in (r.url or ""):
                if _looks_like_song_url(r.url):
                    return r.url.split("?")[0]
        except Exception:
            continue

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
    try:
        resp = requests.get(url, headers=HEADERS, timeout=30)
    except requests.RequestException as e:
        raise GeniusError(f"Could not reach Genius: {e}") from e

    if resp.status_code == 404:
        raise GeniusError(f"Genius page not found: {url}")
    if resp.status_code >= 400:
        raise GeniusError(f"Genius returned HTTP {resp.status_code} for {url}")

    # Cloudflare / challenge pages have no lyrics markup
    lower = resp.text[:2000].lower()
    if "just a moment" in lower or "cf-browser-verification" in lower:
        raise GeniusError("Genius blocked the request (bot check). Try again in a moment.")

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
        containers = soup.select('[class*="Lyrics__Container"]')
    if not containers:
        containers = soup.select(".lyrics")

    raw_chunks: list[str] = []
    for c in containers:
        raw_chunks.append(_lyrics_container_text(c))

    raw_text = _clean_lyrics_text("\n".join(raw_chunks).strip())

    # Fallback: lyrics HTML embedded in page JSON (when containers empty / JS-only)
    if not raw_text:
        raw_text = _lyrics_from_page_json(resp.text)
        raw_text = _clean_lyrics_text(raw_text)

    if not raw_text:
        raise GeniusError(
            "Could not extract lyrics from Genius page "
            "(structure may have changed, or lyrics are not available)."
        )

    lines = _text_to_lines(raw_text)
    return {
        "title": title or "Unknown Title",
        "artist": artist or "Unknown Artist",
        "source_url": url.split("?")[0],
        "lines": lines,
        "raw_text": raw_text,
    }


def _lyrics_from_page_json(html: str) -> str:
    """Pull plain lyrics from embedded JSON blobs when DOM containers are empty."""
    # Common: "body":{"html":"...lyrics html..."}
    for m in re.finditer(r'"body"\s*:\s*\{\s*"html"\s*:\s*"((?:\\.|[^"\\])*)"', html):
        try:
            # Decode JSON string escapes
            html_frag = bytes(f'"{m.group(1)}"', "utf-8").decode("unicode_escape")
            # unicode_escape can mangle non-ascii; prefer json
        except Exception:
            html_frag = m.group(1)
        try:
            import json as _json

            html_frag = _json.loads(f'"{m.group(1)}"')
        except Exception:
            html_frag = (
                m.group(1)
                .replace("\\n", "\n")
                .replace("\\/", "/")
                .replace('\\"', '"')
                .replace("\\u003c", "<")
                .replace("\\u003e", ">")
                .replace("\\u0026", "&")
            )
        if not html_frag or len(html_frag) < 20:
            continue
        if "<" in html_frag:
            soup = BeautifulSoup(html_frag, "html.parser")
            text = _lyrics_container_text(soup)
        else:
            text = html_frag
        text = text.strip()
        if text and len(text.splitlines()) >= 2:
            return text
    return ""


_INLINE_TAGS = ("a", "i", "b", "em", "strong", "span", "u", "small", "font")
_VOCABLE_TOKEN = re.compile(r"^(ooh+|oh+|ah+|uh+|hmm+|mm+|la+|na+|yeah|yea|yo|hey|ho+|woo+)$")


def _lyrics_container_text(container) -> str:
    """Plain lyrics text. <br> stays a line break; annotations/italics do not."""
    for junk in container.select(
        "[data-exclude-from-selection], .InlineAnnotation, .RightSidebar__Container"
    ):
        junk.decompose()
    # Unwrap first so get_text cannot insert a newline between '(' and 'Ooh'
    for tag in list(container.find_all(_INLINE_TAGS)):
        tag.unwrap()
    for br in container.find_all("br"):
        br.replace_with("\n")
    text = container.get_text("", strip=False)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n[ \t]+", "\n", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _all_vocables(tokens: list[str]) -> bool:
    return bool(tokens) and all(_VOCABLE_TOKEN.match(t) for t in tokens)


def join_lyric_fragments(lines: list[dict]) -> list[dict]:
    """Rejoin Genius annotation splits: Ooh / ( / Give you up / ) → one line."""
    out: list[dict] = []
    for raw in lines or []:
        if isinstance(raw, dict):
            text = str(raw.get("text") or "").strip()
            time = raw.get("time")
        else:
            text = str(raw).strip()
            time = None
        if not text:
            continue
        if (
            out
            and not is_cue_line(out[-1]["text"])
            and not is_cue_line(text)
            and _should_join_lyric(out[-1]["text"], text)
        ):
            prev = out[-1]["text"]
            sep = "" if prev.endswith("(") or text[:1] in ")]},;:.!?" else " "
            out[-1]["text"] = (prev + sep + text).strip()
            continue
        out.append({"time": time, "text": text})
    return out


def _should_join_lyric(prev: str, cur: str) -> bool:
    if prev in ("(", "[", "{") or prev.endswith("("):
        return True
    if cur in (")", "]", "}") or cur.startswith(")"):
        return True
    if cur.startswith("("):
        prev_toks = re.findall(r"[a-z0-9]+", prev.lower())
        if _all_vocables(prev_toks) and len(prev_toks) <= 2:
            return True
    return False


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
        # Keep [Verse 1: Name] / [All] as cue lines (who sings), not sung text
        lines.append({"time": None, "text": text})
    return apply_cues(join_lyric_fragments(lines))


def lines_from_plain_text(text: str) -> list[dict]:
    return _text_to_lines(text)


def apply_even_timing(lines: list[dict], duration_sec: float, start: float = 0.0) -> list[dict]:
    """Optional helper: distribute untimed lines evenly across duration (admin can still offset)."""
    singable = [l for l in lines if not l.get("cue") and not is_cue_line(str(l.get("text") or ""))]
    if not singable or duration_sec <= 0:
        return lines
    step = max(0.5, (duration_sec - start) / max(len(singable), 1))
    t = start
    out = []
    for l in lines:
        text = l.get("text", "")
        if l.get("cue") or is_cue_line(text):
            out.append({**l, "time": None, "text": text})
        else:
            out.append({**l, "time": round(t, 3), "text": text})
            t += step
    return apply_cues(out)


def parse_lrc(text: str) -> list[dict]:
    """Parse LRC timed lyrics into line objects."""
    lines = []
    regex = re.compile(r"\[(\d{1,2}):(\d{2})(?:\.(\d{1,3}))?\](.*)")
    for raw in text.splitlines():
        stripped = raw.strip()
        m = regex.match(stripped)
        if not m:
            if is_cue_line(stripped):
                lines.append({"time": None, "text": stripped})
            continue
        minutes = int(m.group(1))
        seconds = int(m.group(2))
        frac = m.group(3) or "0"
        ms = int(frac.ljust(3, "0")[:3])
        time_s = minutes * 60 + seconds + ms / 1000.0
        content = m.group(4).strip()
        if content:
            lines.append({"time": time_s, "text": content})
    return apply_cues(lines)
