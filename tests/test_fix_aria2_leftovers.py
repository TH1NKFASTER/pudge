"""aria2: a release added in the moment the idle sidecar was stopped waited for the next add; after a
change of the VPN interface the next sidecar was started 0.2 s after the old one was told to end; and
the one video left in a folder was taken for a download whose saved .torrent names another file."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from pudge.providers import aria2
from pudge.providers.aria2 import Aria2Client


@pytest.fixture
def clients(tmp_path: Path):
    """Two clients of one sidecar, as the window and the background agent have them."""
    made = [Aria2Client(state_dir=tmp_path / "aria2", auto_start=False) for _ in range(2)]
    yield made
    for client in made:
        try:
            client.close()
        except Exception:  # noqa: BLE001 - the stub HTTP client of the offline tests
            pass


def test_the_idle_stop_keeps_away_while_something_is_started(clients, monkeypatch) -> None:
    agent, window = clients
    adding, go_on, stopped = threading.Event(), threading.Event(), []

    def slow_start(self) -> None:
        adding.set()
        go_on.wait(10)

    monkeypatch.setattr(Aria2Client, "ensure_running", slow_start)
    monkeypatch.setattr(agent, "is_idle", lambda: True)
    monkeypatch.setattr(agent, "shutdown", lambda **_kwargs: stopped.append(1) or True)

    def start() -> None:
        try:
            window.start("a" * 40)
        except Exception:  # noqa: BLE001 - only the start's beginning matters here
            pass

    worker = threading.Thread(target=start)
    worker.start()
    assert adding.wait(10)
    assert agent.stop_when_idle() is False and stopped == []
    go_on.set()
    worker.join(10)
    assert agent.stop_when_idle() is True and stopped == [1]


def test_a_start_waits_for_a_stop_to_end(clients, monkeypatch) -> None:
    agent, window = clients
    order: list[str] = []
    stopping = threading.Event()

    def shutdown(**_kwargs) -> bool:
        stopping.set()
        time.sleep(0.4)
        order.append("stopped")
        return True

    monkeypatch.setattr(agent, "is_idle", lambda: True)
    monkeypatch.setattr(agent, "shutdown", shutdown)
    monkeypatch.setattr(window, "ensure_running", lambda: order.append("started"))
    worker = threading.Thread(target=agent.stop_when_idle)
    worker.start()
    assert stopping.wait(10)
    try:
        window.start("a" * 40)
    except Exception:  # noqa: BLE001 - no sidecar here: only when it began matters
        pass
    worker.join(10)
    assert order == ["stopped", "started"]


def test_a_new_vpn_interface_waits_for_the_old_sidecar_to_be_gone(clients, monkeypatch) -> None:
    client = clients[0]
    client.vpn_interface = "utun7"
    alive = [True] * 4  # still saving its session
    slept: list[float] = []
    events: list[str] = []
    monkeypatch.setattr(aria2.time, "sleep", slept.append)
    monkeypatch.setattr(client, "_validate_network_guard", lambda: None)
    monkeypatch.setattr(client, "_rpc_is_own_sidecar", lambda: True)
    monkeypatch.setattr(client, "_probe", lambda: alive.pop() if alive else False)
    monkeypatch.setattr(client, "_start", lambda: events.append(f"start after {len(alive)}"))

    def rpc(method: str, *_args):
        events.append(method)
        return {"interface": "utun4"}

    monkeypatch.setattr(client, "_rpc_raw", rpc)
    profile = client._runtime_profile_path()
    profile.parent.mkdir(parents=True, exist_ok=True)
    profile.write_text(client._RUNTIME_PROFILE, encoding="utf-8")
    client.ensure_running()
    assert events == ["aria2.getGlobalOption", "aria2.saveSession", "aria2.forceShutdown", "start after 0"]
    assert sum(slept) > 1


def test_the_saved_torrent_says_which_file_was_its_own(clients, tmp_path: Path, monkeypatch) -> None:
    folder = tmp_path / "Show"
    folder.mkdir()
    (folder / "Show 05v2 [1080p].mkv").write_bytes(b"x" * 4096)
    meta = {
        "title": "[Group] Show - 05 [1080p]",
        "save_path": str(folder),
        "media_id": 990001,
        "episode": 5,
        "release_episode": 5,
        "info_hash": "5d" * 20,
    }
    layouts: dict[str, object] = {}
    monkeypatch.setattr(aria2, "_saved_torrent_layout", lambda path: layouts.get(path.name))
    client = clients[0]
    assert client._orphaned_completed_item("gid", dict(meta)) is not None  # nothing says otherwise
    layouts["5d" * 20 + ".torrent"] = ("[Group] Show - 05 [1080p].mkv", [("", 4096)], False)
    assert client._orphaned_completed_item("gid", dict(meta)) is None


def test_a_file_without_a_number_needs_a_size_to_be_an_episode(clients, tmp_path: Path) -> None:
    folder = tmp_path / "Show"
    folder.mkdir()
    (folder / "Making of.mkv").write_bytes(b"x" * 4096)
    meta = {
        "title": "[Group] Show - 05 [1080p]",
        "save_path": str(folder),
        "media_id": 990001,
        "episode": 5,
        "release_episode": 5,
        "info_hash": "6e" * 20,
    }
    client = clients[0]
    assert client._orphaned_completed_item("gid", dict(meta)) is None
    assert client._orphaned_completed_item("gid", {**meta, "expected_size_bytes": 4096}) is not None
