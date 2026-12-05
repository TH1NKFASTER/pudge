"""Cmd+Tab to Pudge brings the video back when it was the last of Pudge's windows in front.

mpv runs as an accessory of Pudge (one Pudge in the Dock, none for mpv), so Cmd+Tab could
not reach the video. Now switching to Pudge with the keyboard from another app hands the
activation to the video when it was in front last; a click, a Dock click, a swipe, switching
straight from the video, or Pudge bringing its own window forward still shows the window.
The seconds after the video closes are traced (where Pudge's window is).
"""

from __future__ import annotations

import pytest

from pudge import player_focus
from pudge.player_focus import CLICK_SECONDS, DELIBERATE_SECONDS, KEYBOARD_SECONDS, PlayerFocus, is_descendant

PUDGE, MPV, SAFARI, OTHER_MPV = 100, 300, 500, 700


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _focus(*, keyboard=0.1, click=30.0, alive=True):
    clock, brought, lines = Clock(), [], []
    ages = {"keyboard": keyboard, "click": click}
    focus = PlayerFocus(
        own_pid=PUDGE,
        root_pid=10,
        bring=lambda pid: brought.append(pid) or alive,
        input_ages=lambda: (ages["keyboard"], ages["click"]),
        is_descendant=lambda pid, root: pid == MPV and root == 10,
        log=lines.append,
        clock=clock,
    )
    return focus, brought, lines, ages, clock


def test_cmd_tab_from_another_app_brings_the_video_back() -> None:
    focus, brought, lines, _ages, _clock = _focus()
    focus.activated(PUDGE, "pudge")
    focus.activated(MPV, "mpv")  # watching
    focus.activated(SAFARI, "Safari")  # Cmd+Tab away
    assert focus.activated(PUDGE, "pudge") is True  # Cmd+Tab back to Pudge
    assert brought == [MPV]
    assert any("player_focus.video_back" in line for line in lines)


def test_pudges_window_stays_when_it_was_meant() -> None:
    # Switching straight from the video to Pudge: the window was wanted.
    focus, brought, *_ = _focus()
    focus.activated(MPV, "mpv")
    assert focus.activated(PUDGE) is False and brought == []
    # The window was in front last (after the video): Cmd+Tab back shows the window.
    focus.activated(SAFARI)
    assert focus.activated(PUDGE) is False and brought == []

    # A click on the window or the Dock icon, or a swipe (no keyboard) keeps the window.
    for keyboard, click in ((0.1, CLICK_SECONDS / 2), (KEYBOARD_SECONDS + 1, 30.0)):
        focus, brought, _lines, ages, _clock = _focus(keyboard=keyboard, click=click)
        focus.activated(MPV, "mpv")
        focus.activated(SAFARI)
        assert focus.activated(PUDGE) is False and brought == []


def test_a_reopen_or_second_launch_keeps_the_window() -> None:
    focus, brought, _lines, _ages, clock = _focus()
    focus.activated(MPV, "mpv")
    focus.activated(SAFARI)
    focus.deliberate()  # Dock click (reopen) / second launch / show
    assert focus.activated(PUDGE) is False and brought == []
    focus.activated(MPV, "mpv")
    focus.activated(SAFARI)
    clock.now += DELIBERATE_SECONDS + 0.1
    assert focus.activated(PUDGE) is True and brought == [MPV]


def test_only_pudges_own_mpv_counts_and_a_closed_video_is_left_alone() -> None:
    focus, brought, *_ = _focus()
    focus.activated(OTHER_MPV, "mpv")  # an mpv the person opened
    focus.activated(SAFARI)
    assert focus.activated(PUDGE) is False and brought == []

    focus, brought, *_ = _focus(alive=False)
    focus.activated(MPV, "mpv")
    focus.activated(SAFARI)
    assert focus.terminated(MPV) is True and focus.tracing()
    # Cmd+Tab to Pudge just as the episode ended behind Safari: the person switched.
    assert focus.activated(PUDGE) is False and brought == []
    assert focus.terminated(SAFARI) is False


def test_a_player_is_found_through_its_launcher() -> None:
    parents = {300: 250, 250: 10, 10: 1, 700: 600, 600: 1}
    assert is_descendant(300, 10, ppid=parents.get) is True
    assert is_descendant(700, 10, ppid=parents.get) is False
    assert is_descendant(5, 10, ppid=lambda _pid: 0) is False


def test_the_watcher_stays_out_of_tests_and_other_systems(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PUDGE_NO_DOCK_CHANGES", "1")
    assert player_focus.install(root_pid=1, log=lambda _line: None) is None
    player_focus.note_deliberate_activation()  # a no-op before (or without) install
