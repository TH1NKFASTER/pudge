"""Right after a video closed in mpv, an app nobody switched to does not cover Pudge.

The video closed in mpv: Pudge came forward, then Steam (and its helper, three times in
0.6 s) came over it with no key or click (2026-11-28 trace). Pudge comes back, a few times
at most. A key or a click after the close (Cmd+Tab, a click on another app), a switch later
than right after the close, the next episode, and the main process (not the Pudge in the
Dock while the window process runs) are left alone; the key let go after q or Cmd+Q is part
of the close, not a switch. Invented processes only.
"""

from __future__ import annotations

from test_fix_cmd_tab_brings_the_video_back import MPV, PUDGE, SAFARI, Clock, _focus

from pudge.player_focus import CLICK_SECONDS, CLOSE_GESTURE_SECONDS, RETURN_SECONDS, RETURN_TIMES, PlayerFocus

STEAM, STEAM_HELPER = 900, 901


def _closed_in_mpv(**kwargs):
    focus, brought, lines, ages, clock = _focus(**kwargs)
    ages["keyboard"], ages["click"] = 30.0, 30.0
    focus.activated(PUDGE, "pudge")
    focus.activated(MPV, "mpv")
    assert focus.terminated(MPV) is True
    clock.now += 0.3
    assert focus.activated(PUDGE, "pudge") is False  # macOS shows Pudge: meant
    return focus, brought, lines, ages, clock


def test_an_app_nobody_switched_to_does_not_cover_pudge_after_the_video() -> None:
    focus, brought, lines, _ages, clock = _closed_in_mpv()
    clock.now += 0.1
    assert focus.activated(STEAM_HELPER, "steamwebhelper") is True
    assert brought == [PUDGE]
    assert any(f"player_focus.focus_back app_pid={PUDGE} from_pid={STEAM_HELPER}" in line for line in lines)
    focus.activated(PUDGE, "pudge")
    # The same burst goes on: Pudge comes back a few times at most, never a tug of war.
    for _ in range(RETURN_TIMES + 2):
        clock.now += 0.05
        focus.activated(STEAM, "steam_osx")
    assert brought == [PUDGE] * RETURN_TIMES


def test_the_key_let_go_after_closing_the_video_is_not_a_switch() -> None:
    # Cmd+Q in mpv: Cmd goes up 0.5 s after the close; only presses count as a switch.
    clock, brought, lines = Clock(), [], []
    pressed = {"age": 30.0}
    focus = PlayerFocus(
        own_pid=PUDGE,
        root_pid=10,
        bring=lambda pid: brought.append(pid) or True,
        input_ages=lambda: (0.05, 30.0),  # the Command key let go just now
        press_age=lambda: pressed["age"],
        is_descendant=lambda pid, root: pid == MPV and root == 10,
        log=lines.append,
        clock=clock,
    )
    focus.activated(PUDGE, "pudge")
    focus.activated(MPV, "mpv")
    focus.terminated(MPV)
    clock.now += 0.6
    pressed["age"] = 0.6 + CLOSE_GESTURE_SECONDS / 2  # Q pressed just before the close
    assert focus.activated(STEAM, "steam_osx") is True and brought == [PUDGE]


def test_a_switch_the_person_made_is_left_alone() -> None:
    # Cmd+Tab or a click on another app after the close.
    for keyboard, click in ((0.1, 30.0), (30.0, CLICK_SECONDS / 2)):
        focus, brought, _lines, ages, clock = _closed_in_mpv()
        clock.now += 1.0
        ages["keyboard"], ages["click"] = keyboard, click
        assert focus.activated(STEAM, "steam_osx") is False and brought == []
        ages["keyboard"], ages["click"] = 30.0, 30.0
        assert focus.activated(SAFARI, "Safari") is False and brought == []  # nothing pending

    # Later than right after the close.
    focus, brought, _lines, _ages, clock = _closed_in_mpv()
    clock.now += RETURN_SECONDS
    assert focus.activated(STEAM, "steam_osx") is False and brought == []


def test_the_next_episode_and_a_process_that_is_not_the_dock_app_are_left_alone() -> None:
    focus, brought, _lines, _ages, clock = _closed_in_mpv()
    clock.now += 0.2
    assert focus.activated(MPV, "mpv") is False and brought == []  # Pudge plays the next episode
    # The main process while the window process is the Pudge in the Dock: never brings.
    clock2, brought2 = Clock(), []
    focus2 = PlayerFocus(
        own_pid=PUDGE,
        root_pid=10,
        bring=lambda pid: brought2.append(pid) or True,
        input_ages=lambda: (30.0, 30.0),
        is_descendant=lambda pid, root: pid == MPV and root == 10,
        log=lambda line: None,
        clock=clock2,
        dock_app=lambda: False,
    )
    focus2.activated(MPV, "mpv")
    focus2.terminated(MPV)
    clock2.now += 0.4
    assert focus2.activated(STEAM, "steam_osx") is False and brought2 == []
