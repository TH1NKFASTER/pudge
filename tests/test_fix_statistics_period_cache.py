"""User: "при изменении интервала в статистике она очень долго пересчитывается".

Every period switch built the whole answer again in a worker process (1-2 s, the words list
after it). Answers are now kept with a stamp of their inputs and the other period buttons
of the shown filter are built in the background, so switching between them is instant; any
change to what Statistics reads (an interval, a correction, a manual entry, parsed words,
the day) builds the answer again. Invented data only.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest

from pudge import low_ram, statistics_cache, web_app
from pudge.config import AppConfig, write_config
from pudge.consumption import ConsumptionLedger
from pudge.consumption_statistics import ConsumptionStatistics
from pudge.database import Database
from pudge.statistics_cache import StatisticsCache, query_key, statistics_stamp


class Source:
    def __init__(self) -> None:
        self.stamp = "a"
        self.builds: list[str] = []

    def builder(self, name: str):
        def build() -> dict:
            self.builds.append(name)
            return {"name": name, "n": len(self.builds), "highlights": {"words": {"pending": 0}}}

        return build


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _cache(src: Source, **kwargs) -> StatisticsCache:
    return StatisticsCache(lambda: src.stamp, background=False, **kwargs)


def test_the_key_ignores_custom_dates_left_over_on_a_relative_period() -> None:
    relative = {
        "period": "7d",
        "kind": "all",
        "media_uuid": "",
        "start_date": "2026-01-01",
        "end_date": "2026-01-02",
    }
    assert query_key(relative, 200, 0) == query_key({"period": "7d"}, 200, 0)
    custom = {"period": "custom", "start_date": "2026-01-01", "end_date": "2026-01-02"}
    assert query_key(custom, 200, 0) != query_key({**custom, "end_date": "2026-01-03"}, 200, 0)
    assert query_key({"period": "7d", "kind": "anime"}, 200, 0) != query_key({"period": "7d"}, 200, 0)
    assert query_key({"period": "7d"}, 200, 0) != query_key({"period": "7d"}, 200, 200)
    assert query_key({"period": "7d"}, 200, 0) != query_key({"period": "7d"}, 1, 0)
    assert query_key({}, 200, 0) == query_key({"period": "30d", "kind": "all"}, 200, 0)


def test_the_same_request_is_built_once_until_its_inputs_change() -> None:
    src = Source()
    cache = _cache(src)
    first = cache.get("k", src.builder("a"))
    first["highlights"]["words"]["job"] = {"running": True}  # the caller adds the job state
    again = cache.get("k", src.builder("b"))
    assert src.builds == ["a"] and again["name"] == "a" and "job" not in again["highlights"]["words"]
    src.stamp = "b"  # an interval, a correction, parsed words, another day ...
    assert cache.get("k", src.builder("c"))["name"] == "c" and src.builds == ["a", "c"]


def test_old_answers_are_built_again_and_released_when_idle() -> None:
    src, clock = Source(), Clock()
    cache = _cache(src, clock=clock, max_age=600.0)
    cache.get("k", src.builder("a"))
    clock.now += 599
    assert cache.get("k", src.builder("b"))["name"] == "a"
    clock.now += 2
    assert cache.get("k", src.builder("c"))["name"] == "c"
    assert cache.release_idle() == 0
    clock.now += 601
    assert cache.release_idle() == 1 and cache.release_idle(force=True) == 0


def test_answers_are_bounded() -> None:
    src = Source()
    cache = _cache(src, max_entries=3)
    for key in "abcd":
        cache.get(key, src.builder(key))
    cache.get("b", src.builder("b2"))  # kept, now the newest
    cache.get("a", src.builder("a2"))  # the oldest one was dropped
    assert src.builds == ["a", "b", "c", "d", "a2"]
    assert len(cache._entries) == 3


def test_a_failed_build_is_not_kept() -> None:
    src = Source()
    cache = _cache(src)

    def broken() -> dict:
        raise ValueError("bad period")

    with pytest.raises(ValueError):
        cache.get("k", broken)
    assert cache.get("k", src.builder("a"))["name"] == "a"


def test_a_request_waits_for_the_same_build_in_progress() -> None:
    src = Source()
    cache = _cache(src)
    started, release = threading.Event(), threading.Event()

    def slow() -> dict:
        started.set()
        release.wait(5)
        src.builds.append("slow")
        return {"name": "slow"}

    answers: list[dict] = []
    first = threading.Thread(target=lambda: answers.append(cache.get("k", slow)))
    first.start()
    assert started.wait(5)
    second = threading.Thread(target=lambda: answers.append(cache.get("k", src.builder("dup"))))
    second.start()
    time.sleep(0.05)
    release.set()
    first.join(5)
    second.join(5)
    assert src.builds == ["slow"] and [row["name"] for row in answers] == ["slow", "slow"]


def test_prefetch_builds_what_is_missing_and_stops_when_the_mac_is_busy() -> None:
    src = Source()
    idle = [True]
    cache = _cache(src, idle_ok=lambda: idle[0])
    cache.get("7d", src.builder("7d"))
    assert cache.prefetch([("7d", src.builder("7d-again")), ("year", src.builder("year"))]) == 2
    assert cache.run_prefetch() == ["year"] and src.builds == ["7d", "year"]
    assert cache.get("year", src.builder("never"))["name"] == "year"
    idle[0] = False
    cache.prefetch([("all", src.builder("all"))])
    assert cache.run_prefetch() == [] and cache._queue == [] and "all" not in src.builds

    def broken() -> dict:
        raise RuntimeError("boom")

    idle[0] = True
    cache.prefetch([("bad", broken), ("all", src.builder("all"))])
    assert cache.run_prefetch() == ["all"]


def test_prefetch_runs_in_the_background() -> None:
    src = Source()
    cache = StatisticsCache(lambda: src.stamp)
    cache.prefetch([("year", src.builder("year")), ("all", src.builder("all"))])
    deadline = time.monotonic() + 5
    while src.builds != ["year", "all"] and time.monotonic() < deadline:
        time.sleep(0.01)
    assert src.builds == ["year", "all"]


# ---------------------------------------------------------------------- the stamp
def test_the_stamp_follows_everything_statistics_reads(tmp_path: Path) -> None:
    db = Database(tmp_path / "db.sqlite")
    statistics = ConsumptionStatistics(db)
    stamps = [statistics_stamp(db)]
    assert statistics_stamp(db) == stamps[0]
    ledger = ConsumptionLedger(db)
    media = ledger.ensure_media(kind="anime_episode", title="Show · 1", aliases=[("video_path", "/x/1.mkv")])
    stamps.append(statistics_stamp(db))
    session = ledger.start_session(kind="anime", media_uuid=media.media_uuid, started_at_utc=time.time() - 60)
    stamps.append(statistics_stamp(db))
    ledger.append_interval(
        session_id=session,
        kind="anime",
        interval_start_utc=time.time() - 60,
        interval_end_utc=time.time() - 40,
        elapsed_monotonic_ms=20000,
        media=[{"media_uuid": media.media_uuid, "source_revision": "r", "role": "primary"}],
        payload={},
    )
    stamps.append(statistics_stamp(db))
    statistics.add_manual(kind="manga", duration_seconds=60, started_at_utc=time.time() - 30)
    stamps.append(statistics_stamp(db))
    with db.connect() as conn:  # the light-novel service's table of chapter parses
        conn.execute(
            "CREATE TABLE IF NOT EXISTS ln_parse_cache(text_hash TEXT PRIMARY KEY, parsed_json TEXT NOT NULL,"
            " parser_schema TEXT NOT NULL DEFAULT 'jiten-v1', created_at REAL NOT NULL, used_at REAL)"
        )
    stamps.append(statistics_stamp(db))
    with db.connect() as conn:  # a chapter parsed since: its words count now
        conn.execute(
            "INSERT INTO ln_parse_cache(text_hash,parsed_json,parser_schema,created_at,used_at) VALUES(?,?,?,?,?)",
            ("hash", "{}", "test", time.time(), time.time()),
        )
    stamps.append(statistics_stamp(db))
    with db.connect() as conn:  # only read again: nothing changed
        conn.execute("UPDATE ln_parse_cache SET used_at=used_at+1")
    assert statistics_stamp(db) == stamps[-1]
    assert len(set(stamps)) == len(stamps)


# ---------------------------------------------------------------------- the window
def _config(tmp_path: Path) -> AppConfig:
    cfg = AppConfig()
    cfg.config_path = tmp_path / "config.toml"
    cfg.library.database_path = tmp_path / "library.sqlite3"
    cfg.library.root_dir = tmp_path / "library"
    cfg.library.cover_cache_dir = tmp_path / "cache" / "covers"
    cfg.paths.cache_dir = tmp_path / "cache"
    cfg.paths.download_dirs = []
    cfg.paths.subtitle_dirs = []
    cfg.anilist.enabled = False
    cfg.nyaa.enabled = False
    cfg.qbittorrent.enabled = False
    cfg.aria2.enabled = False
    return cfg


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(web_app, "request_folder_access", lambda paths: {})
    cfg = _config(tmp_path)
    write_config(cfg, cfg.config_path)
    instance = web_app.WebAppApi(cfg.config_path)
    try:
        yield instance
    finally:
        instance.close()


def test_switching_back_to_a_period_answers_from_the_kept_copy(api, monkeypatch) -> None:
    monkeypatch.delenv(low_ram.WORKERS_DISABLE_ENV, raising=False)
    calls: list[tuple[str, int]] = []

    def fake_worker(task, payload, **_kwargs):
        calls.append((payload["scope"].get("period"), int(payload["offset"])))
        return {"highlights": {"words": {"pending": 0}}, "summary": {"n": len(calls)}, "journal": []}

    monkeypatch.setattr(low_ram, "run_worker", fake_worker)
    scope = {"period": "30d", "kind": "all", "media_uuid": "", "start_date": "", "end_date": ""}
    first = api.consumption_statistics_query(scope, 200, 0)
    assert "job" in first["highlights"]["words"]
    api.consumption_statistics_query({**scope, "period": "7d"}, 200, 0)
    again = api.consumption_statistics_query(scope, 200, 0)
    assert again["summary"] == first["summary"] and calls == [("30d", 0), ("7d", 0)]
    assert "job" in again["highlights"]["words"]
    # A manual entry (or any activity) changes the inputs: built again.
    api.consumption_statistics.add_manual(kind="manga", duration_seconds=60, started_at_utc=time.time() - 30)
    api.consumption_statistics_query(scope, 200, 0)
    assert calls[-1] == ("30d", 0) and len(calls) == 3


def test_the_page_builds_the_other_period_buttons_ahead(api, monkeypatch) -> None:
    monkeypatch.delenv(low_ram.WORKERS_DISABLE_ENV, raising=False)
    calls: list[tuple[str, str]] = []

    def fake_worker(task, payload, **_kwargs):
        calls.append((payload["scope"].get("period"), payload["scope"].get("kind")))
        return {"highlights": {"words": {"pending": 0}}, "summary": {}, "journal": []}

    monkeypatch.setattr(low_ram, "run_worker", fake_worker)
    api._statistics_results().background = False
    scope = {
        "period": "custom",
        "kind": "anime",
        "media_uuid": "",
        "start_date": "2026-01-01",
        "end_date": "2026-01-05",
    }
    api.consumption_statistics_query({**scope, "period": "30d"}, 200, 0)
    assert api.consumption_statistics_prefetch({**scope, "period": "30d"}, 200) == {"ok": True, "queued": 3}
    api._statistics_results().run_prefetch()
    assert calls == [("30d", "anime"), ("7d", "anime"), ("year", "anime"), ("all", "anime")]
    for period in ("7d", "year", "all", "30d"):
        api.consumption_statistics_query({**scope, "period": period}, 200, 0)
    assert len(calls) == 4  # every button answered at once
    # Not while background work has to wait (energy saving, heat, the player in front).
    monkeypatch.setattr(api, "_statistics_prefetch_allowed", lambda: False)
    api._statistics_results().idle_ok = api._statistics_prefetch_allowed
    api.consumption_statistics_prefetch({**scope, "kind": "manga", "period": "7d"}, 200)
    assert api._statistics_results().run_prefetch() == [] and len(calls) == 4


PAYLOAD = {
    "schema": 1,
    "timezone": {"label": "UTC"},
    "summary": {"total_seconds": 60, "active_days": 1, "sessions": 1, "works": 1},
    "breakdown": {"anime": 60.0},
    "volume": {"by_kind": {}, "by_media": {}},
    "days": [{"day": "2026-03-04", "seconds": 60.0, "breakdown": {"anime": 60.0}}],
    "works": [],
    "journal": [],
    "journal_total": 0,
    "media_options": [],
    "highlights": None,
}


def test_the_page_asks_for_the_other_periods_after_showing_one(page) -> None:
    out = page.run(
        r"""
        const asked = [], ahead = [];
        __api.consumption_statistics_query = async (scope, limit) => { asked.push(scope.period); return PAYLOAD; };
        __api.consumption_statistics_prefetch = async (scope, limit) => { ahead.push([scope.period, scope.kind, limit]); return {ok: true}; };
        setPage('statistics', true); for (let i = 0; i < 6; i++) await __tick(50);
        await __click('[data-stats-period="year"]'); for (let i = 0; i < 4; i++) await __tick(30);
        return {asked, ahead};
        """.replace("PAYLOAD", json.dumps(PAYLOAD))
    ).value
    assert out["asked"] == ["30d", "year"]
    assert out["ahead"] == [["30d", "all", 200], ["year", "all", 200]]
    assert set(statistics_cache.STANDARD_PERIODS) == {"7d", "30d", "year", "all"}


def test_a_page_without_the_prefetch_call_still_works(page) -> None:
    out = page.run(
        r"""
        __api.consumption_statistics_query = async () => (PAYLOAD);
        delete __api.consumption_statistics_prefetch;
        setPage('statistics', true); for (let i = 0; i < 6; i++) await __tick(50);
        return !!document.querySelector('#statsBody') && !document.querySelector('#statisticsContent [data-stats-retry]');
        """.replace("PAYLOAD", json.dumps(PAYLOAD))
    ).value
    assert out is True
