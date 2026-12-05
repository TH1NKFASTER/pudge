"""The trace written after a video closes (Pudge's window showed up over a full-screen app).

macOS's "app terminated" notification did not come for the command-line mpv, so no trace
was written. Each new player is now watched for its exit (kqueue), and the trace notes the
active Space and the Space(s) of Pudge's window (private CGS calls; an error text without
them).
"""

from __future__ import annotations

import time

from pudge import player_focus
from test_fix_cmd_tab_brings_the_video_back import MPV, SAFARI, _focus


def test_a_new_player_is_watched_for_its_exit_and_the_trace_never_breaks() -> None:
    focus, *_ = _focus()
    seen: list[int] = []
    focus.on_new_player = seen.append
    focus.activated(MPV, "mpv")
    focus.activated(SAFARI)
    focus.activated(MPV, "mpv")
    assert seen == [MPV]  # once per player
    exited: list[int] = []
    player_focus._watch_exit(2**22 + 12345, exited.append)  # no such process: reported at once
    for _ in range(50):
        if exited:
            break
        time.sleep(0.02)
    assert exited == [2**22 + 12345]
    assert player_focus.describe_spaces(1).startswith(("spaces=error:", "active_space="))


def test_its_pyobjc_state_stays_out_of_the_memory_report() -> None:
    """The CGS functions sat in a module-level dict, and the hourly memory report (which
    sizes every module-level container) broke on them on the Mac."""
    from pudge import memory_diagnostics

    class Native:  # a PyObjC-like object the deep size walk cannot read
        __slots__ = ("pointer",)

    player_focus._STATE.functions = {"CGSMainConnectionID": Native()}
    try:
        names = [name for name, _value in memory_diagnostics.iter_caches()]
        assert not [name for name in names if name.startswith("pudge.player_focus")]
        memory_diagnostics.cache_sizes(deep=True)
    finally:
        player_focus._STATE.functions = None
