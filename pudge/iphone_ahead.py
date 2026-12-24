"""Episode copies made before a phone asks for them.

An episode whose video the iPhone does not decode (10-bit H.264 of many BD releases, VP9, AV1),
and every smaller copy, is re-encoded: a minute of waiting on the phone. Which one it asks for
next is mostly known: every episode it is offered has a score (iphone_next), and those with
MIN_SCORE or more are made ahead, the highest first, as many as fit in BYTES. Not the ones on a
phone already, and never one whose video is only copied: it is ready in seconds, and as big as
the source.

One at a time, in macOS's background state (process_priority.background_command), not while a
video is open in mpv, to save energy, in heat or in safe mode, and never into the disk's reserve.
A phone that needs the encoder goes first (``give_way``): two re-encodes at once would halve its
speed.

The same thread lets go of the copies nobody needs any more, of all the prepared ones
(IPhoneMedia._prune_videos): on the phone by now, watched, or not used for days. Those still
wanted are kept in use by every look.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, Callable

from . import disk_space
from .iphone_inventory import episodes_on_devices
from .iphone_next import NextEpisode, ranked

# Half a gigabyte an episode, two to three for a film.
BYTES = 4 * 1024**3
# The next episode of a title last played on a phone two weeks ago has 0.13.
MIN_SCORE = 0.15
# How long an episode a phone took counts for its title.
ASK_DAYS = 14
# How often the next copy is looked for (a few small queries while nothing changed).
CHECK_SECONDS = 120.0
# After a phone asked for a copy: it may ask for the next one at once (a queue of downloads).
QUIET_SECONDS = 60.0
# How often a running preparation asks whether it may go on.
HOLD_SECONDS = 5.0
# A copy this far is finished for the phone that asks for it: the rest takes about as long in the
# background as the whole episode at full speed (it runs at a tenth of it).
NEARLY_DONE = 0.9
_STATE = "iphone.video_ahead.v1"


class AheadRun:
    """The preparation going on now, and its state as a phone sees it once it asks for it."""

    def __init__(self, key: Any, hold: Callable[[], bool]) -> None:
        from .iphone_media import PrepareRun

        self.key = key
        self.job: dict[str, Any] = {"state": "preparing", "progress": 0.0, "message": ""}
        self.run = PrepareRun()
        self._hold = hold
        self._held_at = time.monotonic()
        self._lock = threading.Lock()
        self._taken = False

    def progress(self, value: float) -> None:
        self.job.update(progress=value)
        now = time.monotonic()
        if now - self._held_at >= HOLD_SECONDS:
            self._held_at = now
            if self._hold():
                self.end()

    def take(self) -> bool:
        """A phone waits for it from now on (False: it was ended already)."""
        with self._lock:
            self._taken = self._taken or not self.run.cancelled
            return self._taken

    def end(self) -> None:
        """Called off, unless a phone waits for it."""
        with self._lock:
            if not self._taken:
                self.run.cancel()


class AheadCopies:
    def __init__(self, media: Any) -> None:
        self.media = media
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._current: AheadRun | None = None
        self._last_ask = -QUIET_SECONDS
        # What was the case when nothing was left to make, and the copies that failed.
        self._settled: Any = None
        self._plan: list[NextEpisode] = []
        self._failed: set[tuple[int, str]] = set()
        self._logged = ""

    # ------------------------------------------------------------------ the phones' side
    def asked(self, row: dict[str, Any], quality: str) -> None:
        """A phone asks for this episode's copy now (a download, or Watch)."""
        self._last_ask = time.monotonic()
        media_id = int(row.get("media_id") or 0)
        if not media_id:
            return
        now = time.time()
        asks = self._asks(now)
        ask = {"at": round(now), "number": self.media._numbers(row)[1], "quality": quality}
        known = asks.get(media_id)
        if known and {**known, "at": 0} == {**ask, "at": 0} and now - known["at"] < 3600:
            return  # the same one again: a phone that asks until it is ready
        asks[media_id] = ask
        self.media.service.db.set_state(_STATE, json.dumps({str(key): asks[key] for key in sorted(asks)}))

    def give_way(self, key: Any, *, encodes: bool) -> dict[str, Any] | None:
        """A phone's preparation starts (called with the media lock held). The job of the same
        copy when it is nearly done here: the phone waits for that one. Otherwise what is made
        ahead ends, when the phone's needs the encoder too, and is made again later."""
        current = self._current
        if current is None:
            return None
        if current.key == key and current.job["progress"] >= NEARLY_DONE and current.take():
            return current.job
        if encodes or current.key == key:
            current.end()
        return None

    # ------------------------------------------------------------------ the thread
    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive() and not self._stop.is_set():
                return
            self._stop = threading.Event()
            self._thread = threading.Thread(
                target=self._loop, args=(self._stop,), name="pudge-iphone-ahead", daemon=True
            )
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        current = self._current
        if current is not None:
            current.run.cancel()

    def _loop(self, stop: threading.Event) -> None:
        while not stop.wait(CHECK_SECONDS):
            self.media.tidy_videos()
            try:
                while not stop.is_set() and self.check():
                    pass
            except Exception as exc:  # noqa: BLE001 - only a head start: the phone's request works anyway
                self._log_once("FAIL step=iphone.ahead error=" + repr(str(exc)[:200]))

    def check(self) -> bool:
        """Makes the first copy that is wanted and missing. True: look again, there may be more."""
        asks, held = self._asks(time.time()), episodes_on_devices(self.media.service.db)
        stamp = self._stamp(asks, held)
        if stamp is None:
            return False  # no phone is paired
        if stamp == self._settled:
            return False
        if (reason := self._waits()) is not None:
            self._log_once("WAIT step=iphone.ahead reason=" + reason)
            return False
        for wanted in self.wanted(asks, held):
            episode_id, quality = wanted.episode_id, wanted.quality
            if (episode_id, quality) in self._failed:
                continue
            # Touched: a copy still wanted is not the least recently used one.
            if self.media._prepared_video(episode_id, touch=True, quality=quality) is not None:
                continue
            if not self._has_room(episode_id, quality):
                self._log_once("WAIT step=iphone.ahead reason=free_space")
                return False
            return self._make(episode_id, quality)
        self._settled = stamp
        return False

    def _make(self, episode_id: int, quality: str) -> bool:
        current = AheadRun(self.media._job_key(episode_id, quality), self._held_by_mac)
        with self.media.lock:
            # Together with the phone's request, which holds this lock when it starts its own.
            if self.media.preparing():
                return False
            self._current = current
        self._logged = ""
        try:
            self.media._prepare_worker(episode_id, quality, ahead=current)
        finally:
            self._current = None
        done = current.job["state"] in {"ready", "failed"}
        if done and self.media._prepared_video(episode_id, quality=quality) is None:
            # It failed, or the file changed meanwhile: not again until Pudge restarts.
            self._failed.add((episode_id, quality))
        return done

    # ------------------------------------------------------------------ what and when
    def wanted(self, asks: dict[int, dict[str, Any]], held: set[int]) -> list[NextEpisode]:
        """The copies to have ready, the likeliest first."""
        plan: list[NextEpisode] = []
        taken = 0
        for episode in ranked(self.media.service.db, self.media.anime()["items"], asks, time.time()):
            if episode.score < MIN_SCORE:
                break
            if episode.episode_id in held:
                continue
            if not self.media.encodes(episode.episode_id, episode.quality, wait=True):
                continue
            size = self.media.copy_bytes(episode.episode_id, episode.quality)
            if taken + size <= BYTES:
                plan.append(episode)
                taken += size
        if [episode.episode_id for episode in plan] != [episode.episode_id for episode in self._plan]:
            self.media._log(
                "EVENT iphone.ahead plan=%s bytes=%s",
                ",".join(str(episode) for episode in plan) or "-",
                taken,
            )
        self._plan = plan
        return plan

    def score(self, episode_id: int) -> float:
        """How likely a phone asks for an episode of the plan (0: not in it)."""
        return max((item.score for item in self._plan if item.episode_id == episode_id), default=0.0)

    def _asks(self, now: float) -> dict[int, dict[str, Any]]:
        """media id -> the last episode a phone asked for: {"at", "number", "quality"}."""
        try:
            stored = json.loads(self.media.service.db.get_state(_STATE) or "{}")
            asks: dict[int, dict[str, Any]] = {
                int(key): {
                    "at": float(ask["at"]),
                    "number": int(ask["number"]),
                    "quality": str(ask["quality"]),
                }
                for key, ask in stored.items()
            }
        except (ValueError, TypeError, KeyError, AttributeError):
            return {}
        return {key: ask for key, ask in asks.items() if now - ask["at"] < ASK_DAYS * 86400}

    def _stamp(self, asks: dict[int, dict[str, Any]], held: set[int]) -> Any:
        """Changes with what ``wanted`` is built from; and every hour (a schedule unlocks an
        episode without a change here, a copy still wanted is touched again). None: no phone."""
        with self.media.service.db.connect() as conn:
            if not conn.execute("SELECT 1 FROM iphone_devices WHERE revoked=0 LIMIT 1").fetchone():
                return None
            episodes = tuple(conn.execute("SELECT COUNT(*),MAX(updated_at) FROM episodes").fetchone())
            anime = tuple(conn.execute("SELECT MAX(updated_at),SUM(progress) FROM anime").fetchone())
            played = tuple(conn.execute("SELECT MAX(started_at_utc) FROM consumption_sessions").fetchone())
        return episodes, anime, played, repr(sorted(asks.items())), sorted(held), int(time.time() // 3600)

    def _waits(self) -> str | None:
        """Why nothing may start now."""
        if self.media.preparing() or time.monotonic() - self._last_ask < QUIET_SECONDS:
            return "phone"
        return "mac" if self._held_by_mac() else None

    def _held_by_mac(self) -> bool:
        api = getattr(self.media.service, "api", None)
        return bool(getattr(getattr(api, "safe_mode", None), "active", False)) or not self.media._mac_idle()

    def _has_room(self, episode_id: int, quality: str) -> bool:
        """The copy fits above the reserve the disk keeps free (as for downloads)."""
        folder = Path(self.media.service.root) / "video"
        usage = disk_space.volume_usage(folder)
        if usage is None:
            return False
        library = getattr(getattr(getattr(self.media.service, "api", None), "config", None), "library", None)
        reserve = disk_space.free_space_reserve(
            usage[0], getattr(library, "disk_free_reserve_gb", 0.0) or 0.0
        )
        return usage[1] - self.media.copy_bytes(episode_id, quality) >= reserve

    def _log_once(self, line: str) -> None:
        """A line of the log when it is not the last one again (the same reason every look)."""
        if line != self._logged:
            self._logged = line
            self.media._log("%s", line)
