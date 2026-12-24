"""What stays of an episode whose library row goes: a better copy replaced it, or its file was deleted.

A phone names an episode by its row number and can bring the watch of its download days later.
Its place, watched mark and statistics then go to the copy that replaced the row, or count
without a file. On the Mac the better copy takes over the place and the parts watched.

Kept per row in the ``state`` table (``episode_gone:v1:<row id>``); ``Database.prune_history``
drops them after ``KEEP_SECONDS``.
"""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from . import watch_coverage

STATE_PREFIX = "episode_gone:v1:"
KEEP_SECONDS = 90 * 86400.0
_FIELDS = (
    "id",
    "media_id",
    "title",
    "episode",
    "media_episode",
    "media_episode_end",
    "part_boundary",
    "video_path",
    "torrent_hash",
    "state",
    "watched_at",
    "playback_duration",
)


def _key(episode_id: int) -> str:
    return f"{STATE_PREFIX}{int(episode_id)}"


def remember(conn: sqlite3.Connection, where: str, args: tuple[object, ...]) -> None:
    """Notes the rows ``where`` selects, in the transaction that deletes them next."""
    rows = conn.execute(f"SELECT * FROM episodes WHERE media_id IS NOT NULL AND {where}", args).fetchall()
    now = time.time()
    conn.executemany(
        "INSERT OR REPLACE INTO state(key,value,updated_at) VALUES(?,?,?)",
        [
            (
                _key(row["id"]),
                json.dumps({name: row[name] for name in _FIELDS if name in row.keys()}, ensure_ascii=False),
                now,
            )
            for row in rows
        ],
    )


def find(db: Any, episode_id: int) -> dict[str, Any] | None:
    """The fields of a deleted row (as ``episodes`` names them), or None."""
    try:
        value = json.loads(db.get_state(_key(episode_id), "") or "{}")
    except (TypeError, ValueError):
        return None
    if not isinstance(value, dict) or not value.get("media_id"):
        return None
    return {**dict.fromkeys(_FIELDS), **value}


def of_torrent(db: Any, torrent_hash: str) -> dict[str, Any] | None:
    """The deleted row of a torrent's episode (the last one deleted), or None."""
    from .database import STATE_PREFIX_SQL, state_prefix_bounds

    with db.connect() as conn:
        rows = conn.execute(
            f"SELECT value FROM state WHERE {STATE_PREFIX_SQL} ORDER BY updated_at DESC",
            state_prefix_bounds(STATE_PREFIX),
        ).fetchall()
    wanted = str(torrent_hash or "").casefold()
    for row in rows:
        gone = json.loads(row["value"])
        if wanted and str(gone.get("torrent_hash") or "").casefold() == wanted:
            return gone
    return None


def _span(row: Any) -> tuple[int | None, int | None]:
    first = row["media_episode"] if row["media_episode"] is not None else row["episode"]
    return first, row["media_episode_end"] if row["media_episode_end"] is not None else first


def successor(db: Any, gone: dict[str, Any]) -> int | None:
    """The row that has a deleted row's episode now: the same file listed again (under the
    identity it has now), else the title's copy of exactly the same episode(s)."""
    from .database import preferred_copy

    with db.connect() as conn:
        row = conn.execute("SELECT id FROM episodes WHERE video_path=?", (gone["video_path"],)).fetchone()
        if row is not None:
            return int(row["id"])
        rows = conn.execute("SELECT * FROM episodes WHERE media_id=?", (int(gone["media_id"]),)).fetchall()
        same = [row for row in rows if _span(row) == _span(gone)]
        return int(preferred_copy(same, db._folder_counts(conn, gone["media_id"]))["id"]) if same else None


def mark_watched(db: Any, gone: dict[str, Any], *, list_status: str | None = None) -> None:
    """A deleted episode was watched on a phone: the title counts it, and the phone's retry of
    the same mark is known as one."""
    now = time.time()
    status = str(list_status or "").strip()
    with db.connect() as conn:
        conn.execute(
            "UPDATE anime SET progress=MAX(progress,?),status=CASE WHEN ?!='' THEN ? ELSE status END,"
            "updated_at=? WHERE media_id=?",
            (int(_span(gone)[1] or 1), status, status, now, int(gone["media_id"])),
        )
        conn.execute(
            "UPDATE state SET value=? WHERE key=?",
            (
                json.dumps({**gone, "state": "watched", "watched_at": now}, ensure_ascii=False),
                _key(gone["id"]),
            ),
        )


def hand_over(db: Any, old: Path, new: Path, *, since: float | None) -> bool:
    """``old`` goes for ``new``, a better copy of the same episode, which takes over its watch.

    The later of the two places stays; seconds and parts watched add up. ``old`` watched after
    ``since`` (when the replacement was started; None: when ``new`` was downloaded): ``new`` is
    watched too and goes when ``old`` would have. Watched before: ``new`` was fetched for a rewatch.
    """
    with db.connection_scope() as conn:
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        before, after = (
            conn.execute("SELECT * FROM episodes WHERE video_path=?", (str(path),)).fetchone()
            for path in (old, new)
        )
        if before is None or after is None or before["id"] == after["id"]:
            return False
        if _span(before)[0] != _span(after)[0]:
            return False  # another episode's timeline
        now = time.time()
        db.move_playlist_items(conn, old, new)
        watched_at = float(before["watched_at"] or 0.0)
        since = after["downloaded_at"] if since is None else since
        if (
            before["state"] == "watched"
            and before["delete_after"] is not None
            and since is not None
            and watched_at >= float(since)
            and _span(before) == _span(after)
        ):
            conn.execute(
                "UPDATE episodes SET state='watched',watched_at=?,delete_after=?,playback_position=NULL,"
                "playback_duration=NULL,playback_updated_at=NULL,playback_active_seconds=0,updated_at=? "
                "WHERE id=? AND state!='watched'",
                (watched_at, before["delete_after"], now, after["id"]),
            )
            return True
        parts = watch_coverage.load(db, old, now=now)
        watch_coverage.clear(db, old)
        if after["state"] == "watched":
            return True
        if before["playback_position"] is not None and float(before["playback_updated_at"] or 0.0) > float(
            after["playback_updated_at"] or 0.0
        ):
            conn.execute(
                "UPDATE episodes SET playback_position=?,playback_updated_at=?,"
                "playback_duration=COALESCE(playback_duration,?),updated_at=? WHERE id=?",
                (
                    before["playback_position"],
                    before["playback_updated_at"],
                    before["playback_duration"],
                    now,
                    after["id"],
                ),
            )
        conn.execute(
            "UPDATE episodes SET playback_active_seconds=playback_active_seconds+? WHERE id=?",
            (float(before["playback_active_seconds"] or 0.0), after["id"]),
        )
        if parts["intervals"]:
            watch_coverage.record(
                db,
                new,
                parts["intervals"],
                duration=watch_coverage.load(db, new, now=now)["duration"] or parts["duration"],
                end_reached=parts["end_reached"],
                now=now,
            )
    return True
