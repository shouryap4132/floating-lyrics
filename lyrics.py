"""Floating lyrics for whatever Spotify is playing on this PC.

The song and playback position come from Windows' media controls (no Spotify
login needed). Lyrics come from the Spicy Lyrics developer API
(https://developers.spicylyrics.org) if you have a key for it, and otherwise
from https://lrclib.net.

To use Spicy Lyrics, put your secret key (sl_sk_...) in a file called
spicy_key.txt in the settings folder (right-click, "Open settings folder"),
then restart. Do not share that file.

The glass takes its colour from the album art, and words light up as they are
sung. Click a line to jump the song to it. Drag to move, drag the bottom-right corner to resize, mouse wheel for text
size, right-click for options.
"""

import asyncio
import ctypes
import json
import os
import random
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from bisect import bisect_right
from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, QUrl
from PySide6.QtGui import (QBrush, QColor, QCursor, QDesktopServices, QFont, QFontMetricsF, QImage,
                           QLinearGradient, QPainter, QPen)
from PySide6.QtWidgets import QApplication, QMenu, QWidget
from winrt.windows.media.control import (
    GlobalSystemMediaTransportControlsSessionManager as SessionManager,
    GlobalSystemMediaTransportControlsSessionPlaybackStatus as PlaybackStatus,
)
from winrt.windows.storage.streams import DataReader

VERSION = "1.1.0"
PROJECT_URL = "https://github.com/shouryap4132/floating-lyrics"

# The .exe unpacks itself to a temporary folder, so it keeps its files in AppData.
if getattr(sys, "frozen", False):
    DATA_DIR = Path(os.environ["APPDATA"]) / "FloatingLyrics"
    DATA_DIR.mkdir(parents=True, exist_ok=True)
else:
    DATA_DIR = Path(__file__).parent
SETTINGS_FILE = DATA_DIR / "settings.json"
API = "https://lrclib.net/api"
# LRCLIB asks apps to name themselves and link to their project page.
USER_AGENT = f"FloatingLyrics/{VERSION} ({PROJECT_URL})"
REQUEST_GAP = 0.3  # seconds between LRCLIB requests, as its docs ask
SPICY_API = "https://api.spicylyrics.org/v1"
SPICY_KEY_FILE = DATA_DIR / "spicy_key.txt"
CACHE_SECONDS = 29 * 24 * 3600  # Spicy Lyrics allows storing for 30 days at most
# Glass colours as (red, green, blue, opacity). Lower opacity = more see-through.
TINTS = {
    "Red": (90, 10, 10, 190),
    "Blue": (14, 28, 78, 190),
    "Green": (8, 56, 32, 190),
    "Purple": (48, 14, 74, 190),
    "Dark": (16, 16, 20, 190),
}
ALBUM = "Album art"
OPACITY = 190
GRIP = 22  # size of the resize corner, in pixels
TIMESTAMP = re.compile(r"\[(\d+):(\d+(?:\.\d+)?)\]")


# ---------------------------------------------------------------- Spotify

class NowPlaying:
    """Polls Windows for Spotify's current track, on a background thread."""

    def __init__(self):
        self.track = None  # (title, artist, album, duration_seconds)
        self.art = None  # album cover, as image file bytes
        self._loop = self._session = None
        self._seeked_at = 0.0
        self._position = 0.0
        self._read_at = time.monotonic()
        self._playing = False
        threading.Thread(target=lambda: asyncio.run(self._run()), daemon=True).start()

    def position(self):
        if not self._playing:
            return self._position
        return self._position + (time.monotonic() - self._read_at)

    def seek(self, seconds):
        """Jump Spotify to this point in the song."""
        session, loop = self._session, self._loop
        if session is None or loop is None:
            return
        seconds = max(0.0, seconds)
        # Move the lyrics at once; Spotify takes a moment to report the jump.
        self._position, self._read_at = seconds, time.monotonic()
        self._seeked_at = self._read_at

        async def change():
            await session.try_change_playback_position_async(int(seconds * 10_000_000))

        asyncio.run_coroutine_threadsafe(change(), loop)

    async def _run(self):
        self._loop = asyncio.get_running_loop()
        manager = None
        while True:
            try:
                manager = manager or await SessionManager.request_async()
                await self._poll(manager)
            except Exception:
                manager = None  # Spotify closed or changing tracks; try again
            await asyncio.sleep(0.4)

    async def _poll(self, manager):
        session = next(
            (s for s in manager.get_sessions()
             if "spotify" in s.source_app_user_model_id.lower()),
            None,
        )
        self._session = session
        if session is None:
            self.track, self._playing = None, False
            return

        info = await session.try_get_media_properties_async()
        timeline = session.get_timeline_properties()
        playing = session.get_playback_info().playback_status == PlaybackStatus.PLAYING

        # Spotify only reports the position now and then, so add the time
        # that has passed since it did.
        position = timeline.position.total_seconds()
        if playing:
            age = (datetime.now(timezone.utc) - timeline.last_updated_time).total_seconds()
            if 0 <= age < 3600:
                position += age

        if time.monotonic() - self._seeked_at > 1.0:  # not a stale pre-jump position
            self._position, self._read_at = position, time.monotonic()
        self._playing = playing
        try:
            self.art = await self._read_art(info)
        except OSError:
            pass  # the cover is not ready yet; keep the previous one
        duration = timeline.end_time.total_seconds()
        self.track = (info.title, info.artist, info.album_title, duration) if info.title else None

    async def _read_art(self, info):
        if not info.thumbnail:
            return None
        stream = await info.thumbnail.open_read_async()
        size = stream.size
        reader = DataReader(stream.get_input_stream_at(0))
        await reader.load_async(size)
        data = bytearray(size)
        reader.read_bytes(data)
        return bytes(data)


def album_colour(data):
    """The most prominent colour of the cover, darkened so white text reads."""
    image = QImage.fromData(data)
    if image.isNull():
        return None
    image = image.scaled(32, 32)
    buckets = {}
    for y in range(27):  # skip the bottom strip, where Spotify puts its logo
        for x in range(32):
            colour = image.pixelColor(x, y)
            saturation, value = colour.hsvSaturationF(), colour.valueF()
            if saturation > 0.25 and value > 0.15:
                buckets.setdefault(colour.hsvHue() // 24, []).append((saturation * value, colour))
    weights = {hue: sum(w for w, _ in found) for hue, found in buckets.items()}
    if sum(weights.values()) < 20:  # black-and-white cover
        return (30, 30, 34, OPACITY)
    found = buckets[max(weights, key=weights.get)]
    total = sum(w for w, _ in found)
    mix = QColor(*(round(sum(w * c.getRgb()[i] for w, c in found) / total) for i in range(3)))
    mix.setHsv(mix.hsvHue(), max(mix.hsvSaturation(), 160), min(max(mix.value(), 70), 105))
    return (mix.red(), mix.green(), mix.blue(), OPACITY)


# ---------------------------------------------------------------- Lyrics

_lrclib_turn = threading.Lock()  # requests go one at a time
_lrclib_ready_at = 0.0           # no request may start before this


def retry_delay(headers):
    """Seconds to wait after a 429 or 503: what the server says, plus jitter."""
    try:
        seconds = max(1.0, float(headers.get("Retry-After")))
    except (TypeError, ValueError):
        seconds = 60.0
    return seconds * (1 + random.uniform(0, 0.3))


def _get_json(path, **params):
    """Ask LRCLIB, following its rules. Returns None if there is no match."""
    global _lrclib_ready_at
    url = f"{API}/{path}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with _lrclib_turn:
        for attempt in range(3):
            time.sleep(max(0.0, _lrclib_ready_at - time.monotonic()))
            wait = REQUEST_GAP
            try:
                with urllib.request.urlopen(request, timeout=10) as response:
                    return json.load(response)
            except urllib.error.HTTPError as error:
                if error.code in (429, 503):
                    wait = retry_delay(error.headers)
                    if attempt == 2:
                        raise
                elif 400 <= error.code < 500:
                    return None  # not found, or a song it cannot look up
                else:
                    raise
            finally:
                _lrclib_ready_at = time.monotonic() + wait


def estimate_words(start, next_start, text):
    """Guess when each word is sung: longer words get more of the line."""
    matches = list(re.finditer(r"\S+", text))
    duration = min(next_start - start, max(1.0, len(text) * 0.09))
    total = sum(len(m[0]) + 1 for m in matches) or 1
    spans, at = [], start
    for m in matches:
        end = at + duration * (len(m[0]) + 1) / total
        spans.append((at, end, m.start(), m.end()))
        at = end
    return spans


def with_estimates(timed):
    """Turn [(seconds, line)] into [(seconds, line, word timings)]."""
    ends = [start for start, _ in timed[1:]] + [timed[-1][0] + 5] if timed else []
    return [(start, text, estimate_words(start, end, text))
            for (start, text), end in zip(timed, ends)]


def parse_synced(text):
    lines = []
    for raw in text.splitlines():
        stamps = TIMESTAMP.findall(raw)
        words = TIMESTAMP.sub("", raw).strip() or "♪"
        lines += [(int(m) * 60 + float(s), words) for m, s in stamps]
    return with_estimates(sorted(lines))


def _scalar(value):
    if value.startswith("'"):
        return value[1:-1].replace("''", "'")
    if value.startswith('"'):
        try:
            return json.loads(value)
        except ValueError:
            return value[1:-1]
    return value


def parse_lyricsfile(document):
    """Read LRCLIB's word-timed format (the "lines:" part of its YAML)."""
    lines, entry, indent, inside = [], None, None, False
    for raw in document.splitlines():
        if raw.rstrip() == "lines:":
            inside = True
            continue
        if not inside:
            continue
        if raw and raw[0] not in " -":
            break
        match = re.match(r"(\s*)(- )?(text|start_ms|end_ms):\s*(.*)$", raw)
        if not match:
            continue
        space, dash, key, value = match.groups()
        if dash:
            indent = len(space) if indent is None else indent
            entry = {}
            if len(space) == indent:
                entry["words"] = []
                lines.append(entry)
            elif lines:
                lines[-1]["words"].append(entry)
        # A key without a dash at line depth belongs to the line, not its last word.
        target = lines[-1] if not dash and len(space) == indent + 2 else entry
        target[key] = _scalar(value)

    result = []
    lines = [line for line in lines if "start_ms" in line]
    for number, line in enumerate(lines):
        text = line.get("text", "").strip() or "♪"
        start = int(line["start_ms"]) / 1000
        following = (int(lines[number + 1]["start_ms"]) / 1000
                     if number + 1 < len(lines) else start + 5)
        words = [w for w in line["words"] if "start_ms" in w and w.get("text", "").strip()]
        spans, cursor = [], 0
        for i, word in enumerate(words):
            piece = word["text"].strip()
            at = text.find(piece, cursor)
            if at < 0:
                continue
            cursor = at + len(piece)
            began = int(word["start_ms"]) / 1000
            if "end_ms" in word:
                ended = int(word["end_ms"]) / 1000
            elif i + 1 < len(words):
                ended = int(words[i + 1]["start_ms"]) / 1000
            else:
                ended = min(int(line.get("end_ms", following * 1000)) / 1000, began + 1.2)
            spans.append((began, ended, at, cursor))
        result.append((start, text, spans or estimate_words(start, following, text)))
    return sorted(result)


def has_word_timings(result):
    return bool(re.search(r"words:\s*\n\s*- ", result.get("lyricsfile") or ""))


def fetch_lyrics(title, artist, album, duration):
    """Return [(seconds, line, word timings), ...], or [] if there are no lyrics."""
    exact = _get_json("get", track_name=title, artist_name=artist,
                      album_name=album, duration=round(duration))
    if exact and has_word_timings(exact):
        return parse_lyricsfile(exact["lyricsfile"])

    # Looser search: drop suffixes like "- Remastered 2011" or "(feat. X)".
    short = re.sub(r"\s+-\s+.*$|\s*[(\[].*?[)\]]", "", title).strip() or title
    results = _get_json("search", track_name=short, artist_name=artist) or []

    def length_gap(result):
        return abs((result.get("duration") or 0) - duration)

    # Prefer a version with real word timings, if its length matches closely.
    worded = [r for r in results if has_word_timings(r) and length_gap(r) <= 2]
    if worded:
        return parse_lyricsfile(min(worded, key=length_gap)["lyricsfile"])
    if exact and exact.get("syncedLyrics"):
        return parse_synced(exact["syncedLyrics"])
    if exact:
        results.append(exact)

    synced = [r for r in results if r.get("syncedLyrics") and length_gap(r) <= 5]
    if synced:
        return parse_synced(min(synced, key=length_gap)["syncedLyrics"])

    # Untimed lyrics only: spread the lines evenly over the song (approximate).
    plain = next((r["plainLyrics"] for r in results
                  if r.get("plainLyrics") and length_gap(r) <= 5), "")
    words = [line.strip() for line in plain.splitlines() if line.strip()]
    return with_estimates([(i * duration / len(words), line) for i, line in enumerate(words)])


# ---------------------------------------------------------------- Spicy Lyrics

def spicy_key():
    key = os.environ.get("SPICY_LYRICS_SECRET_KEY", "")
    if not key:
        try:
            key = SPICY_KEY_FILE.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError):
            pass
    return key.strip()


def _spicy_get(path, key):
    request = urllib.request.Request(f"{SPICY_API}/{path}", headers={
        "Authorization": f"Bearer {key}", "User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)["Body"]


def _join_syllables(vocal, text, spans):
    """Append one vocal's syllables to a line, noting when each is sung."""
    joined = False
    for syllable in vocal.get("Syllables", []):
        piece = syllable.get("Text", "").strip()
        if not piece:
            continue
        if text and not joined:
            text += " "
        spans.append((syllable["StartTime"], syllable["EndTime"], len(text), len(text) + len(piece)))
        text += piece
        joined = syllable.get("IsPartOfWord", False)
    return text


def parse_spicy(body, duration):
    """Turn a Spicy Lyrics response into [(seconds, line, word timings)]."""
    kind = body.get("Type")
    if kind == "Static":
        texts = [line.get("Text", "").strip() for line in body.get("Lines", [])]
        texts = [text for text in texts if text]
        return with_estimates([(i * duration / len(texts), t) for i, t in enumerate(texts)])
    if kind == "Line":
        return with_estimates(sorted(
            (item["StartTime"], item["Text"].strip() or "\u266a")
            for item in body.get("Content", []) if "Text" in item))

    result = []
    for item in body.get("Content", []):
        lead = item.get("Lead")
        if not lead:
            continue
        spans = []
        text = _join_syllables(lead, "", spans)
        for backing in item.get("Background", []):
            text += " (" if text else "("
            inner = []
            words = _join_syllables(backing, "", inner)
            offset = len(text)
            spans += [(t0, t1, a + offset, b + offset) for t0, t1, a, b in inner]
            text += words + ")"
        if text:
            result.append((lead["StartTime"], text, spans))
    return sorted(result)


def spicy_credit(body):
    """The attribution the API's terms require, as [(label, link or None)]."""
    source = body.get("source")
    if source == "apple_music":
        return [("Lyrics from Apple Music", None)]
    if source != "spicy_lyrics":
        return [("Lyrics source unknown", None)]
    credit = [("Lyrics from Spicy Lyrics", None)]
    people = body.get("UploadAttribution") or {}
    for role, label in (("Uploader", "Uploaded by"), ("Maker", "Made by")):
        person = people.get(role)
        if person:
            credit.append((f"{label} {person.get('username', 'unknown')}", person.get("url")))
    return credit


def fetch_spicy(title, artist, album, duration, key):
    """Return (lines, credit), or None if Spicy Lyrics has nothing for this song."""
    query = urllib.parse.urlencode({"title": title, "artist": artist, "album": album,
                                    "duration": round(duration, 3), "limit": 5})
    results = _spicy_get(f"tracks/search?{query}", key).get("results", [])
    match = results[0] if results else None
    # A different version of a song has different timings, so only trust close matches.
    if not match or not (match["tier"] == "exact" or
                         match["tier"] == "likely" and abs(match["duration"] - duration) <= 2):
        return None
    body = _spicy_get(f"lyrics/{urllib.parse.quote(match['id'])}", key)
    lines = parse_spicy(body, duration)
    return (lines, spicy_credit(body)) if lines else None


def find_lyrics(track):
    """Return (lines, credit) from the best source available."""
    key, problem = spicy_key(), []
    if key:
        try:
            found = fetch_spicy(*track, key)
            if found:
                return found
        except urllib.error.HTTPError as error:
            if error.code in (401, 403):
                problem = [("Spicy Lyrics refused the key", None)]
        except (OSError, ValueError, KeyError):
            pass  # unreachable or unexpected answer: use the other source
    lines = fetch_lyrics(*track)
    return lines, ([("Lyrics from LRCLIB", None)] + problem if lines else problem)


# ---------------------------------------------------------------- Window

class AccentPolicy(ctypes.Structure):
    _fields_ = [("state", ctypes.c_int), ("flags", ctypes.c_int),
                ("colour", ctypes.c_uint), ("animation", ctypes.c_int)]


class CompositionData(ctypes.Structure):
    _fields_ = [("attribute", ctypes.c_int), ("data", ctypes.c_void_p),
                ("size", ctypes.c_size_t)]


def frost(hwnd, tint):
    """Ask Windows to blur what is behind the window and round its corners."""
    red, green, blue, opacity = tint
    policy = AccentPolicy(4, 0, opacity << 24 | blue << 16 | green << 8 | red, 0)  # 4 = acrylic
    data = CompositionData(19, ctypes.addressof(policy), ctypes.sizeof(policy))
    set_attribute = ctypes.windll.user32.SetWindowCompositionAttribute
    set_attribute.argtypes = [ctypes.c_void_p, ctypes.POINTER(CompositionData)]
    set_attribute(hwnd, ctypes.byref(data))

    rounded = ctypes.c_int(2)
    ctypes.windll.dwmapi.DwmSetWindowAttribute(
        ctypes.c_void_p(hwnd), 33, ctypes.byref(rounded), ctypes.sizeof(rounded))


class Overlay(QWidget):
    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.settings = {"x": 200, "y": 200, "w": 420, "h": 320, "size": 22,
                         "offset": 0.0, "colour": ALBUM}
        try:
            self.settings.update(json.loads(SETTINGS_FILE.read_text()))
        except (OSError, ValueError):
            pass

        self.player = NowPlaying()
        self.cache = {}
        self.loading = set()
        self.failures = 0     # lookups that failed in a row
        self.lines = []       # the text of each lyric line
        self.spans = []       # word timings of each line
        self.glow = []        # 0..1, how lit up each line is
        self.now = 0.0        # song position, in seconds
        self.credit = []      # [(label, link or None)] shown after the last line
        self.links = []       # [(area, link)] as last drawn
        self.starts = []      # when each line starts, if it can be jumped to
        self.areas = []       # [(area, line number)] as last drawn
        self.hover = None     # line under the mouse
        self.pressed = None   # where the left button went down
        self.art = None
        self.art_tint = TINTS["Dark"]
        self.tint = list(TINTS["Dark"])   # eases towards the wanted colour
        self.applied = None
        self.current = -1     # index of the line being sung
        self.rows = []        # (top, height, words) of each line once wrapped
        self.scroll = None    # eased towards the current line

        self.setWindowTitle("Lyrics")
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setMouseTracking(True)
        self.setMinimumSize(220, 120)
        s = self.settings
        self.setGeometry(s["x"], s["y"], s["w"], s["h"])
        if not QApplication.screenAt(self.geometry().center()):
            self.move(200, 200)  # saved spot is on a screen that is gone

        self.save_timer = QTimer(self, singleShot=True, interval=500)
        self.save_timer.timeout.connect(self.save)
        self.timer = QTimer(self, interval=16, timerType=Qt.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.timer.start()

    def showEvent(self, event):
        self.applied = None
        self.blend()

    # -- what to show

    def load(self, track):
        try:
            time.sleep(0.8)  # do not ask about songs that are being skipped past
            if self.player.track != track:
                return
            self.cache[track] = (time.time(), *find_lyrics(track))
            self.failures = 0
        except Exception:
            self.failures += 1  # network or server trouble: back off, then retry
            time.sleep(min(300, 5 * 2 ** (self.failures - 1)))
        finally:
            self.loading.discard(track)

    def current_lines(self):
        """The lines to display, their word timings, and the current index."""
        track = self.player.track
        self.credit, self.starts = [], []
        if track is None:
            return ["Play something on Spotify"], [[]], 0
        if track not in self.cache or time.time() - self.cache[track][0] > CACHE_SECONDS:
            if track not in self.loading:
                self.loading.add(track)
                threading.Thread(target=self.load, args=(track,), daemon=True).start()
            return ["…"], [[]], 0

        _, timed, self.credit = self.cache[track]
        if not timed:
            return ["No lyrics found for this song"], [[]], 0
        self.starts = [line[0] for line in timed]
        index = bisect_right(timed, self.now, key=lambda line: line[0]) - 1
        return [line[1] for line in timed], [line[2] for line in timed], index

    def blend(self):
        """Ease the glass towards the wanted colour."""
        if self.player.art != self.art:
            self.art = self.player.art
            self.art_tint = (self.art and album_colour(self.art)) or TINTS["Dark"]
        wanted = TINTS.get(self.settings["colour"], self.art_tint)
        self.tint = [now + (goal - now) * 0.08 for now, goal in zip(self.tint, wanted)]
        rounded = tuple(round(v) for v in self.tint)
        if rounded != self.applied:
            self.applied = rounded
            frost(int(self.winId()), rounded)

    def tick(self):
        before = self.now
        self.now = self.player.position() + self.settings["offset"]
        self.blend()
        lines, spans, current = self.current_lines()
        changed = lines != self.lines or current != self.current or self.now != before
        if lines != self.lines:
            self.lines, self.spans, self.scroll = lines, spans, None
            self.glow = [0.0] * len(lines)
            self.wrap()
        self.current = current

        for i, glow in enumerate(self.glow):
            goal = 1.0 if i == current else 0.0
            if glow != goal:
                self.glow[i] = goal if abs(goal - glow) < 0.01 else glow + (goal - glow) * 0.12
                changed = True

        target = self.rows[max(current, 0)][0] - self.height() * 0.22
        finished = (current == len(lines) - 1 and spans[-1]
                    and self.now > max(span[1] for span in spans[-1]) + 1)
        if self.credit and finished:  # scroll on so the credit is in view
            top, height, _ = self.rows[-1]
            bottom = top + height + self.settings["size"] * (1 + len(self.credit))
            target = max(target, bottom - self.height())
        if self.scroll is None:
            self.scroll = target
        elif abs(target - self.scroll) > 0.3:
            self.scroll += (target - self.scroll) * 0.1
            changed = True
        if changed:
            self.update()

    # -- drawing

    def text_font(self):
        font = QFont("Segoe UI")
        font.setPixelSize(self.settings["size"])
        font.setWeight(QFont.Bold)
        font.setHintingPreference(QFont.PreferNoHinting)  # lets words glide
        return font

    def wrap(self):
        """Place every word, so each one can be animated on its own."""
        metrics = QFontMetricsF(self.text_font())
        width = (self.width() - 40) / 1.04  # leave room for the current line to grow
        line_height, top = metrics.lineSpacing(), 0.0
        self.rows = []
        for text in self.lines:
            x, row, words = 0.0, 0, []
            for match in re.finditer(r"\S+\s*", text):
                word, start = match[0].rstrip(), match.start()
                size = metrics.horizontalAdvance(word)
                if x and x + size > width:
                    x, row = 0.0, row + 1
                # A word wider than the window (or unspaced text) is cut into pieces.
                while size > width and len(word) > 1:
                    cut = max(1, int(len(word) * width / size) - 1)
                    words.append((x, row, start, word[:cut]))
                    word, start, row = word[cut:], start + cut, row + 1
                    size = metrics.horizontalAdvance(word)
                words.append((x, row, start, word))
                x += size + metrics.horizontalAdvance(match[0][len(match[0].rstrip()):])
            height = (row + 1) * line_height
            self.rows.append((top, height, words))
            top += height + self.settings["size"] * 0.75

    def sung(self, line, start, length):
        """How much (0..1) of the characters at start..start+length has been sung."""
        if line != self.current:
            return 1.0 if line < self.current else 0.0
        if not self.spans[line]:
            return 1.0
        covered = 0.0
        for began, ended, first, last in self.spans[line]:
            progress = min(1.0, max(0.0, (self.now - began) / max(ended - began, 0.05)))
            reached = first + (last - first) * progress
            covered += max(0.0, min(start + length, reached) - max(start, first))
        inside = sum(max(0, min(start + length, last) - max(start, first))
                     for _, _, first, last in self.spans[line])
        return covered / inside if inside else 1.0

    def paintEvent(self, event):
        painter = QPainter(self)
        # Almost invisible, but without it clicks would fall through the glass.
        painter.fillRect(self.rect(), QColor(0, 0, 0, 2))
        painter.setRenderHints(QPainter.TextAntialiasing | QPainter.Antialiasing)
        painter.setFont(self.text_font())
        metrics = QFontMetricsF(self.text_font())
        size = self.settings["size"]
        self.areas = []

        for i, (top, height, words) in enumerate(self.rows):
            y = top - self.scroll
            if y + height < 0 or y > self.height():
                continue
            glow = self.glow[i]
            edge = max(0.0, min(1.0, min(y + height, self.height() - y) / (size * 2.0)))
            if i < len(self.starts):
                self.areas.append((QRectF(0, y - size * 0.35, self.width(), height + size * 0.7), i))
            dim = (0.5 if i == self.current + 1 else 0.34) * edge
            if i == self.hover:
                dim = max(dim, 0.75)
            bright = QColor(255, 255, 255, round(255 * (dim + (1.0 - dim) * glow)))
            faint = QColor(255, 255, 255, round(255 * (dim + (0.4 - dim) * glow)))

            painter.save()
            painter.translate(20, y + height / 2)
            painter.scale(1 + 0.04 * glow, 1 + 0.04 * glow)
            painter.translate(0, -height / 2)
            for x, row, start, word in words:
                done = self.sung(i, start, len(word))
                wide = metrics.horizontalAdvance(word)
                if done <= 0:
                    pen = faint
                elif done >= 1:
                    pen = bright
                else:  # a soft edge sweeping across the word being sung
                    soft = size * 0.35
                    front = x - soft + done * (wide + 2 * soft)
                    sweep = QLinearGradient(front - soft, 0, front + soft, 0)
                    sweep.setColorAt(0, bright)
                    sweep.setColorAt(1, faint)
                    pen = QPen(QBrush(sweep), 0)
                painter.setPen(pen)
                lift = size * 0.08 * glow * done * (2 - done)  # sung words rise a little
                baseline = row * metrics.lineSpacing() + metrics.ascent() - lift
                painter.drawText(QPointF(x, baseline), word)
            painter.restore()

        self.draw_credit(painter)

        painter.setPen(QColor(255, 255, 255, 70))  # resize corner
        for gap in (7, 12):
            painter.drawLine(self.width() - gap, self.height() - 5,
                             self.width() - 5, self.height() - gap)

    def draw_credit(self, painter):
        self.links = []
        if not self.credit or not self.rows:
            return
        font = self.text_font()
        font.setPixelSize(max(11, round(self.settings["size"] * 0.55)))
        painter.setFont(font)
        metrics = QFontMetricsF(font)
        top, height, _ = self.rows[-1]
        y = top + height + self.settings["size"] - self.scroll
        for label, link in self.credit:
            area = QRectF(20, y, metrics.horizontalAdvance(label), metrics.lineSpacing())
            if link and link.startswith("https://"):
                font.setUnderline(True)
                self.links.append((area, link))
            else:
                font.setUnderline(False)
            painter.setFont(font)
            painter.setPen(QColor(255, 255, 255, 140))
            painter.drawText(QPointF(20, y + metrics.ascent()), label)
            y += metrics.lineSpacing()

    def link_at(self, point):
        return next((link for area, link in self.links if area.contains(point)), None)

    # -- mouse and keyboard

    def line_at(self, point):
        return next((i for area, i in self.areas if area.contains(point)), None)

    def set_hover(self, line):
        if line != self.hover:
            self.hover = line
            self.update()

    def jump_to(self, line):
        if line is not None and line < len(self.starts):
            # The timing adjustment shifts lyrics against the song, so undo it.
            self.player.seek(self.starts[line] - self.settings["offset"])

    def in_grip(self, point):
        return point.x() > self.width() - GRIP and point.y() > self.height() - GRIP

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        link = self.link_at(event.position())
        if link:
            QDesktopServices.openUrl(QUrl(link))
        elif self.in_grip(event.position()):
            self.windowHandle().startSystemResize(Qt.RightEdge | Qt.BottomEdge)
        else:
            self.pressed = event.position()  # a click or the start of a drag

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.pressed is not None:
            self.pressed = None
            self.jump_to(self.line_at(event.position()))

    def leaveEvent(self, event):
        self.set_hover(None)

    def mouseMoveEvent(self, event):
        if self.pressed is not None:
            moved = (event.position() - self.pressed).manhattanLength()
            if moved >= QApplication.startDragDistance():
                self.pressed = None
                self.windowHandle().startSystemMove()
            return
        line = None if self.in_grip(event.position()) else self.line_at(event.position())
        self.set_hover(line)
        if self.link_at(event.position()) or line is not None:
            self.setCursor(Qt.PointingHandCursor)
        else:
            self.setCursor(Qt.SizeFDiagCursor if self.in_grip(event.position()) else Qt.ArrowCursor)

    def wheelEvent(self, event):
        step = 2 if event.angleDelta().y() > 0 else -2
        self.settings["size"] = max(12, min(60, self.settings["size"] + step))
        self.reflow()
        self.save_timer.start()

    def reflow(self):
        if self.lines:
            self.wrap()
            self.scroll = None
            self.tick()
            self.update()

    def resizeEvent(self, event):
        self.reflow()
        self.save_timer.start()

    def moveEvent(self, event):
        self.save_timer.start()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.close()

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        menu.addAction("Lyrics earlier (+0.5s)", lambda: self.nudge(0.5))
        menu.addAction("Lyrics later (-0.5s)", lambda: self.nudge(-0.5))
        colours = menu.addMenu("Glass colour")
        for name in (ALBUM, *TINTS):
            colours.addAction(name, lambda name=name: self.recolour(name))
        menu.addSeparator()
        menu.addAction("Open settings folder", lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(DATA_DIR))))
        menu.addAction("Close", self.close)
        menu.exec(QCursor.pos())

    def nudge(self, seconds):
        self.settings["offset"] += seconds
        self.save()

    def recolour(self, name):
        self.settings["colour"] = name
        self.save()

    def save(self):
        area = self.geometry()
        self.settings.update(x=area.x(), y=area.y(), w=area.width(), h=area.height())
        try:
            SETTINGS_FILE.write_text(json.dumps(self.settings))
        except OSError:
            pass

    def closeEvent(self, event):
        self.save()
        QApplication.quit()


if __name__ == "__main__":
    # Clicking the shortcut again must not open a second panel.
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    lock = kernel32.CreateMutexW(None, False, "floating-lyrics-single-instance")
    if ctypes.get_last_error() == 183:  # already running
        sys.exit()
    app = QApplication(sys.argv)
    overlay = Overlay()
    overlay.show()
    sys.exit(app.exec())
