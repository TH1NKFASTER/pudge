"""Pudge without a window is not napped while an iPhone or iPad uses it (``pudge/app_nap.py``).

macOS napped the app that serves the phone: ``nettop`` showed its connections as background
traffic (``tc_mgt BG``), and episodes went to the phone at 0.3-1 MB/s. Invented data only.
"""

from __future__ import annotations

import time

import pytest

from pudge.app_nap import PhoneActivity

# The service, a paired device and a real HTTPS server.
from test_fix_iphone_video_stream import (  # noqa: F401
    _connection,
    _get,
    _pair,
    _post,
    _prepared,
    server,
    service,
)

NO_SLEEP = 1 << 20  # NSActivityIdleSystemSleepDisabled


class ProcessInfo:
    """NSProcessInfo as far as it is used: the activities begun and not ended yet."""

    def __init__(self) -> None:
        self.begun: list[int] = []
        self.held: dict[object, int] = {}

    def __call__(self) -> ProcessInfo:
        return self

    def beginActivityWithOptions_reason_(self, options: int, reason: str) -> object:
        assert reason
        token = object()
        self.begun.append(options)
        self.held[token] = options
        return token

    def endActivity_(self, token: object) -> None:
        del self.held[token]


def _until(condition, seconds: float = 5.0) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.01)


def test_an_activity_lasts_as_long_as_the_phone_asks_and_a_little_longer() -> None:
    system = ProcessInfo()
    activity = PhoneActivity(process_info=system)
    activity.TAIL_SECONDS = 0.3
    activity.touch()
    activity.touch()
    assert len(system.begun) == 1 and not system.begun[0] & NO_SLEEP
    # Bytes of a file: the Mac does not go to sleep by itself meanwhile.
    activity.touch(awake=True, seconds=0.1)
    assert len(system.held) == 2 and system.begun[1] & NO_SLEEP
    _until(lambda: len(system.held) == 1)
    assert not next(iter(system.held.values())) & NO_SLEEP
    # Used again before the end: the same activity goes on.
    time.sleep(0.1)
    activity.touch()
    time.sleep(0.2)
    assert len(system.held) == 1 and len(system.begun) == 2
    _until(lambda: not system.held)
    activity.touch()
    assert len(system.begun) == 3
    activity.close()
    assert not system.held
    activity.close()


def test_a_mac_without_the_activities_serves_the_phone_all_the_same() -> None:
    class Broken(ProcessInfo):
        def beginActivityWithOptions_reason_(self, options: int, reason: str) -> object:
            raise RuntimeError("no such selector")

    for info in (Broken(), lambda: None):
        activity = PhoneActivity(process_info=info)
        activity.touch(awake=True)
        activity.close()


class Recorder:
    def __init__(self) -> None:
        self.touched: list[tuple[bool, float | None]] = []

    def touch(self, *, awake: bool = False, seconds: float | None = None) -> None:
        self.touched.append((awake, seconds))

    def take(self) -> list[tuple[bool, float | None]]:
        value, self.touched = self.touched, []
        return value


@pytest.fixture
def activity(service) -> Recorder:  # noqa: F811
    service.activity = Recorder()
    return service.activity


def test_every_request_of_a_paired_phone_counts_and_a_transfer_keeps_the_mac_awake(
    service,  # noqa: F811
    server,  # noqa: F811
    activity,
    tmp_path,
    monkeypatch,
) -> None:
    device, token = _pair(service)
    connection = _connection(service, server)
    assert _get(connection, "/api/v2/capabilities", "")[0] == 200
    assert activity.take() == [(False, None)]
    assert _get(connection, "/api/v2/commands", "wrong")[0] == 401
    assert activity.take() == []
    connection = _connection(service, server)
    assert _get(connection, "/api/v2/commands", token)[0] == 200
    assert activity.take() == [(False, None)]

    episode, state = _prepared(service, tmp_path, monkeypatch, b"m" * 600_000)
    video = state["video"]
    route = f"/api/v2/resources/{video['resourceId']}/content?sha256={video['sha256']}"
    assert len(_get(connection, route, token)[2]) == 600_000
    touched = activity.take()
    assert touched[0] == (False, None) and touched[1:] == [(True, None)] * 3  # one per 256 KB

    # Watched from the Mac: awake as long as the stream lasts, also between its byte ranges.
    _status, answer = _post(connection, f"/api/v2/media/episodes/{episode}/stream", token)
    assert (True, 90.0) in activity.take()
    assert _post(connection, f"/api/v2/media/streams/{answer['stream']['id']}/keepalive", token)[0] == 200
    assert (True, 90.0) in activity.take()
    assert device
