"""Which episodes a phone asks for next, by a score from 0 to 1.

score = closeness x recency x phone, and FIRST_EPISODE more for the first one of a new title

* closeness: 1 for the episode begun and not finished, 0.9 for the next one, 0.5 for the one
  after it, 0 for later ones: nobody asks for an episode while the one two before it was not
  begun;
* recency: half after every HALF_LIFE_DAYS since the title was played (on any device) or a phone
  took an episode of it. A title being watched or planned that nobody began yet counts from the
  day its episode came, at NOT_BEGUN of that;
* phone: 1 for a title last played on a phone or of which one took an episode lately, else the
  share of the episodes played on phones in the last HISTORY_DAYS.

A title waits for weeks until somebody has the time for it, and then its first episode is asked
for: that one keeps FIRST_EPISODE however long its file has been here or since it was opened for
a look (behind what is being watched now), as long as phones play anything.

The copies made ahead go by it (iphone_ahead).
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any, Iterable

CLOSENESS = {0: 1.0, 1: 0.9, 2: 0.5}
HALF_LIFE_DAYS = 5.0
HISTORY_DAYS = 30.0
NOT_BEGUN = 0.4
FIRST_EPISODE = 0.3
_DAY = 86400.0


@dataclass(frozen=True)
class NextEpisode:
    episode_id: int
    media_id: int
    number: int
    quality: str
    score: float

    def __str__(self) -> str:
        return f"{self.media_id}:{self.number}={self.score:.2f}"


@dataclass(frozen=True)
class Play:
    media_id: int
    number: int
    on_phone: bool
    at: float


def recent_plays(conn: Any, now: float) -> list[Play]:
    """The episodes played in the last HISTORY_DAYS, the last one first (Statistics' sessions:
    of the Mac and, once they synced, of the phones; none when they are not there)."""
    try:
        phones = {str(row["id"]) for row in conn.execute("SELECT id FROM iphone_devices")}
        rows = conn.execute(
            "SELECT m.current_library_id AS item,s.device_id AS device,MAX(s.started_at_utc) AS at "
            "FROM consumption_sessions s JOIN consumption_media m ON m.media_uuid=s.primary_media_uuid "
            "WHERE s.kind='anime' AND s.started_at_utc>? GROUP BY m.current_library_id,s.device_id "
            "ORDER BY at DESC",
            (now - HISTORY_DAYS * _DAY,),
        ).fetchall()
    except sqlite3.OperationalError:  # a library from before Statistics or the phones
        return []
    plays = []
    for row in rows:
        media_id, _colon, number = str(row["item"]).partition(":")
        if media_id.isdigit() and number.isdigit():
            plays.append(Play(int(media_id), int(number), str(row["device"]) in phones, float(row["at"])))
    return plays


def _phone_share(plays: Iterable[Play]) -> float:
    everywhere = {(play.media_id, play.number) for play in plays}
    phones = {(play.media_id, play.number) for play in plays if play.on_phone}
    return len(phones) / len(everywhere) if everywhere else 0.0


def ranked(
    db: Any, titles: list[dict[str, Any]], asks: dict[int, dict[str, Any]], now: float
) -> list[NextEpisode]:
    """The episodes of ``titles`` (as the phone lists them, IPhoneMedia.anime) a phone may ask
    for next, the likeliest first. ``asks``: media id -> the last one it took ({"at", "number",
    "quality"})."""
    with db.connect() as conn:
        plays = recent_plays(conn, now)
        wanted = {
            int(row["media_id"])
            for row in conn.execute(
                "SELECT media_id FROM anime WHERE status IN ('CURRENT','REPEATING','PLANNING')"
            )
        }
        # Also what mpv knows without Statistics; and the day each file came.
        played: dict[int, float] = {}
        came: dict[int, float] = {}
        for row in conn.execute(
            "SELECT id,media_id,downloaded_at,MAX(COALESCE(playback_updated_at,0),COALESCE(watched_at,0)) AS at "
            "FROM episodes WHERE media_id IS NOT NULL"
        ):
            media_id = int(row["media_id"])
            played[media_id] = max(float(row["at"] or 0), played.get(media_id, 0.0))
            came[int(row["id"])] = float(row["downloaded_at"] or 0)
    share = _phone_share(plays)
    latest_quality = max(asks.values(), key=lambda ask: ask["at"], default={"quality": "original"})["quality"]
    found: list[tuple[float, int, NextEpisode]] = []
    for place, title in enumerate(titles):
        media_id, progress = int(title["mediaId"] or 0), int(title["progress"] or 0)
        episodes = sorted(
            (
                (int(item["number"]), int(item.get("numberEnd") or item["number"]), item)
                for item in title["episodes"]
            ),
            key=lambda entry: entry[0],
        )
        if not media_id or not episodes:
            continue
        mine = [play for play in plays if play.media_id == media_id]
        ask = asks.get(media_id)
        latest = mine[0].number if mine else 0
        # Watched to its end, and here to be watched again: from the one played last.
        again = all(last <= progress for _first, last, _item in episodes)
        if again:
            begun = latest
        else:
            begun = max(
                progress,
                latest,
                *(last for _first, last, item in episodes if float(item["position"] or 0) > 0),
            )
        at = max(mine[0].at if mine else 0.0, played.get(media_id, 0.0), float(ask["at"]) if ask else 0.0)
        interest = 1.0
        # Its first episode is still the one to watch.
        new = not progress and begun <= episodes[0][1] and media_id in wanted
        if new and not at:
            at, interest = came.get(int(episodes[0][2]["id"]), 0.0), NOT_BEGUN
        elif not at:
            continue
        interest *= 0.5 ** (max(0.0, now - at) / _DAY / HALF_LIFE_DAYS)
        if ask is None and not (mine and mine[0].on_phone):
            interest *= share
        for first, last, item in episodes:
            step = 0 if first <= begun <= last else first - begun
            if not step and 0 < last <= progress and not float(item["position"] or 0):
                continue  # it was finished
            score = CLOSENESS.get(step, 0.0) * interest
            if new and item is episodes[0][2] and first < 2 and (share or asks):
                score = min(1.0, score + FIRST_EPISODE)
            if score:
                quality = str(ask["quality"] if ask else latest_quality)
                episode = NextEpisode(int(item["id"]), media_id, first, quality, score)
                found.append((-episode.score, place, episode))
    return [episode for _score, _place, episode in sorted(found, key=lambda entry: entry[:2])]
