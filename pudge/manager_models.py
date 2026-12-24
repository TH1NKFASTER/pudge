from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import time
from typing import Any, Iterable


@dataclass(slots=True)
class LibraryAnime:
    media_id: int
    title: str
    titles: list[str] = field(default_factory=list)
    synonyms: list[str] = field(default_factory=list)
    cover_url: str = ""
    site_url: str = ""
    status: str = ""
    progress: int = 0
    episodes: int | None = None
    format: str | None = None
    season_year: int | None = None
    start_date: str | None = None
    studio: str = ""
    media_status: str | None = None
    end_date: str | None = None
    mean_score: int | None = None
    user_score: float | None = None
    duration: int | None = None
    next_airing_episode: int | None = None
    next_airing_at: int | None = None
    relations: list[dict[str, Any]] = field(default_factory=list)
    # When the title was added to the AniList list (MediaList.createdAt, unix
    # seconds); 0 = unknown (rows built from other sources do not carry it).
    list_added_at: float = 0.0
    # Release search only, never stored: the place of a named sequel in its
    # chain of seasons ("Rakugo Shinjuu: Sukeroku Futatabi-hen" is season 2)
    # and the titles of the seasons before it, from the cached relation graph.
    # Releases call it "<first season title> S2"; 0 / empty = unknown.
    chain_season: int = 0
    chain_titles: list[str] = field(default_factory=list)

    @property
    def next_episode(self) -> int:
        return max(1, self.progress + 1)

    @property
    def released_episodes(self) -> int | None:
        if self.next_airing_episode:
            released = self.next_airing_episode - 1
            # AniList's cached nextAiringEpisode remains useful even before the
            # next metadata refresh. As soon as its airing timestamp passes, the
            # episode is considered released and can move to Waiting for
            # preparation / enter the 10-minute Nyaa retry loop.
            if self.next_airing_at and self.next_airing_at <= int(time.time()):
                released = self.next_airing_episode
            return max(0, released)
        return self.episodes


@dataclass(slots=True)
class NyaaRelease:
    title: str
    link: str
    torrent_url: str
    info_hash: str
    size_text: str
    size_bytes: int
    seeders: int
    leechers: int
    downloads: int
    trusted: bool
    remake: bool
    category_id: str = ""
    published: str = ""
    score: float = 0.0
    reasons: list[str] = field(default_factory=list)
    is_batch: bool = False
    group: str = ""
    # Score formula version + hash of every scoring input (settings, aliases,
    # SeaDex snapshot) — two scores are comparable only when both match.
    score_formula: str = field(default="", compare=False)
    score_context: str = field(default="", compare=False)
    mapped_media_episode: int | None = None
    raw_release_episode: int | None = None
    numbering_status: str = ""
    numbering_scheme: str = ""
    numbering_rule: str = ""
    numbering_revision: int = 0
    # False when the source does not report seeders (read-only RSS mirrors):
    # unknown is neither zero nor a known swarm.
    seeders_known: bool = True

    @property
    def magnet(self) -> str:
        if not self.info_hash:
            return self.torrent_url
        from urllib.parse import quote

        return f"magnet:?xt=urn:btih:{self.info_hash}&dn={quote(self.title)}"


@dataclass(slots=True)
class LibraryEpisode:
    media_id: int | None
    title: str
    episode: int | None
    video_path: Path
    media_episode: int | None = None
    release_episode: int | None = None
    subtitle_path: Path | None = None
    embedded_subtitle_id: int | None = None
    state: str = "local"
    torrent_hash: str = ""
    watched_at: float | None = None
    delete_after: float | None = None
    playback_position: float | None = None
    playback_duration: float | None = None
    playback_updated_at: float | None = None
    playback_active_seconds: float = 0.0
    subtitle_origin: str = ""
    # Two episodes in one file ("Show - 01-02"): the last episode it holds and,
    # once subtitles are prepared, where the second episode starts (seconds).
    media_episode_end: int | None = None
    part_boundary: float | None = None

    def __post_init__(self) -> None:
        # ``episode`` remains the backwards-compatible season-local alias.
        # Release filenames may use absolute numbering, so that identity must
        # never leak into AniList progress.
        if self.media_episode is None:
            self.media_episode = self.episode
        self.episode = self.media_episode
        if self.release_episode is None:
            self.release_episode = self.media_episode
        if self.media_episode_end is not None and (
            self.media_episode is None or int(self.media_episode_end) <= int(self.media_episode)
        ):
            self.media_episode_end = None

    @property
    def last_episode(self) -> int | None:
        """The highest episode this file holds (the same as ``media_episode`` for one episode)."""
        return self.media_episode_end if self.media_episode_end is not None else self.media_episode

    @property
    def held_episodes(self) -> range:
        """The episodes in this file: one, both of a two-episode file, none without a number."""
        if self.media_episode is None:
            return range(0)
        return range(int(self.media_episode), int(self.last_episode or self.media_episode) + 1)


def file_of_episode(items: Iterable[LibraryEpisode], number: int) -> LibraryEpisode | None:
    """The episode's own file among ``items``, else a two-episode file that holds it."""
    held = [item for item in items if int(number) in item.held_episodes]
    return next((item for item in held if item.media_episode_end is None), held[0] if held else None)


@dataclass(slots=True)
class DownloadItem:
    torrent_hash: str
    name: str
    state: str
    progress: float
    save_path: str
    content_path: str
    media_id: int | None = None
    episode: int | None = None
    media_episode: int | None = None
    release_episode: int | None = None
    is_batch: bool = False
    added_on: int = 0
    completed_on: int = 0
    raw: dict[str, Any] = field(default_factory=dict)
    media_episode_end: int | None = None

    def __post_init__(self) -> None:
        if self.media_episode is None:
            self.media_episode = self.episode
        self.episode = self.media_episode
        if self.release_episode is None:
            self.release_episode = self.media_episode
