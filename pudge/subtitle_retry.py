"""When a queued subtitle job that found nothing, or failed, runs again.

Pure rules, no state: what the worker's text says went wrong (a network error, a rate limit, a
validation that fails the same way every time, nothing uploaded yet) and how long to wait for it.
``SubtitleJob`` (subtitle_job.py) applies them, ``AnimeManager`` paces its own checks with them.
"""

from __future__ import annotations

import datetime
import hashlib
import re
from typing import Any

from .manager_models import LibraryAnime

NETWORK_MARKERS = (
    "httpx.connecterror",
    "httpx.connecttimeout",
    "httpx.readtimeout",
    "httpx.writetimeout",
    "httpx.pooltimeout",
    "httpx.remoteprotocolerror",
    "httpcore.connecterror",
    "httpcore.connecttimeout",
    "httpcore.readtimeout",
    "httpcore.writetimeout",
    "httpcore.pooltimeout",
    "httpcore.remoteprotocolerror",
    "temporary failure in name resolution",
    "name or service not known",
    "nodename nor servname provided",
    "network is unreachable",
    "connection refused",
    "connection reset by peer",
    "server disconnected",
    "dns lookup",
)

DETERMINISTIC_VALIDATION_MARKERS = (
    "all subtitle candidates failed synchronization/validation",
    "too_many_large_jumps",
    "full_range_oscillation",
    "no_stable_offset_cluster",
    "timeline_validation_failed",
    "timeline_segment_support_too_low",
    "timeline_unstable_segments",
    "timeline_weak_path",
)

# "Nothing on Jimaku yet" is waiting for an upload, not a failure that repeats.
NOT_FOUND_MARKERS = (
    "jimaku: no matching anime found",
    "jimaku: no sufficiently confident file found",
    "japanese subtitles not found yet",
    "subtitles not found yet",
)

# The same failure this many times in a row (a 20-minute timeout, one error) ends the
# automatic retries: the job asks the person (Action required) instead.
FAILURE_STREAK_CAP = 5
RETRY_EXHAUSTED = "subtitle_retry_exhausted"


def is_rate_limit(detail: str) -> bool:
    lowered = str(detail or "").casefold()
    return bool(
        "jimaku rate limited" in lowered
        or "429 too many requests" in lowered
        or re.search(r"\b429\b.*\btoo many requests\b", lowered)
    )


def is_network_error(detail: str) -> bool:
    """Return whether preparation failed because an external service was unreachable.

    A bare ``timeout`` is intentionally not enough: local ALASS/ffsubsync/OCR
    timeouts must continue using the user-selected subtitle interval.
    """
    lowered = str(detail or "").casefold()
    if is_rate_limit(lowered):
        return True
    if any(marker in lowered for marker in NETWORK_MARKERS):
        return True
    return bool(
        re.search(
            r"\bhttp(?: status)?[ :=]+(?:408|429|5\d\d)\b",
            lowered,
        )
    )


def lookup_incomplete(detail: str) -> bool:
    """The Jimaku lookup stopped on an error (unreachable, rate limited): it kept only the
    candidates found before, so its result says nothing final about the episode."""
    lowered = str(detail or "").casefold()
    return "jimaku api error" in lowered or is_rate_limit(lowered)


def failure_signature(detail: str, prepare_status: str = "") -> str:
    """Name a failed preparation so equal failures in a row can be counted."""
    lowered = str(detail or "").casefold()
    if prepare_status == "waiting_subtitles" or any(marker in lowered for marker in NOT_FOUND_MARKERS):
        return "not_found"
    if any(marker in lowered for marker in DETERMINISTIC_VALIDATION_MARKERS):
        return "validation"
    lines = [line.strip() for line in lowered.splitlines() if line.strip()]
    last = re.sub(r"\d+", "#", lines[-1] if lines else "")[:240]
    return "error:" + hashlib.sha1(last.encode("utf-8")).hexdigest()[:12]


def request_priority(request: dict[str, Any], default: int) -> int:
    """Queue priority stored with an upgrade check or rebuild, ``default`` without one."""
    try:
        return max(0, int(request.get("requeue_priority", default)))
    except (TypeError, ValueError):
        return default


def failure_backoff_seconds(*, poll_minutes: float, streak: int) -> float:
    """The configured interval, doubled for each identical failure before, at most a day."""
    configured = max(60.0, float(poll_minutes) * 60.0)
    return min(24 * 3600.0, configured * (2 ** max(0, min(int(streak) - 1, 16))))


def retry_delay_seconds(
    *,
    poll_minutes: float,
    attempts: int,
    detail: str,
) -> float:
    """Use the configured interval unless this is a network/service failure."""
    configured = max(1.0, float(poll_minutes) * 60.0)
    deterministic_validation = any(
        marker in str(detail or "").casefold() for marker in DETERMINISTIC_VALIDATION_MARKERS
    )
    if deterministic_validation:
        return max(configured, 6 * 3600.0)
    if is_rate_limit(detail):
        return configured
    if not is_network_error(detail):
        return configured
    if int(attempts) <= 12:
        return configured
    if int(attempts) <= 36:
        return max(configured, 3600.0)
    return max(configured, 6 * 3600.0)


def days_since(value: str | None) -> float | None:
    """Days since an AniList date ("2026-12-20", or without its day); None when unknown."""
    try:
        parts = [int(part) for part in str(value or "").strip().split("-")]
        day = datetime.date(parts[0], parts[1] if len(parts) > 1 else 12, parts[2] if len(parts) > 2 else 28)
    except (ValueError, IndexError):
        return None
    return float(max(0, (datetime.date.today() - day).days))


def finished_episode_days(anime: LibraryAnime, episode: int | None) -> float | None:
    """Days since an episode of a finished title came out: the last one on the title's end date,
    the others before it at the title's own pace (a week without a start date)."""
    ended = days_since(anime.end_date)
    total = int(anime.episodes or 0)
    if ended is None or episode is None or not 0 < int(episode) < total:
        return ended
    began = days_since(anime.start_date)
    pace = (began - ended) / (total - 1) if began is not None and began >= ended else 7.0
    return ended + pace * (total - int(episode))


def source_retry_delay_seconds(
    *,
    poll_minutes: float,
    media_status: str | None,
    minimum_seconds: float = 5 * 60.0,
    days: float | None = None,
) -> float:
    """Look for subtitles as often as new ones are likely.

    A new episode's come to Jimaku within hours or days: the configured short poll for three
    days, hourly for two weeks, then four times a day; the files of a title that ended long ago
    hardly change: once a day. ``days``: since the episode came out (a finished title) or came
    here. Without it a finished title is an old one and any other keeps the short poll. AniList
    calls a title finished on the day its last episode airs: that one was looked for once a day.
    """
    configured = max(float(minimum_seconds), float(poll_minutes) * 60.0)
    finished = str(media_status or "").strip().upper() == "FINISHED"
    if days is None:
        return max(configured, 24 * 3600.0) if finished else configured
    if days <= 3:
        return configured
    if days <= 14:
        return max(configured, 3600.0)
    return max(configured, (24 if finished and days > 45 else 6) * 3600.0)
