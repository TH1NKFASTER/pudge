"""Review round 8 (window): live updates and dialogs that stopped on one failure.

* The Audiobooks page and the light-novel state poll stopped polling for good after one
  failed request (a busy database): positions and progress bars froze.
* Repair library and the upgrade checks reported "Ready" / "scheduled: 0" when maintenance
  was busy and nothing ran.
* Escape never closed the sidebar player's speed menu in the main window (the window's own
  dispatcher stops every Escape first): it went on to leave full screen instead.
* "Choose separate episodes", the anime-audiobook dialog and the character names editor
  stayed on their spinner when their first request failed.
* The debug overlay closed during a Fresh subtitles run kept reading logs every 800 ms.
Invented data only.
"""

from __future__ import annotations

PLAYING_BOOK = {
    "id": 7,
    "title": "Sample Audiobook",
    "path": "/tmp/sample.m4b",
    "duration": 3600,
    "position": 30,
    "playing": True,
    "player_running": True,
    "paused": False,
}


def test_the_audiobooks_page_polls_again_after_a_failed_request(page) -> None:
    result = page.run(
        r"""
        const started = Date.now();
        window.__fullLoads = 0;
        __api.audiobook_state = async () => {
          window.__fullLoads += 1;
          // The page's full refresh (every 15 s) meets a busy database once.
          if (Date.now() - started > 10000 && !window.__failed) { window.__failed = true; throw new Error('database is locked'); }
          return {books: [{...window.__book, position: 30 + (Date.now() - started) / 1000}]};
        };
        __api.sidebar_audio_state = async () =>
          ({books: [{id: 7, playing: true, player_running: true, paused: false, position: 30 + (Date.now() - started) / 1000}]});
        setPage('audiobooks', true); await __tick(50);
        await window.PudgeMedia.loadAudio(); await __tick(50);
        for (let i = 0; i < 40; i++) await __tick(1000);
        return {failed: !!window.__failed, position: window.PudgeMedia.audioSnapshot().books[0].position};
        """,
        before=f"window.__book = {PLAYING_BOOK!r};".replace("True", "true").replace("False", "false"),
        allow_errors=True,
    )
    out = result.value
    assert out["failed"] is True
    assert out["position"] > 60, out  # it went on after the failure (it stayed near 45 s)


def test_the_light_novel_poll_goes_on_after_a_failed_request(page) -> None:
    result = page.run(
        r"""
        ui.lnState = {books: [], refreshing: true};
        window.__failures = 1;
        __api.light_novel_state = async () => {
          if (window.__failures-- > 0) throw new Error('database is locked');
          return {books: [], refreshing: true};
        };
        scheduleLnStatePoll();
        for (let i = 0; i < 10; i++) await __tick(1000);
        return __apiCalls.filter(call => call.name === 'light_novel_state').length;
        """,
        allow_errors=True,
    )
    assert result.value >= 3, result.value


def test_busy_maintenance_is_not_reported_as_done(page) -> None:
    for button, api in (
        ("repairLibrary", "repair_library"),
        ("checkReleaseUpgrades", "check_release_upgrades"),
        ("checkSubtitleUpgrades", "check_subtitle_upgrades"),
    ):
        result = page.run(
            rf"""
            setPage('settings', true); await __tick(20);
            await __click('#{button}'); await __tick(20);
            return {{summary: __text('#repairSummary'), toasts: __toasts(), busy: t('toast.maintenanceBusy'),
                     enabled: !$('{button}').disabled}};
            """,
            before=f"__api.{api} = async () => ({{ok: false, busy: true, result: {{}}}});",
        )
        out = result.value
        assert out["toasts"] == [out["busy"]], (button, out)
        assert out["summary"] == "" and out["enabled"] is True, (button, out)


def test_escape_closes_the_sidebar_speed_menu_first(page) -> None:
    result = page.run(
        r"""
        let menu = document.getElementById('sidebarSpeedMenu');
        if (!menu) { menu = document.createElement('div'); menu.id = 'sidebarSpeedMenu'; document.body.appendChild(menu); }
        menu.hidden = false;
        await __key('Escape'); await __tick(20);
        const first = {hidden: menu.hidden, fullscreen: __apiCalls.filter(c => c.name === 'exit_fullscreen').length};
        await __key('Escape'); await __tick(20);
        return {first, fullscreenAfter: __apiCalls.filter(c => c.name === 'exit_fullscreen').length};
        """,
    )
    out = result.value
    assert out["first"] == {"hidden": True, "fullscreen": 0}, out  # it used to leave full screen
    assert out["fullscreenAfter"] == 1  # the next Escape goes on as before


def test_dialogs_show_the_error_instead_of_a_spinner(page) -> None:
    result = page.run(
        r"""
        __api.planning_episode_download_preview = async () => { throw new Error('Unknown anime 4242'); };
        $('modalBackdrop').classList.add('open');
        await preparePlanningEpisodeChooser({mediaId: 4242, total: 3, title: 'Sample', states: new Map()});
        const chooser = {spinner: !!document.querySelector('#modalBody .spinner'), text: __text('#modalBody')};
        __api.character_glossary = async () => { throw new Error('Glossary unavailable'); };
        await showCharacterGlossaryEditor(4242, 'Sample');
        const glossary = {spinner: !!document.querySelector('#modalBody .spinner'), text: __text('#modalBody')};
        __api.anime_audiobook_status = async () => { throw new Error('Status unavailable'); };
        __api.anime_audiobook_start = async () => ({});
        await window.PudgeAnimeAudiobooks.handle('anime-audiobook-all', {media_id: 4242, title: 'Sample'});
        const audiobook = {spinner: !!document.querySelector('#modalBody .spinner'), text: __text('#modalBody'),
                           started: __apiCalls.filter(c => c.name === 'anime_audiobook_start').length};
        return {chooser, glossary, audiobook};
        """,
        allow_errors=True,
    )
    out = result.value
    assert out["chooser"]["spinner"] is False and "Unknown anime 4242" in out["chooser"]["text"], out
    assert out["glossary"]["spinner"] is False and "Glossary unavailable" in out["glossary"]["text"], out
    assert out["audiobook"]["spinner"] is False and "Status unavailable" in out["audiobook"]["text"], out
    assert out["audiobook"]["started"] == 0


def test_the_closed_debug_overlay_stops_polling(page) -> None:
    result = page.run(
        r"""
        __api.anime_debug_snapshot = async () => {
          await new Promise(resolve => setTimeout(resolve, 500));  // reading the logs takes a while
          return {selected_local_episode: {video_path: '/tmp/ep.mkv'},
                  subtitle_selection: {jobs: [{video_path: '/tmp/ep.mkv'}]}};  // the job runs for minutes
        };
        __api.debug_reselect_subtitles = async () => ({ok: true});
        window.pudgeConfirm = async () => true;
        await __settle(window.PudgeDebug.open({media_id: 5, title: 'Sample'}));
        await __click('[data-debug-tab="subtitles"]'); await __tick(20);
        await __click('[data-debug-action="fresh-subtitles"]'); await __tick(300);  // its first poll is reading
        const snapshots = () => __apiCalls.filter(c => c.name === 'anime_debug_snapshot').length;
        const before = snapshots();
        window.PudgeDebug.close();
        for (let i = 0; i < 10; i++) await __tick(1000);
        const closed = snapshots() - before;
        await __settle(window.PudgeDebug.open({media_id: 5, title: 'Sample'}));
        await __click('[data-debug-tab="subtitles"]'); await __tick(20);
        await __click('[data-debug-action="fresh-subtitles"]');
        const reopened = snapshots();
        for (let i = 0; i < 5; i++) await __tick(1000);
        return {before, closed, polling: snapshots() - reopened};
        """,
        allow_errors=True,
    )
    out = result.value
    assert out["before"] >= 2 and out["closed"] == 0, out  # 9 snapshot reads in 10 s used to follow
    assert out["polling"] >= 2, out  # an open overlay still follows the run
