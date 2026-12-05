"""A full-screen video leaves full screen before mpv closes it (macOS).

A full-screen mpv window has its own Space. When the episode ended, macOS closed that Space and
went to the Space used before it (Discord), and only then brought Pudge forward on its own
desktop: Discord flashed with Pudge over it. Now the window leaves full screen first (back to the
desktop it came from, Pudge's) and the file closes when the animation is over.
"""

from __future__ import annotations

from lua_harness import ANILIST, needs_lua, run_mpv_scenario

COUNT = """
local function count(kind)
    local n = 0
    for _, row in ipairs(sim.log) do if row.kind == kind then n = n + 1 end end
    return n
end
"""


@needs_lua
def test_a_full_screen_video_leaves_full_screen_before_it_closes(tmp_path) -> None:
    run_mpv_scenario(
        tmp_path,
        COUNT
        + """
        sim.set('platform', 'darwin')
        sim.set('fullscreen', true)
        sim.fire('file-loaded')
        sim.hook('on_unload')
        assert(sim.props['fullscreen'] == false, 'full screen left first')
        assert(count('hook.defer') == 1 and count('hook.cont') == 0, 'closing waits for the animation')
        sim.play(1.0)
        assert(count('hook.cont') == 1, 'then the file closes')
        """,
        scripts=[ANILIST],
    )


@needs_lua
def test_a_window_being_closed_or_a_windowed_video_closes_at_once(tmp_path) -> None:
    run_mpv_scenario(
        tmp_path,
        COUNT
        + """
        sim.set('platform', 'darwin')
        sim.set('fullscreen', false)
        sim.fire('file-loaded')
        sim.hook('on_unload')
        assert(count('hook.defer') == 0, 'a window closes at once')
        sim.set('fullscreen', true)
        sim.set('user-data/pudge/closing', true)
        sim.hook('on_unload')
        assert(count('hook.defer') == 0 and sim.props['fullscreen'] == true, 'the red button closes at once')
        sim.set('user-data/pudge/closing', nil)
        sim.set('native-fs', false)
        sim.hook('on_unload')
        assert(count('hook.defer') == 0, "mpv's own full screen has no Space to leave")
        """,
        scripts=[ANILIST],
    )
