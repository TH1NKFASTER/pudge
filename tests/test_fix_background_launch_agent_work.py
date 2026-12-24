"""After an installer relaunch the scheduled agent did no background work until the window opened.

The session marker starts as "window in use" (the agent does not compete with the first page
load) and only the page said otherwise. A background launch (``--pudge-background``) starts no
window, so no page: every download check, subtitle and maintenance step waited (after the
round-12 install from 17:32 for over an hour, "no work due" every 5 minutes; after an earlier
install from 21:47 to 02:05). The background launch now says that no window is in use.
Invented data only.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from pudge import agent, app_session, safe_mode, web_app
from pudge.config import AppConfig
from pudge.database import Database
from test_fix_background_launch_no_window import FakeHost, make

BACKGROUND = {"PUDGE_LAUNCH_BACKGROUND": "1"}


@pytest.fixture
def session_marker(tmp_path: Path, monkeypatch) -> Path:
    path = tmp_path / "app-session.json"
    monkeypatch.setattr(app_session, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_session, "SESSION_PATH", path)
    monkeypatch.setattr(safe_mode, "SESSION_PATH", path)
    return path


def _config(tmp_path: Path) -> AppConfig:
    config = AppConfig()
    config.config_path = tmp_path / "config.toml"
    config.library.database_path = tmp_path / "library.sqlite3"
    config.paths.cache_dir = tmp_path / "cache"
    config.anilist.enabled = False
    Database(config.library.database_path).set_state("agent_last_run", "0")
    return config


def test_the_agent_works_after_a_background_launch(tmp_path: Path, session_marker: Path) -> None:
    config = _config(tmp_path)
    app_session.mark_app_running()  # this process is the app
    # Before the launch decides about the window, the window counts as in use.
    assert app_session.app_session_window_active() is True
    assert agent.scheduled_work_due(config, now=10_000_000) is False
    api = object.__new__(web_app.WebAppApi)
    host = FakeHost()
    started = web_app._start_window_at_launch(
        host,
        make(host),
        logging.getLogger("t"),
        dict(BACKGROUND),
        window_inactive=lambda: api.set_window_activity(False),
    )
    assert started is False and host.starts == 0
    assert app_session.app_session_active() is True
    assert app_session.app_session_window_active() is False
    assert api._window_active is False  # the app's own loops and energy samples too
    assert agent.scheduled_work_due(config, now=10_000_000) is True  # the download check is due


def test_an_ordinary_launch_leaves_it_to_the_page() -> None:
    calls: list[bool] = []
    host = FakeHost()
    assert web_app._start_window_at_launch(
        host, make(host), logging.getLogger("t"), {}, window_inactive=lambda: calls.append(False)
    )
    assert host.starts == 1 and calls == []


def test_a_failed_report_does_not_stop_the_launch(caplog) -> None:
    def fail() -> None:
        raise OSError("no space left on device")

    host = FakeHost()
    lifecycle = make(host)
    with caplog.at_level(logging.INFO, logger="t"):
        started = web_app._start_window_at_launch(
            host, lifecycle, logging.getLogger("t"), dict(BACKGROUND), window_inactive=fail
        )
    assert started is False
    assert "FALLBACK step=window_process.activity" in caplog.text
    assert "EVENT app.background_launch window=deferred" in caplog.text
    assert lifecycle.reopen() is True and host.starts == 1  # the first reopen still starts it
