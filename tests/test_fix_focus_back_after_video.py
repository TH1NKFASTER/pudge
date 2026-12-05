"""The video closed while another app was in front: that app keeps the focus.

The person went on in a browser while the episode played on in mpv's full-screen Space;
when the episode ended, macOS made Pudge the active app (unasked) and showed its window
over the browser (2026-11-27 trace: video_closed front=Firefox, then activated app=pudge
0.45 s later with no input). Pudge hands the focus back to that app. A click or Cmd+Tab to
Pudge after the close, a switch later than right after the close, or Pudge's own reopen
still show the window. Invented processes only.
"""

from __future__ import annotations

from test_fix_cmd_tab_brings_the_video_back import MPV, PUDGE, SAFARI, _focus

from pudge.player_focus import RETURN_SECONDS


def _watched_then_went_to_safari(**kwargs):
    focus, brought, lines, ages, clock = _focus(**kwargs)
    focus.activated(PUDGE, "pudge")
    focus.activated(MPV, "mpv")  # the episode plays
    focus.activated(SAFARI, "Safari")  # the person goes on in a browser
    clock.now += 60.0  # ... while the episode plays on
    return focus, brought, lines, ages, clock


def test_the_app_in_front_when_the_video_closed_gets_the_focus_back() -> None:
    focus, brought, lines, ages, clock = _watched_then_went_to_safari()
    ages["keyboard"], ages["click"] = 30.0, 30.0  # no key, no click: macOS's own doing
    assert focus.terminated(MPV) is True  # the episode ran to its end
    clock.now += 0.45
    assert focus.activated(PUDGE, "pudge") is True
    assert brought == [SAFARI]
    assert any("player_focus.focus_back app_pid=500" in line for line in lines)
    assert focus.activated(SAFARI, "Safari") is False
    # Later than right after the close, a switch to Pudge shows Pudge.
    clock.now += RETURN_SECONDS
    assert focus.activated(PUDGE, "pudge") is False and brought == [SAFARI]


def test_pudge_stays_when_it_was_meant() -> None:
    # A click on Pudge (or Cmd+Tab to it) after the video closed behind a browser.
    for keyboard, click in ((30.0, 0.1), (0.1, 30.0)):
        focus, brought, _lines, ages, clock = _watched_then_went_to_safari(keyboard=30.0, click=30.0)
        focus.terminated(MPV)
        clock.now += 1.0
        ages["keyboard"], ages["click"] = keyboard, click
        assert focus.activated(PUDGE, "pudge") is False and brought == []

    # Brought forward by Pudge itself.
    focus, brought, _lines, ages, _clock = _watched_then_went_to_safari()
    ages["keyboard"], ages["click"] = 30.0, 30.0
    focus.terminated(MPV)
    focus.deliberate()
    assert focus.activated(PUDGE, "pudge") is False and brought == []
