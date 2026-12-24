"""Statistics answers kept while nothing they were built from changed.

A Statistics query takes one to two seconds (every event of the period, the words met, the
volume read), and the page asked again for each period it switched to, also for one it had
shown a moment before. Answers are kept here with a stamp of their inputs (cheap COUNT/MAX
queries over the tables Statistics reads, the local day and the time zone): a request with
the same stamp is answered at once; anything else is built as before.

``prefetch`` builds the other standard periods of the same filter in the background (one at a
time, only while background work is allowed), so switching between them is instant.

Memory: at most ``max_entries`` answers, kept as compact JSON text (a few hundred KB each);
answers not asked for during ``max_age`` are dropped by ``release_idle``.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from collections import OrderedDict
from typing import Any, Callable

from .logging_utils import log_ignored

# The periods the page offers as buttons (custom ranges are not built ahead).
STANDARD_PERIODS = ("7d", "30d", "year", "all")

# What Statistics is built from: a change to any of them changes the stamp.
STAMP_QUERIES = (
    "SELECT COUNT(*),COALESCE(MAX(rowid),0) FROM consumption_events",
    "SELECT COUNT(*),COALESCE(MAX(rowid),0) FROM consumption_event_media",
    "SELECT COUNT(*),COALESCE(MAX(rowid),0),COUNT(ended_at_utc),TOTAL(ended_at_utc),"
    "TOTAL(LENGTH(status)),TOTAL(LENGTH(metadata_json)) FROM consumption_sessions",
    "SELECT COUNT(*),COALESCE(MAX(rowid),0) FROM consumption_corrections",
    "SELECT COUNT(*),COALESCE(MAX(updated_at_utc),0),TOTAL(duration_seconds) FROM consumption_manual_entries",
    "SELECT COUNT(*),COALESCE(MAX(updated_at),0) FROM consumption_media",
    "SELECT COUNT(*),COALESCE(MAX(updated_at),0) FROM consumption_word_units",
    "SELECT COALESCE(MAX(reset_epoch),0),COALESCE(MAX(reset_at_utc),0) FROM consumption_history_state",
    "SELECT COUNT(*),COALESCE(MAX(rowid),0) FROM vn_capture_lines",
    # Light-novel words come from the chapter parses kept here. A parse is written as a new
    # row (INSERT OR REPLACE: a new rowid); no unindexed column is read, the table is large
    # (90 MB of parses: MAX(created_at) read all of it from disk, 0.3 s cold).
    "SELECT COUNT(*),COALESCE(MAX(rowid),0) FROM ln_parse_cache",
)


def statistics_stamp(database: Any) -> str:
    """Changes when anything Statistics is built from changes (and each local day)."""
    from .consumption_statistics import (
        STATISTICS_POLICY_VERSION,
        VOLUME_POLICY_VERSION,
        system_local_timezone_label,
    )

    parts = [
        str(STATISTICS_POLICY_VERSION),
        str(VOLUME_POLICY_VERSION),
        time.strftime("%Y-%m-%d"),
        system_local_timezone_label(),
    ]
    with database.connect() as conn:
        for sql in STAMP_QUERIES:
            try:
                row = conn.execute(sql).fetchone()
                parts.append("/".join(str(value) for value in tuple(row)))
            except Exception:  # noqa: BLE001 - a table missing in an older database
                log_ignored()
                parts.append("-")
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:32]


def query_key(scope: dict[str, Any] | None, limit: int, offset: int) -> str:
    """One request: the period and filter (dates only for a custom range), the journal page."""
    values = dict(scope or {})
    period = str(values.pop("period", "") or "30d")
    parts: dict[str, Any] = {
        "period": period,
        "kind": str(values.pop("kind", "") or "all"),
        "media_uuid": str(values.pop("media_uuid", "") or ""),
    }
    start = str(values.pop("start_date", "") or "")
    end = str(values.pop("end_date", "") or "")
    if period == "custom":
        parts["start_date"], parts["end_date"] = start, end
    parts.update(values)
    return json.dumps([parts, int(limit), int(offset)], sort_keys=True, default=str)


class StatisticsCache:
    def __init__(
        self,
        stamp: Callable[[], str],
        *,
        max_entries: int = 10,
        max_age: float = 600.0,
        idle_ok: Callable[[], bool] | None = None,
        logger: Any = None,
        clock: Callable[[], float] = time.monotonic,
        background: bool = True,
    ) -> None:
        self.stamp = stamp
        self.max_entries = int(max_entries)
        # Older than this an answer is built again (inputs the stamp does not see, e.g. a
        # book's length), and dropped by release_idle.
        self.max_age = float(max_age)
        self.idle_ok = idle_ok
        self.logger = logger
        self.clock = clock
        # False: no thread (tests call run_prefetch themselves).
        self.background = bool(background)
        self._entries: OrderedDict[str, tuple[str, float, str]] = OrderedDict()  # key -> (stamp, built, json)
        self._building: dict[str, threading.Lock] = {}
        self._queue: list[tuple[str, Callable[[], dict[str, Any]]]] = []
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------ public
    def get(self, key: str, build: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        """The kept answer when its stamp is current, else ``build()`` (kept for next time).
        Always a copy of its own: the caller may change it."""
        stamp = self._stamp()
        cached = self._fresh(key, stamp)
        if cached is not None:
            return json.loads(cached)
        with self._key_lock(key):
            # Built meanwhile (the background or another request): no second build.
            stamp = self._stamp()
            cached = self._fresh(key, stamp)
            if cached is not None:
                return json.loads(cached)
            result = build()
            self._store(key, stamp, result)
            return result

    def prefetch(self, jobs: list[tuple[str, Callable[[], dict[str, Any]]]]) -> int:
        """Build these in the background, one at a time (replaces what was still queued)."""
        with self._lock:
            self._queue = list(jobs)
            queued = len(self._queue)
        if queued and self.background:
            self._ensure_thread()
        return queued

    def run_prefetch(self) -> list[str]:
        """Build what is queued; stops when background work has to wait. Returns built keys."""
        built: list[str] = []
        while True:
            with self._lock:
                if not self._queue:
                    return built
                key, build = self._queue.pop(0)
            if not self._idle():
                with self._lock:
                    skipped = 1 + len(self._queue)
                    self._queue.clear()
                if self.logger is not None:
                    # Background work has to wait (a video playing, energy saving, heat): the
                    # page builds what it asks for itself.
                    self.logger.info(
                        "SKIP step=statistics.prefetch reason=background_wait queued=%s", skipped
                    )
                return built
            if self._fresh(key, self._stamp()) is not None:
                continue
            started = time.perf_counter()
            try:
                self.get(key, build)
            except Exception as exc:  # noqa: BLE001 - the page builds it when it asks
                if self.logger is not None:
                    self.logger.warning("SKIP step=statistics.prefetch error=%r", str(exc)[:200])
                continue
            built.append(key)
            if self.logger is not None:
                self.logger.info(
                    "EVENT statistics.prefetch ms=%.0f key=%s", (time.perf_counter() - started) * 1000, key
                )

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._queue.clear()

    def release_idle(self, force: bool = False) -> int:
        now = self.clock()
        with self._lock:
            old = [
                key
                for key, (_stamp, built, _text) in self._entries.items()
                if force or now - built >= self.max_age
            ]
            for key in old:
                del self._entries[key]
        return len(old)

    # ---------------------------------------------------------------- internals
    def _stamp(self) -> str:
        try:
            return str(self.stamp())
        except Exception:  # noqa: BLE001 - an unreadable stamp never matches: built again
            log_ignored()
            return "unknown:" + str(time.monotonic())

    def _idle(self) -> bool:
        if self.idle_ok is None:
            return True
        try:
            return bool(self.idle_ok())
        except Exception:  # noqa: BLE001 - not knowing means not idle
            log_ignored()
            return False

    def _fresh(self, key: str, stamp: str) -> str | None:
        with self._lock:
            entry = self._entries.get(key)
            if entry is None or entry[0] != stamp or self.clock() - entry[1] >= self.max_age:
                return None
            self._entries.move_to_end(key)
            return entry[2]

    def _store(self, key: str, stamp: str, result: dict[str, Any]) -> None:
        try:
            text = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
        except (TypeError, ValueError):
            return
        with self._lock:
            self._entries[key] = (stamp, self.clock(), text)
            self._entries.move_to_end(key)
            while len(self._entries) > self.max_entries:
                self._entries.popitem(last=False)

    def _key_lock(self, key: str) -> threading.Lock:
        with self._lock:
            lock = self._building.get(key)
            if lock is None:
                if len(self._building) > 64:
                    # Locks of keys nobody builds now (custom days clicked through).
                    for name in [name for name, held in self._building.items() if not held.locked()]:
                        del self._building[name]
                lock = self._building[key] = threading.Lock()
            return lock

    def _ensure_thread(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._run, name="pudge-statistics-prefetch", daemon=True)
            self._thread.start()

    def _run(self) -> None:
        while True:
            self.run_prefetch()
            with self._lock:
                if not self._queue:
                    self._thread = None
                    return
