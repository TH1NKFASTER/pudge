"""One release/file-name parser for Pudge, built on Anitomy (via ``anitopy``).

``parse_release_name`` returns a :class:`ParsedRelease` with everything the
name says (title, group, season, episode(s), version, resolution, source,
codecs, checksum, type) plus *safety* decisions made once for every caller:

* ``episode`` is an ``int`` only when the name identifies exactly one regular
  episode.  A range (``01-12``, ``01 ~ 25``), a fractional number (``12.5``),
  an extra (NCOP/NCED/PV/...) or a special (SP) gives ``episode=None`` — never
  ``12.5 -> 12``, ``01-12 -> 1`` or ``v2 -> 2``.
* ``episode_range`` keeps an explicit span; ``raw_episodes`` keeps the text.
* ``season=0`` (``S00E03``, which Anitomy does not read) is the specials
  season: ``episode`` is then the special's number, never a regular episode
  of the TV entry (callers check the season).
* ``double_episode_span`` accepts exactly one kind of span as playable: two
  consecutive regular episodes in one file (``- 01-02``, ``- 05 ~ 06``,
  ``S01E01-E02``), never a pack.

``anitopy`` is the pure-Python port of the original C++ Anitomy (MPL-2.0, no
compiled code, so it installs identically on arm64 and x86_64).  When it is
missing or raises, a small legacy fallback fills only the safety fields and
``parser_source`` says ``"legacy"``; callers keep their own historical parsers
as the primary result in that case.
"""

from __future__ import annotations

import re
import threading
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from .logging_utils import log_ignored

try:  # optional at import time: the app must start without it
    import anitopy as _anitopy
except Exception:  # noqa: BLE001 - any import failure means "not available"
    _anitopy = None

# anitopy keeps the name it is reading in class attributes: two threads (a library scan and a
# Nyaa search) mixed the words of their names, and the wrong episode stayed in the cache below.
_ANITOPY_LOCK = threading.Lock()


def _end_dash_loop() -> None:
    """Stop anitopy 2.1.1 at a name whose last word is a dash ("Show - S01E05 - .mkv").

    Its search for the episode title skips a lone dash and goes on after the next word; with
    no next word it began again at the first one, for ever. Only the dash is left: no title.
    """
    from anitopy.parser import Parser
    from anitopy.parser_helper import is_dash_character
    from anitopy.token import TokenFlags, Tokens

    search = Parser.search_for_episode_title
    unknown = TokenFlags.NOT_ENCLOSED | TokenFlags.UNKNOWN

    def search_for_episode_title(self: Any) -> None:
        word = Tokens.find(unknown)
        while word is not None and is_dash_character(word.content):
            after = Tokens.find_next(word, TokenFlags.BRACKET | TokenFlags.IDENTIFIER)
            if Tokens.distance(word, after) > 2:
                break
            if after is None:
                return
            word = Tokens.find_next(after, unknown)
        search(self)

    Parser.search_for_episode_title = search_for_episode_title


if _anitopy is not None:
    try:
        _end_dash_loop()
    except (ImportError, AttributeError):  # another anitopy: its own search
        log_ignored()

PARSER_VERSION = "anitomy-adapter-1"

# Anitomy ``anime_type`` values that are not numbered story episodes.
EXTRA_TYPES = {
    "ncop",
    "nced",
    "op",
    "ed",
    "opening",
    "ending",
    "pv",
    "preview",
    "cm",
    "menu",
    "trailer",
    "teaser",
    "commercial",
    "promo",
    "cd",
}
SPECIAL_TYPES = {"sp", "special", "specials", "sps", "omake", "picture drama", "recap"}
# The pinned anitopy never reports CM, Menu, Trailer, Omake, Recap... as a type
# ("Show - CM 01" came out as regular episode 1), so the name is checked too.
_TYPE_WORDS = "|".join(
    sorted(
        (re.escape(word).replace(r"\ ", r"\s*") for word in EXTRA_TYPES | SPECIAL_TYPES),
        key=len,
        reverse=True,
    )
)
_TYPE_NUMBER = r"(?:\s*[#.]?\s*\d{1,3}(?:[-.]\d{1,3})?(?:v\d+)?)"
_TITLE_TYPE_RE = re.compile(rf"(?i)\s[-–—]\s*(?P<kind>{_TYPE_WORDS}){_TYPE_NUMBER}?$")
_DASH_TYPE_RE = re.compile(
    rf"(?i)(?P<kind>{_TYPE_WORDS}){_TYPE_NUMBER}?(?:\s+shorts?)?(?=$|\s*[\[(]|\s+[-–—]\s|\.[A-Za-z0-9]{{2,4}}$)"
)
_BRACKET_TYPE_RE = re.compile(
    rf"(?i)(?<=.)[\[(]\s*(?P<kind>{_TYPE_WORDS})(?P<number>{_TYPE_NUMBER})?\s*[\])]"
)
# "NCOPa", "NCEDb", "NCOPv2", "S02NCOP1a": Anitomy knows only the bare word and its number, and
# the creditless openings of a BD batch went to the library as episodes waiting for subtitles.
_CREDITLESS_RE = re.compile(
    r"(?i)(?:(?<![a-z0-9])|(?<=S\d)|(?<=S\d\d))(?P<kind>NC(?:OP|ED))\d{0,2}[a-z]?(?:v\d+)?(?![a-z0-9])"
)
# A named SP/Special may be an AniList entry of its own; every other bonus clip
# (CM, Menu, Omake, Recap, Picture Drama...) follows the NCOP/NCED rules.
_NAMED_SPECIAL_KEYS = {"sp", "sps", "special", "specials"}
_NAMED_TYPE_KEYS = {word.replace(" ", "") for word in EXTRA_TYPES | SPECIAL_TYPES}
_RANGE_TAIL_RE = re.compile(r"^\s*[~\-–—]\s*0*(\d{1,4})\b")
_JP_EPISODE_RE = re.compile(r"第\s*0*(\d{1,4})\s*[話话集回]")
# "A Returner's Magic Should Be Special S02E08": a regular season's episode after the word, so
# the word is the title's (Anitomy reads the type "Special" and drops the episode).
_REGULAR_EPISODE_RE = re.compile(
    r"(?i)(?<![a-z0-9])S0*[1-9]\d?E(?P<episode>\d{1,4})(?:v\d+)?(?![a-z0-9])|第\s*0*(?P<cn>\d{1,4})\s*[話话集]"
)
# After that marker the word still makes a special when it follows right away ("S01E12 Special
# 1080p") or stands alone in brackets ("S01E13 (Special)"); an alternative title in brackets
# ("[A Returner's Magic Should Be Special]") does not.
_SPECIAL_AFTER_RE = re.compile(r"(?i)^[\s._-]*(?:[\[(]\s*)?(?:sp|sps|specials?|omake)(?![a-z])")
_SPECIAL_TAG_RE = re.compile(r"(?i)[\[(]\s*(?:sp|sps|specials?|omake)\s*\d*\s*[\])]")
# "Show - S00E03", "Show.S0E03": season 0 is the specials season (Anitomy does not read it).
_SEASON_ZERO_RE = re.compile(r"(?i)(?:^|[\s._\-\[(])S0{1,2}E0*(?P<episode>\d{1,4})(?:v\d+)?(?=$|[\s._\-\])])")
_LEGACY_RANGE_RE = re.compile(
    r"(?i)(?:^|[\s(\[_])(?:ep?\s*)?0*(\d{1,3})\s*(?:-|~|–|—|to)\s*(?:ep?\s*)?0*(\d{1,3})(?=$|[\s)\]_])"
)


@dataclass(frozen=True)
class ParsedRelease:
    raw_name: str
    title: str = ""
    group: str = ""
    season: int | None = None
    episode: int | None = None
    episode_range: tuple[int, int] | None = None
    raw_episodes: tuple[str, ...] = ()
    fractional: bool = False
    special: bool = False
    extra: bool = False
    anime_type: str = ""
    version: int | None = None
    resolution: str = ""
    source: str = ""
    video_codecs: tuple[str, ...] = ()
    audio: tuple[str, ...] = ()
    checksum: str = ""
    year: int | None = None
    episode_title: str = ""
    parser_source: str = "legacy"
    warnings: tuple[str, ...] = field(default=())
    # The episode number sits behind an explicit marker ([03], - 03, E03,
    # Episode 3, S01E03, 第3話), not a bare number that may be part of a title.
    explicit_episode: bool = False

    @property
    def unsafe_single_episode(self) -> bool:
        """True when the name must not be read as one regular episode."""
        return bool(self.episode_range or self.fractional or self.special or self.extra)


def anitomy_available() -> bool:
    return _anitopy is not None


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value if str(item).strip()]
    return [str(value)] if str(value).strip() else []


# No episode, season, year or version has more digits. Python's int() refuses a run of
# more than 4300 digits (ValueError), and a release name with one raised out of every
# parser built on this one.
_MAX_NUMBER_DIGITS = 9


def _int_or_none(value: Any) -> int | None:
    text = str(value or "").strip()
    # isdecimal, not isdigit: "①" and "²" are digits to isdigit() but int() refuses them,
    # and one such file or release name raised out of every parser built on this one.
    return int(text) if text.isdecimal() and len(text) <= _MAX_NUMBER_DIGITS else None


def _type_from_name(text: str, title: str, has_episode: bool) -> str:
    """The bonus-file kind (CM, Menu, Omake...) the name shows but anitopy did not type."""
    # "Show - CM 01", "Show - Omake01v2": anitopy keeps the word at the end of the title.
    match = _TITLE_TYPE_RE.search(title)
    if match is None:
        # "Show S2 - Teaser 01": anitopy calls it the episode title. Only right
        # after the first " - ": in "Show - 07 - Recap" it is episode 7's title.
        body = re.sub(r"^\s*(?:\[[^\]]*\]\s*)+", "", text)
        dash = re.search(r"\s[-–—]\s*", body)
        match = _DASH_TYPE_RE.match(body, dash.end()) if dash else None
    if match is None:
        # "[G] Show [Menu 01]"; a bare "(Recap)" next to an episode number is that episode's title.
        bracket = _BRACKET_TYPE_RE.search(text)
        if bracket is not None and (bracket.group("number") or not has_episode):
            match = bracket
    if match is None:
        match = _CREDITLESS_RE.search(text)
    return re.sub(r"\s+", " ", match.group("kind")).strip() if match else ""


def _legacy_only(name: str, warnings: list[str]) -> ParsedRelease:
    match = _LEGACY_RANGE_RE.search(re.sub(r"\[[^\]]*\]", " ", name))
    span = None
    if match:
        start, end = int(match.group(1)), int(match.group(2))
        if 1 <= start < end <= 500:
            span = (start, end)
    jp = _JP_EPISODE_RE.search(name)
    zero = _SEASON_ZERO_RE.search(name)
    episode = int(jp.group(1)) if jp and span is None else None
    if zero is not None and span is None:
        episode = int(zero.group("episode"))
    return ParsedRelease(
        raw_name=name,
        season=0 if zero is not None else None,
        episode=episode,
        episode_range=span,
        explicit_episode=episode is not None,
        parser_source="legacy",
        warnings=tuple(warnings),
    )


@lru_cache(maxsize=1024)  # ~1 KB per entry; 8192 held ~8 MB after a search
def parse_release_name(name: str) -> ParsedRelease:
    text = unicodedata.normalize("NFC", str(name or "")).strip()
    warnings: list[str] = []
    if _anitopy is None:
        warnings.append("anitomy_unavailable")
        return _legacy_only(text, warnings)
    try:
        with _ANITOPY_LOCK:
            data = _anitopy.parse(text) or {}
    except Exception as exc:  # noqa: BLE001 - a parser crash must not break search
        warnings.append(f"anitomy_error:{type(exc).__name__}")
        return _legacy_only(text, warnings)

    raw_episodes = tuple(_as_list(data.get("episode_number")))
    anime_type = " ".join(_as_list(data.get("anime_type")))
    type_key = anime_type.casefold().strip()
    episode_title = " ".join(_as_list(data.get("episode_title")))

    episode: int | None = None
    span: tuple[int, int] | None = None
    fractional = False
    if len(raw_episodes) >= 2:
        numbers = [_int_or_none(value) for value in raw_episodes]
        if all(number is not None for number in numbers):
            start, end = min(numbers), max(numbers)  # type: ignore[type-var]
            if start != end:
                span = (int(start), int(end))
            else:
                episode = int(start)
        else:
            fractional = any("." in value for value in raw_episodes)
            warnings.append("unparsed_episode_list")
    elif raw_episodes:
        value = raw_episodes[0]
        if value.isdecimal() and len(value) <= _MAX_NUMBER_DIGITS:
            episode = int(value)
        elif re.fullmatch(r"\d+\.\d+", value):
            fractional = True
            warnings.append("fractional_episode")
        else:
            warnings.append("non_numeric_episode")

    # Anitomy misses "01 ~ 25": it reports episode 01 and title "~ 25".
    tail = _RANGE_TAIL_RE.match(episode_title) if episode is not None else None
    if tail is not None and int(tail.group(1)) > episode:
        span = (episode, int(tail.group(1)))
        episode = None
        warnings.append("range_from_episode_title")

    if episode is None and span is None and not fractional:
        jp = _JP_EPISODE_RE.search(text)
        if jp:
            episode = int(jp.group(1))
            warnings.append("japanese_episode_marker")

    # Anitomy can consume a numeric title ("Ranma 1-2") as an episode
    # range. A year between that title and a separate final episode marker
    # proves the range belongs to the title, rather than to this file.
    final_marker = re.search(r"\((?:19|20)\d{2}\)\s+[-–—]\s*(\d{1,4})(?:v\d+)?(?=$|[\s\[(.])", text)
    if span is not None and final_marker is not None and not fractional:
        episode = int(final_marker.group(1))
        span = None
        raw_episodes = (final_marker.group(1),)
        warnings.append("explicit_episode_after_title_year")

    extra = any(part in EXTRA_TYPES for part in re.split(r"[\s/]+", type_key) if part)
    special = any(part in SPECIAL_TYPES for part in re.split(r"[\s/]+", type_key) if part)
    if not extra and not special:
        named = _type_from_name(text, str(data.get("anime_title") or ""), bool(raw_episodes))
        key = re.sub(r"\s+", "", named.casefold())
        if key in _NAMED_TYPE_KEYS:
            special = key in _NAMED_SPECIAL_KEYS
            extra = not special
            anime_type = f"{anime_type} {named}".strip()
            warnings.append("type_from_name")
    regular = _REGULAR_EPISODE_RE.search(text)
    after = text[regular.end() :] if regular else ""
    if special and regular and not (_SPECIAL_AFTER_RE.search(after) or _SPECIAL_TAG_RE.search(after)):
        special = False
        anime_type = ""  # the library would file the episode as an extra "Special"
        if episode is None and span is None and not fractional:
            episode = int(regular.group("episode") or regular.group("cn"))
            raw_episodes = (str(episode),)
        warnings.append("special_word_in_title")
    if type_key in {"ova", "ona", "oad"}:
        warnings.append("ova_numbering_may_differ")
    if span is not None or fractional or extra or special:
        episode = None

    explicit = False
    if episode is not None:
        number = rf"0*{episode}(?:v\d+)?"
        explicit = bool(
            re.search(rf"\[\s*(?:E|EP)?\s*{number}\s*\]", text, re.IGNORECASE)
            or re.search(rf"(?:^|\s)[-–—]\s*{number}(?=$|[\s\[(._])", text)
            or re.search(rf"(?i)(?:\bS\d{{1,2}}E|\bEP?\.?\s*|\bEpisode\s*|\d+x){number}(?!\d)", text)
            or re.search(rf"第\s*{number}\s*[話话集回]", text)
        )

    season_values = [_int_or_none(value) for value in _as_list(data.get("anime_season"))]
    seasons = sorted({value for value in season_values if value is not None})
    season = seasons[0] if len(seasons) == 1 else None
    if len(seasons) > 1:
        warnings.append("multiple_seasons")
    zero = _SEASON_ZERO_RE.search(text) if not seasons else None
    if zero is not None:
        # S00E03 is special 3 (a special, OVA or extra), never regular episode 3.
        season = 0
        warnings.append("season_zero")
        if span is None and not fractional and not extra and not special:
            episode, explicit = int(zero.group("episode")), True

    return ParsedRelease(
        raw_name=text,
        title=str(data.get("anime_title") or "").strip(),
        group=str(data.get("release_group") or "").strip(),
        season=season,
        episode=episode,
        episode_range=span,
        raw_episodes=raw_episodes,
        fractional=fractional,
        special=special,
        extra=extra,
        anime_type=anime_type,
        version=_int_or_none(data.get("release_version")),
        resolution=str(data.get("video_resolution") or "").strip(),
        source=" ".join(_as_list(data.get("source"))),
        video_codecs=tuple(_as_list(data.get("video_term"))),
        audio=tuple(_as_list(data.get("audio_term"))),
        checksum=str(data.get("file_checksum") or "").strip(),
        year=_int_or_none(data.get("anime_year")),
        episode_title=episode_title,
        parser_source="anitomy",
        warnings=tuple(warnings),
        explicit_episode=explicit,
    )


_BATCH_WORDS_RE = re.compile(r"(?i)\b(batch|complete|全集|全話|season\s*pack|vol(?:ume)?)\b")
# Cheap pre-check so library reads do not parse every single-episode name.
_DOUBLE_HINT_RE = re.compile(r"(?i)\d(?:v\d+)?\s*(?:[-~–—+&・]|and)\s*E?\d")


@lru_cache(maxsize=512)
def double_episode_span(name: str) -> tuple[int, int] | None:
    """``(n, n + 1)`` when the name is two consecutive episodes in one release.

    Both the parser and an explicit marker must agree: ``Show - 01-02``,
    ``Show - 05 ~ 06``, ``Show (01-02)`` or ``S01E01-E02``. A bare
    ``Show 2 - 03`` (sequel title + episode) is one episode, and packs,
    specials, extras, fractional numbers and season 0 are never doubles.
    """
    text = unicodedata.normalize("NFC", str(name or "")).strip()
    if not _DOUBLE_HINT_RE.search(text):
        return None
    parsed = parse_release_name(text)
    span = parsed.episode_range
    if span is None or span[1] != span[0] + 1 or span[0] < 1:
        return None
    if (
        parsed.fractional
        or parsed.special
        or parsed.extra
        or parsed.season == 0
        or len(parsed.raw_episodes) > 2
    ):
        return None
    if _BATCH_WORDS_RE.search(text):
        return None
    a, b = (rf"0*{value}(?:v\d+)?" for value in span)
    marker = (
        rf"(?:^|\s)[-–—]\s*{a}\s*(?:[-~–—+&]|and)\s*{b}(?=$|[\s\[(._\]])",
        rf"[\[(]\s*{a}\s*[-~–—+&]\s*{b}\s*[\])]",
        rf"(?i)\bS\d{{1,2}}E{a}\s*-?\s*E?{b}(?!\d)",
        rf"(?i)\bEp(?:isodes?)?\.?\s*{a}\s*[-~–—+&]\s*{b}(?!\d)",
        rf"第\s*{a}\s*[-~–—+&・]\s*{b}\s*[話回]",
    )
    if not any(re.search(pattern, text) for pattern in marker):
        return None
    return int(span[0]), int(span[1])
