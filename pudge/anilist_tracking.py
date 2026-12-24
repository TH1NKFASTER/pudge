from __future__ import annotations

import hashlib
import json
import logging
import re
import time
import uuid
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Iterator

from .i18n import err
from .fsutil import atomic_write_json
from .models import AniListAnime, VideoIdentity
from .logging_utils import log_ignored


# The whole input: an AniList anime link or a bare number. A number anywhere (a MyAnimeList or
# AniDB link) pinned the wrong title.
_ANILIST_ID_RE = re.compile(
    r"\s*(?:(?:https?://)?(?:www\.)?anilist\.co/anime/(?P<link>\d+)(?:[/?#]\S*)?|(?P<id>\d+))\s*",
    re.IGNORECASE,
)


@dataclass(slots=True)
class TrackingPayload:
    video: str
    title: str
    media_id: int
    episode: int
    total_episodes: int | None
    threshold: float
    mapping_key: str
    # Two episodes in one file (audit 17А): the second episode and where it starts.
    episode_end: int | None = None
    part_boundary: float | None = None


def mapping_key(video: Path, identity: VideoIdentity) -> str:
    parent = str(video.expanduser().resolve().parent)
    identity_part = "|".join(
        [
            identity.title.casefold().strip(),
            str(identity.year or ""),
            str(identity.season or ""),
        ]
    )
    return hashlib.sha256(f"{parent}\0{identity_part}".encode("utf-8")).hexdigest()


def mappings_path(cache_dir: Path) -> Path:
    return cache_dir / "anilist" / "mappings.json"


def _load_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(path, payload, mode=0o600, ensure_ascii=False, indent=2)


def load_mapping(cache_dir: Path, key: str) -> AniListAnime | None:
    path = mappings_path(cache_dir)
    data = _load_json(path)
    item = data.get(key)
    if not isinstance(item, dict):
        return None
    expires_at = float(item.get("expires_at") or 0)
    if expires_at and expires_at < time.time():
        data.pop(key, None)
        _write_json(path, data)
        return None
    try:
        return AniListAnime(
            id=int(item["media_id"]),
            titles=[str(value) for value in item.get("titles", []) if value],
            synonyms=[str(value) for value in item.get("synonyms", []) if value],
            season_year=int(item["season_year"]) if item.get("season_year") else None,
            episodes=int(item["episodes"]) if item.get("episodes") else None,
            format=str(item["format"]) if item.get("format") else None,
            score=float(item.get("score") or 1000.0),
        )
    except (KeyError, TypeError, ValueError):
        return None


def save_mapping(
    cache_dir: Path,
    key: str,
    anime: AniListAnime,
    *,
    corrected: bool = False,
    ttl_hours: float = 24.0,
) -> None:
    path = mappings_path(cache_dir)
    data = _load_json(path)
    ttl = 28 * 24 if corrected else max(1.0, ttl_hours)
    data[key] = {
        "media_id": anime.id,
        "titles": anime.titles,
        "synonyms": anime.synonyms,
        "season_year": anime.season_year,
        "episodes": anime.episodes,
        "format": anime.format,
        "score": anime.score,
        "corrected": corrected,
        "expires_at": time.time() + ttl * 3600,
    }
    _write_json(path, data)


# A run's tracking file outlives mpv: the "count on close" helper starts as mpv
# exits and reads it a moment later. Old ones are removed at the next launch;
# a week is far longer than any player session (one left paused overnight lost its file
# with a day, and its episode was never counted).
TRACKING_FILE_MAX_AGE = 7 * 24 * 3600


def remove_stale_tracking_files(run_dir: Path, *, max_age: float = TRACKING_FILE_MAX_AGE) -> None:
    cutoff = time.time() - max_age
    try:
        paths = list(run_dir.glob("*.json"))
    except OSError:
        return
    for path in paths:
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink(missing_ok=True)
        except OSError:
            pass


def create_tracking_file(cache_dir: Path, payload: TrackingPayload) -> Path:
    run_dir = cache_dir / "anilist" / "runs"
    run_dir.mkdir(parents=True, exist_ok=True)
    remove_stale_tracking_files(run_dir)
    token = hashlib.sha256(
        f"{payload.video}\0{payload.media_id}\0{payload.episode}\0{time.time_ns()}".encode("utf-8")
    ).hexdigest()[:20]
    path = run_dir / f"{token}.json"
    _write_json(path, asdict(payload))
    return path


def read_tracking_file(path: Path) -> TrackingPayload:
    payload = _load_json(path)
    return TrackingPayload(
        video=str(payload["video"]),
        title=str(payload["title"]),
        media_id=int(payload["media_id"]),
        episode=int(payload["episode"]),
        total_episodes=int(payload["total_episodes"]) if payload.get("total_episodes") else None,
        threshold=float(payload["threshold"]),
        mapping_key=str(payload["mapping_key"]),
        episode_end=int(payload["episode_end"]) if payload.get("episode_end") else None,
        part_boundary=float(payload["part_boundary"]) if payload.get("part_boundary") else None,
    )


def update_tracking_media(path: Path, anime: AniListAnime) -> TrackingPayload:
    payload = read_tracking_file(path)
    payload.media_id = anime.id
    payload.title = anime.titles[0] if anime.titles else str(anime.id)
    payload.total_episodes = anime.episodes
    _write_json(path, asdict(payload))
    return payload


def parse_anilist_id(value: str) -> int:
    match = _ANILIST_ID_RE.fullmatch(value.strip())
    if not match:
        raise ValueError(err("cli.anilistIdRequired"))
    media_id = int(match.group("link") or match.group("id"))
    if media_id < 1:
        raise ValueError(err("cli.anilistIdPositive"))
    return media_id


# An episode that was watched but could not reach AniList (network error, rate
# limit, a 403 outage, mpv closed while the helper ran) waits here and is sent
# with the next AniList list refresh, so AniList never stays an episode behind.
# The watch itself is applied locally at once, and every list refresh lays the
# queued episode over AniList's progress until AniList has it. Queued episodes
# never expire: sending one again is harmless (AniList's progress is read first
# and never lowered).
PENDING_PROGRESS_KEY = "anilist_pending_progress"
# A list status queued longer ago than this is no longer the user's wish: dropped.
PENDING_STATUS_MAX_AGE = 30 * 24 * 3600
# AniList rejecting one entry's request (HTTP 400) is retried at this many refreshes.
PENDING_MAX_REJECTIONS = 5


@contextmanager
def _state_transaction(db: Any) -> Iterator[None]:
    """Run one queue read-modify-write as a single SQLite write transaction.

    The mpv helper, the window and the agent change the same queue from
    different processes; without the lock a flush clearing one entry wrote back
    its older copy and erased an episode queued meanwhile.
    """
    scope = getattr(db, "connection_scope", None)
    if not callable(scope):
        yield
        return
    with scope() as conn:
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        yield


def _load_blob(db: Any, key: str) -> dict[str, Any]:
    try:
        data = json.loads(db.get_state(key, "") or "{}")
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _mutate_blob(db: Any, key: str, mutate: Any) -> Any:
    with _state_transaction(db):
        data = _load_blob(db, key)
        before = json.dumps(data, sort_keys=True)
        result = mutate(data)
        if json.dumps(data, sort_keys=True) != before:
            if data:
                db.set_state(key, json.dumps(data, ensure_ascii=False))
            else:
                db.delete_state(key)
    return result


# Each queued status or score is one change with its own id ("op"). A flush removes only the
# change it sent: one queued while the request was on its way (AniList down again, a second
# click) used to be removed with it, and the older value stayed on AniList.
def _new_op() -> str:
    return uuid.uuid4().hex


def _entry_op(value: Any) -> str:
    return str(value.get("op") or "") if isinstance(value, dict) else ""


def _begin_sending(db: Any, key: str, name: str, op: str) -> bool:
    """Marks the change as being sent; False when it was replaced since it was read."""

    def mutate(data: dict[str, Any]) -> bool:
        value = data.get(name)
        if not isinstance(value, dict) or _entry_op(value) != op:
            return False
        value["sending"] = time.time()
        return True

    return bool(_mutate_blob(db, key, mutate))


def _end_sending(db: Any, key: str, name: str, op: str) -> None:
    """The change was not sent (AniList away): it waits for the next refresh as before."""

    def mutate(data: dict[str, Any]) -> None:
        value = data.get(name)
        if isinstance(value, dict) and _entry_op(value) == op:
            value.pop("sending", None)

    _mutate_blob(db, key, mutate)


def _finish(db: Any, key: str, name: str, op: str, newer: Any = None) -> None:
    """The change ``op`` is done (sent, or no longer to be sent): removed. A newer change queued
    meanwhile stays; ``newer(value)`` adjusts it to what AniList has now, False drops it."""

    def mutate(data: dict[str, Any]) -> None:
        value = data.get(name)
        if not isinstance(value, dict):
            return
        if _entry_op(value) == op:
            data.pop(name, None)
        elif newer is not None and not newer(value):
            data.pop(name, None)

    _mutate_blob(db, key, mutate)


def _pending_entries(db: Any) -> dict[str, dict[str, Any]]:
    return {
        str(key): value
        for key, value in _load_blob(db, PENDING_PROGRESS_KEY).items()
        if isinstance(value, dict)
    }


def queue_pending_progress(
    db: Any,
    *,
    media_id: int,
    episode: int,
    total_episodes: int | None,
    video: str,
    part_one: bool = False,
) -> None:
    item = {
        "media_id": int(media_id),
        "episode": int(episode),
        "total_episodes": int(total_episodes) if total_episodes else None,
        "video": str(video),
        "part_one": bool(part_one),
        "queued_at": time.time(),
    }

    def mutate(data: dict[str, Any]) -> None:
        data[f"{int(media_id)}:{int(episode)}"] = item

    _mutate_blob(db, PENDING_PROGRESS_KEY, mutate)


def clear_pending_progress(db: Any, media_id: int, episode: int) -> None:
    _mutate_blob(db, PENDING_PROGRESS_KEY, lambda data: data.pop(f"{int(media_id)}:{int(episode)}", None))


def _finish_progress(db: Any, item: dict[str, Any]) -> None:
    """The queued episode ``item`` is done: removed unless it was queued again since it was read
    (a rewatch after a progress reset keeps its own entry)."""
    name = f"{int(item['media_id'])}:{int(item['episode'])}"

    def mutate(data: dict[str, Any]) -> None:
        value = data.get(name)
        if isinstance(value, dict) and value.get("queued_at") == item.get("queued_at"):
            data.pop(name, None)

    _mutate_blob(db, PENDING_PROGRESS_KEY, mutate)


def drop_pending_progress(db: Any, media_id: int) -> int:
    """A progress reset takes back the title's episodes still waiting for AniList; returns how
    many. Sent later, they put the old progress back on AniList, marked the episode watched
    again and scheduled its file for deletion."""
    prefix = f"{int(media_id)}:"

    def mutate(data: dict[str, Any]) -> int:
        names = [name for name in data if str(name).startswith(prefix)]
        for name in names:
            data.pop(name, None)
        return len(names)

    return int(_mutate_blob(db, PENDING_PROGRESS_KEY, mutate) or 0)


def _reset_since_queued(db: Any, item: dict[str, Any]) -> bool:
    """The title's progress was reset after this episode was queued (while it was being sent)."""
    reset_at = getattr(db, "anime_progress_reset_at", None)
    if not callable(reset_at):
        return False
    try:
        return float(reset_at(int(item["media_id"])) or 0.0) > float(item.get("queued_at") or 0.0)
    except (KeyError, TypeError, ValueError):
        return False


def pending_progress(db: Any) -> list[dict[str, Any]]:
    return sorted(_pending_entries(db).values(), key=lambda item: (item["media_id"], item["episode"]))


def _queued_at(value: dict[str, Any]) -> float:
    try:
        return float(value.get("queued_at") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _title_progress(db: Any, media_id: int, *, until: float | None = None) -> list[dict[str, Any]]:
    """The queued episodes of one title (``until``: those queued before that time)."""
    return [
        item
        for item in pending_progress(db)
        if int(item["media_id"]) == int(media_id) and (until is None or _queued_at(item) < until)
    ]


# A list status the window set while AniList could not be reached (HTTP 403/429,
# no network): applied locally at once, sent with the next AniList list refresh,
# and kept over the refreshed list until then so the entry does not jump back.
# Each entry remembers the status AniList had when it was queued ("previous"):
# it is sent only while AniList still has that status, so a change made later
# on anilist.co (Completed, deleted) is never overwritten by an old click.
# "REMOVED" queues a deletion from the list.
PENDING_STATUS_KEY = "anilist_pending_status"
QUEUED_REMOVAL = "REMOVED"


def _status_entries(db: Any) -> dict[int, dict[str, Any]]:
    result: dict[int, dict[str, Any]] = {}
    for key, value in _load_blob(db, PENDING_STATUS_KEY).items():
        try:
            if isinstance(value, dict) and str(value.get("status") or ""):
                result[int(key)] = value
        except (TypeError, ValueError):
            continue
    return result


def _status_expired(value: dict[str, Any], now: float | None = None) -> bool:
    return (time.time() if now is None else now) - _queued_at(value) > PENDING_STATUS_MAX_AGE


def pending_statuses(db: Any) -> dict[int, str]:
    return {
        media_id: str(value["status"]).upper()
        for media_id, value in _status_entries(db).items()
        if not _status_expired(value)
    }


def _list_status(value: Any) -> str:
    status = str(value or "").strip().upper()
    return "" if status == QUEUED_REMOVAL else status


def queue_pending_status(db: Any, media_id: int, status: str, previous: str | None = None) -> None:
    """Queue ``status`` for the next refresh; ``previous`` is what AniList has now ("" = not listed).

    A second change keeps the first one's ``previous`` (AniList has not seen
    either); an older entry without one (queued by an earlier version) stays
    without, as the local status then no longer tells what AniList has. Going
    back to ``previous`` cancels the queued change.
    """
    target = str(status).upper()

    def mutate(data: dict[str, Any]) -> None:
        key = str(int(media_id))
        old = data.get(key) if isinstance(data.get(key), dict) else {}
        watched_at = max((_queued_at(item) for item in _title_progress(db, media_id)), default=0.0)
        entry: dict[str, Any] = {"status": target, "queued_at": time.time(), "op": _new_op()}
        if old and not _status_expired(old):
            if "previous" in old:
                entry["previous"] = old["previous"]
            earlier = list(old.get("earlier") or [])
            if watched_at > _queued_at(old):
                # Episodes were watched under the first change: it is sent before them.
                earlier.append({"status": old.get("status"), "queued_at": old.get("queued_at")})
            if earlier:
                entry["earlier"] = earlier
        elif previous is not None:
            entry["previous"] = _list_status(previous)
        # While the first change is being sent, going back is a change of its own: it goes
        # after the first one lands (the flush then moves its "previous" to what was sent).
        if (
            "previous" in entry
            and _list_status(target) == entry["previous"]
            and not old.get("sending")
            and not watched_at
        ):
            data.pop(key, None)
        else:
            data[key] = entry

    _mutate_blob(db, PENDING_STATUS_KEY, mutate)


def clear_pending_status(db: Any, media_id: int, reached: str | None = None) -> None:
    """Forget the queued status: a later one reached AniList (``reached``) or replaced it.

    A queued one being sent right now still lands after ``reached``: ``reached`` is then
    queued over it, so the older status does not stay on AniList."""

    def mutate(data: dict[str, Any]) -> None:
        key = str(int(media_id))
        old = data.get(key)
        if (
            reached is not None
            and isinstance(old, dict)
            and old.get("sending")
            and _list_status(reached) != _list_status(old.get("status"))
        ):
            data[key] = {
                "status": str(reached).upper(),
                "previous": _list_status(old.get("status")),
                "queued_at": time.time(),
                "op": _new_op(),
            }
        else:
            data.pop(key, None)

    _mutate_blob(db, PENDING_STATUS_KEY, mutate)


def _status_over(reached: str) -> Any:
    """For a status queued while another was being sent: AniList has ``reached`` now."""

    def adjust(newer: dict[str, Any]) -> bool:
        if "previous" not in newer:
            return True
        newer["previous"] = _list_status(reached)
        return _list_status(newer.get("status")) != newer["previous"]

    return adjust


def _drop_expired(db: Any, key: str, step: str, logger: Any) -> None:
    def mutate(data: dict[str, Any]) -> list[str]:
        expired = [
            name for name, value in data.items() if not isinstance(value, dict) or _status_expired(value)
        ]
        for name in expired:
            data.pop(name, None)
        return expired

    for name in _mutate_blob(db, key, mutate):
        logger.warning("SKIP step=%s media_id=%s reason=expired", step, name)


def _note_rejection(
    db: Any,
    key: str,
    keys: list[str],
    logger: Any,
    step: str,
    exc: Exception,
    ops: dict[str, str] | None = None,
) -> None:
    """Count a 400 for these queue entries; give up on them after PENDING_MAX_REJECTIONS.

    ``ops``: the changes that were sent; a newer change queued meanwhile is not counted."""

    def mutate(data: dict[str, Any]) -> list[str]:
        dropped = []
        for name in keys:
            value = data.get(name)
            if not isinstance(value, dict):
                continue
            if ops is not None and _entry_op(value) != ops.get(name, ""):
                continue
            value.pop("sending", None)
            value["rejections"] = int(value.get("rejections") or 0) + 1
            if value["rejections"] >= PENDING_MAX_REJECTIONS:
                data.pop(name, None)
                dropped.append(name)
        return dropped

    dropped = _mutate_blob(db, key, mutate)
    logger.warning(
        "SKIP step=%s keys=%s reason=rejected dropped=%s error=%r",
        step,
        ",".join(keys),
        ",".join(dropped),
        exc,
    )


def _status_sent(db: Any, media_id: int, op: str, step: dict[str, Any], reached: str) -> None:
    """AniList has the status of ``step`` now (the queued change ``op``, or one before it)."""

    def mutate(data: dict[str, Any]) -> None:
        name = str(media_id)
        value = data.get(name)
        if not isinstance(value, dict):
            return
        left = [item for item in value.get("earlier") or [] if _queued_at(item) > _queued_at(step)]
        same = _entry_op(value) == op
        if same and "earlier" not in value:
            data.pop(name, None)
            return
        value.pop("earlier", None)
        if left:
            value["earlier"] = left
        if same:
            value.pop("sending", None)
        if not _status_over(reached)(value) and not _title_progress(db, media_id, until=_queued_at(value)):
            data.pop(name, None)

    _mutate_blob(db, PENDING_STATUS_KEY, mutate)


def _send_status(db: Any, client: Any, logger: Any, media_id: int) -> tuple[int, bool]:
    """Send a title's queued status, or the first of its earlier ones that episodes were watched
    under. Returns how many were sent and whether the title may go on; raises when AniList as a
    whole cannot be reached."""
    from .providers.anilist import AniListError, entry_error_reason

    value = _status_entries(db).get(int(media_id))
    if value is None:
        return 0, True
    step = (value.get("earlier") or [value])[0]
    status = str(step.get("status") or "").upper()
    name, op = str(media_id), _entry_op(value)
    read_entry = getattr(client, "list_entry", None)
    try:
        if "previous" in value and callable(read_entry):
            entry = read_entry(media_id)
            remote = _list_status((entry or {}).get("status"))
            if remote == _list_status(status):
                _status_sent(db, media_id, op, step, remote)
                logger.info(
                    "SKIP step=anilist.pending_status media_id=%s status=%s reason=already", media_id, status
                )
                return 0, True
            if remote != _list_status(value.get("previous")):
                _finish(db, PENDING_STATUS_KEY, name, op)
                logger.warning(
                    "SKIP step=anilist.pending_status media_id=%s status=%s reason=changed_on_anilist "
                    "queued_over=%s anilist_now=%s",
                    media_id,
                    status,
                    value.get("previous") or "none",
                    remote or "none",
                )
                return 0, True
        if not _begin_sending(db, PENDING_STATUS_KEY, name, op):
            return 0, False  # changed while AniList was read: the newer change goes next time
        if status == QUEUED_REMOVAL:
            client.delete_list_entry(media_id)
        else:
            client.set_list_status(media_id, status)
    except AniListError as exc:
        reason = entry_error_reason(exc)
        if reason == "not_found":
            _finish(db, PENDING_STATUS_KEY, name, op)
            logger.warning(
                "SKIP step=anilist.pending_status media_id=%s reason=not_found error=%r", media_id, exc
            )
            return 0, True
        if reason:
            _note_rejection(
                db, PENDING_STATUS_KEY, [name], logger, "anilist.pending_status", exc, ops={name: op}
            )
            return 0, False
        _end_sending(db, PENDING_STATUS_KEY, name, op)
        logger.warning(
            "RETRY step=anilist.pending_status media_id=%s status=%s error=%r", media_id, status, exc
        )
        raise
    _status_sent(db, media_id, op, step, status)
    logger.info("DONE step=anilist.pending_status media_id=%s status=%s", media_id, status)
    return 1, True


# A score the user gave while AniList could not be reached: saved locally at
# once and sent with the next refresh (after the statuses). The last score per
# title wins; it expires like a queued status.
PENDING_SCORE_KEY = "anilist_pending_score"


def queue_pending_score(db: Any, media_id: int, score: float) -> None:
    entry = {"score": float(score), "queued_at": time.time(), "op": _new_op()}
    _mutate_blob(db, PENDING_SCORE_KEY, lambda data: data.__setitem__(str(int(media_id)), entry))


def clear_pending_score(db: Any, media_id: int, reached: float | None = None) -> None:
    """Forget the queued score: a later one reached AniList (``reached``) or replaced it.

    A queued one being sent right now still lands after ``reached``: ``reached`` is then
    queued over it, so the older score does not stay on AniList."""

    def mutate(data: dict[str, Any]) -> None:
        key = str(int(media_id))
        old = data.get(key)
        if (
            reached is not None
            and isinstance(old, dict)
            and old.get("sending")
            and _score_of(old) != float(reached)
        ):
            data[key] = {"score": float(reached), "queued_at": time.time(), "op": _new_op()}
        else:
            data.pop(key, None)

    _mutate_blob(db, PENDING_SCORE_KEY, mutate)


def _score_of(value: dict[str, Any]) -> float | None:
    try:
        return float(value["score"])
    except (KeyError, TypeError, ValueError):
        return None


def _score_entries(db: Any) -> dict[int, dict[str, Any]]:
    result: dict[int, dict[str, Any]] = {}
    for key, value in _load_blob(db, PENDING_SCORE_KEY).items():
        try:
            if isinstance(value, dict) and not _status_expired(value) and _score_of(value) is not None:
                result[int(key)] = value
        except (TypeError, ValueError):
            continue
    return result


def pending_scores(db: Any) -> dict[int, float]:
    return {media_id: float(value["score"]) for media_id, value in _score_entries(db).items()}


def _send_score(db: Any, client: Any, logger: Any, media_id: int) -> int:
    """Send a title's queued score (1 when sent); raises when AniList cannot be reached."""
    from .providers.anilist import AniListError, entry_error_reason

    value = _score_entries(db).get(int(media_id))
    if value is None:
        return 0
    score = float(value["score"])
    name, op = str(media_id), _entry_op(value)
    if not _begin_sending(db, PENDING_SCORE_KEY, name, op):
        return 0  # replaced since it was read: the newer score goes next time
    try:
        client.set_score(media_id, score)
    except AniListError as exc:
        reason = entry_error_reason(exc)
        if reason == "not_found":
            _finish(db, PENDING_SCORE_KEY, name, op)
            logger.warning(
                "SKIP step=anilist.pending_score media_id=%s reason=not_found error=%r", media_id, exc
            )
            return 0
        if reason:
            _note_rejection(
                db, PENDING_SCORE_KEY, [name], logger, "anilist.pending_score", exc, ops={name: op}
            )
            return 0
        _end_sending(db, PENDING_SCORE_KEY, name, op)
        logger.warning("RETRY step=anilist.pending_score media_id=%s score=%s error=%r", media_id, score, exc)
        raise
    # A newer score queued meanwhile stays (unless it is the same score, now on AniList).
    _finish(db, PENDING_SCORE_KEY, name, op, lambda newer: _score_of(newer) != score)
    logger.info("DONE step=anilist.pending_score media_id=%s score=%s", media_id, score)
    return 1


def progress_update_options(config: Any) -> dict[str, Any]:
    anilist = config.anilist
    return {
        "add_if_missing": anilist.add_if_missing,
        "update_when_rewatching": anilist.update_when_rewatching,
        "completed_to_rewatching_on_episode_one": anilist.completed_to_rewatching_on_episode_one,
        "complete_current_final": anilist.complete_current_final,
        "complete_rewatching_final": anilist.complete_rewatching_final,
    }


def status_after_watch(anime: Any, episode: int, total: int | None, config: Any) -> str:
    """The list status AniList will give the title for this episode ("": it stays), while AniList
    cannot be asked: a title started from Planning is watched, a finished one is Completed."""
    from .providers.anilist import progress_outcome

    if anime is None:
        return ""
    _target, status, _reason = progress_outcome(
        _list_status(anime.status) or None,
        int(anime.progress or 0),
        int(episode),
        int(total or anime.episodes or 0) or None,
        **progress_update_options(config),
    )
    return status or ""


def queued_changes(
    db: Any, config: Any, watched: dict[int, int] | None = None
) -> Callable[[int, str, int, int | None], tuple[str, int]]:
    """Lays what still waits for AniList over an entry of its list: ``(media id, status,
    progress, episodes)`` -> the status and progress it has once everything queued is sent.

    ``watched``: episodes counted here after the list was requested, so not in it yet either."""
    from .providers.anilist import progress_outcome

    steps: dict[int, list[tuple[float, str, int]]] = {}
    for media_id, value in _status_entries(db).items():
        if not _status_expired(value):
            for item in [*(value.get("earlier") or []), value]:
                steps.setdefault(media_id, []).append((_queued_at(item), str(item["status"]).upper(), 0))
    for item in pending_progress(db):
        steps.setdefault(int(item["media_id"]), []).append((_queued_at(item), "", int(item["episode"])))
    for media_id, episode in (watched or {}).items():
        steps.setdefault(int(media_id), []).append((float("inf"), "", int(episode)))
    options = progress_update_options(config)

    def laid_over(media_id: int, status: str, progress: int, total: int | None) -> tuple[str, int]:
        for _at, chosen, episode in sorted(steps.get(int(media_id), ())):
            if chosen:
                status = chosen
                continue
            target, reached, _reason = progress_outcome(
                _list_status(status) or None, progress, episode, total, **options
            )
            if target is not None:
                status, progress = reached or status, target
        return status, progress

    return laid_over


def _watched_locally(db: Any, video: Path) -> bool:
    lookup = getattr(db, "episode_by_path", None)
    if not callable(lookup) or not str(video):
        return False
    try:
        row = lookup(video)
    except Exception:  # noqa: BLE001 - only decides whether to schedule again
        log_ignored()
        return False
    return row is not None and str(getattr(row, "state", "") or "") == "watched"


def _count_locally(db: Any, config: Any, item: dict[str, Any], status: str, logger: Any = None) -> None:
    """The episode reached AniList: make sure the local side shows it watched too."""
    media_id, episode = int(item["media_id"]), int(item["episode"])
    if _reset_since_queued(db, item):
        # The title's progress was reset while this episode was on its way: the watch belongs
        # to the progress the reset took back (not marked watched, its file not scheduled).
        if logger is not None:
            logger.warning(
                "SKIP step=anilist.pending_progress media_id=%s episode=%s reason=progress_reset_while_sending",
                media_id,
                episode,
            )
        return
    video = Path(str(item.get("video") or ""))
    if item.get("part_one") or _watched_locally(db, video):
        # Part one of a two-episode file, or already applied when it was queued:
        # do not push its deletion time back.
        db.raise_anime_progress(media_id, episode)
        return
    db.schedule_cleanup(
        video,
        config.agent.delete_after_watched_hours,
        list_status=status,
        media_id=media_id,
        episode=episode,
    )


def _progress_counted(result: dict[str, Any]) -> bool:
    return bool(result.get("updated")) or str(result.get("reason") or "") == "already_at_or_above"


def _send_progress(
    db: Any, client: Any, config: Any, logger: Any, items: list[dict[str, Any]]
) -> tuple[int, bool]:
    """Send queued episodes of one title. Returns how many were counted and whether the title may
    go on; raises when AniList as a whole cannot be reached.

    Only the highest one is sent (one read and one write for a whole offline binge); the lower
    ones are covered by it."""
    from .providers.anilist import AniListError, entry_error_reason

    items = sorted(items, key=lambda item: int(item["episode"]))
    media_id, top = int(items[-1]["media_id"]), items[-1]

    def send(item: dict[str, Any], covered: int) -> dict[str, Any]:
        result = client.update_progress(
            media_id,
            int(item["episode"]),
            item.get("total_episodes"),
            watched_at=_queued_at(item),
            **progress_update_options(config),
        )
        logger.info(
            "RESULT step=anilist.pending_progress media_id=%s episode=%s updated=%s reason=%s progress=%s covered=%s",
            media_id,
            item["episode"],
            bool(result.get("updated")),
            str(result.get("reason") or ""),
            result.get("progress"),
            covered if _progress_counted(result) else 0,
        )
        if result.get("updated"):
            # A status chosen after these episodes stands over what they made of the entry.
            _status_follows(db, media_id, str(result.get("status") or ""), after=_queued_at(item))
        return result

    try:
        result = send(top, len(items))
        if _progress_counted(result):
            # The newest episode counts for every lower one queued with it.
            for item in items:
                _finish_progress(db, item)
                _count_locally(db, config, item, str(result.get("status") or ""), logger)
            return len(items), True
        if len(items) == 1:
            _finish_progress(db, top)
            return 0, True
        # The newest episode alone was not counted (a rewatch of a Completed
        # title starts at episode one): send them one by one, oldest first.
        counted = 0
        for item in items:
            result = send(item, 1)
            _finish_progress(db, item)
            if _progress_counted(result):
                counted += 1
                _count_locally(db, config, item, str(result.get("status") or ""), logger)
        return counted, True
    except AniListError as exc:
        reason = entry_error_reason(exc)
        if reason == "not_found":
            for item in items:
                _finish_progress(db, item)
            logger.warning(
                "SKIP step=anilist.pending_progress media_id=%s episodes=%s reason=not_found error=%r",
                media_id,
                ",".join(str(item["episode"]) for item in items),
                exc,
            )
            return 0, True
        if reason:
            keys = [f"{media_id}:{int(item['episode'])}" for item in items]
            _note_rejection(db, PENDING_PROGRESS_KEY, keys, logger, "anilist.pending_progress", exc)
            return 0, False
        logger.warning(
            "RETRY step=anilist.pending_progress media_id=%s episode=%s error=%r",
            media_id,
            top["episode"],
            exc,
        )
        raise


def _status_follows(db: Any, media_id: int, status: str, *, after: float) -> None:
    """Queued episodes were sent and left ``status`` on AniList: a status queued after them goes
    over it (it was taken for a change made on anilist.co and dropped)."""

    def mutate(data: dict[str, Any]) -> None:
        value = data.get(str(media_id))
        if not isinstance(value, dict) or "previous" not in value:
            return
        if _queued_at((value.get("earlier") or [value])[0]) >= after:
            value["previous"] = _list_status(status)

    _mutate_blob(db, PENDING_STATUS_KEY, mutate)


def flush_pending(
    db: Any,
    client: Any,
    config: Any,
    logger: Any,
    *,
    media_id: int | None = None,
    until: float | None = None,
) -> int:
    """Send what waits for AniList, each title's changes in the order they were made; returns how
    many AniList took. ``media_id``: only this title's (``until``: queued before that time).

    An error that concerns AniList as a whole (403, 429, 5xx, no network, a bad token) is raised
    and the rest stays queued; an error for one title (gone from AniList, a rejected request) does
    not hold back the others.

    Statuses of all titles used to go first: a title dropped after three more episodes had them
    refused, one paused after them went back to Watching, and one started and dropped during the
    same outage had no episode at all.
    """
    _drop_expired(db, PENDING_STATUS_KEY, "anilist.pending_status", logger)
    _drop_expired(db, PENDING_SCORE_KEY, "anilist.pending_score", logger)
    titles = (
        {int(media_id)}
        if media_id is not None
        else {int(item["media_id"]) for item in pending_progress(db)}
        | set(_status_entries(db))
        | set(_score_entries(db))
    )
    taken = 0
    for title in sorted(titles):
        going, before = True, None
        while going:
            value = _status_entries(db).get(title)
            since = _queued_at((value.get("earlier") or [value])[0]) if value is not None else None
            episodes = [
                item
                for item in _title_progress(db, title, until=until)
                if since is None or _queued_at(item) < since
            ]
            if before == (value, episodes):
                break  # nothing moved: the next refresh tries again
            before = (value, episodes)
            if episodes:
                sent, going = _send_progress(db, client, config, logger, episodes)
            elif since is not None and (until is None or since < until):
                sent, going = _send_status(db, client, logger, title)
            else:
                break
            taken += sent
    return taken + sum(_send_score(db, client, logger, title) for title in sorted(titles))


def send_queued_first(
    db: Any, client: Any, config: Any, logger: Any, media_id: int, *, until: float | None = None
) -> None:
    """Before a change of a title is sent: what waits for it goes first, in its order. Raises
    AniListError when AniList cannot be reached: the new change is then queued behind it."""
    from .providers.anilist import AniListError

    logger = logger or logging.getLogger("pudge")
    try:
        flush_pending(db, client, config, logger, media_id=media_id, until=until)
    except AniListError:
        raise
    except Exception as exc:  # noqa: BLE001 - the new change itself is still sent
        logger.warning("FAIL step=anilist.pending_title media_id=%s error=%r", media_id, str(exc)[:300])


def pending_summary(db: Any) -> dict[str, Any]:
    """What waits for AniList, for the window: episodes, titles, statuses."""
    progress = pending_progress(db)
    return {
        "episodes": len(progress),
        "titles": len({int(item["media_id"]) for item in progress}),
        "statuses": len(pending_statuses(db)),
        "scores": len(pending_scores(db)),
    }
