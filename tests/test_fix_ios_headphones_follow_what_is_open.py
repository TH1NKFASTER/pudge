"""iPhone/iPad: the headphones and the lock screen follow what is open; an episode plays on
behind Control Center (Swift; runs only in Xcode / `swift test` on the Mac).

A paused audiobook stayed loaded for good: its Now Playing and remote commands kept answering,
so a press on the AirPods while an episode (or another app's video) played started the book.
Now the player sheet's Done or swipe down forgets a paused book (a playing one goes on), an
episode that opens forgets the book too and takes Now Playing and the headphones itself, and
with nothing loaded the remote commands are off.

iOS 27 pauses a video when Control Center or the Notification Center opens over it (YouTube's
and Apple TV's too, FB23893965): the episode's player continues in the background now.
"""

from __future__ import annotations

from source_policy import source

CORE = "ios/PudgeCore/Sources/PudgeCore/RemoteControls.swift"
TESTS = "ios/PudgeCore/Tests/PudgeCoreTests/RemoteControlsTests.swift"
AUDIO = "ios/Pudge/Features/Audio/AudioPlayerService.swift"
WATCH = "ios/Pudge/UI/WatchScreen.swift"
APP = "ios/Pudge/App/PudgeApp.swift"
LIBRARY = "ios/Pudge/UI/LibraryScreen.swift"


def _between(text: str, start: str, end: str) -> str:
    text = text[text.index(start) :]
    return text[: text.index(end)]


def test_the_core_decisions_have_xctests() -> None:
    core = source(CORE)
    assert "public static func forgets(loaded: Bool, playing: Bool) -> Bool { loaded && !playing }" in core
    assert "public static let skipSeconds: Int64 = VideoTaps.stepMs / 1000" in core
    tests = source(TESTS)
    assert "func testAPausedBookIsForgottenWhenItsPlayerClosesAndAPlayingOneGoesOn()" in tests
    assert "func testTheEpisodesNowPlayingSkipsAsTheDoubleTapAndScrubsWithinTheEpisode()" in tests


def test_a_paused_book_is_forgotten_when_its_player_sheet_goes() -> None:
    audio = source(AUDIO)
    dismissed = _between(audio, "    func playerDismissed() {", "    private func removeObservers()")
    assert (
        "guard AudiobookDismissal.forgets(loaded: book != nil, playing: playing) else { return }" in dismissed
    )
    assert "stop()" in dismissed
    stop = _between(audio, "    func stop(releaseSession: Bool = true) {", "    func playerDismissed() {")
    assert stop.index("MPNowPlayingInfoCenter.default().nowPlayingInfo = nil") < stop.index(
        "NowPlayingCommands.setEnabled(false)"
    )
    for screen, flag in ((APP, "$showPlayer"), (LIBRARY, "$playerVisible")):
        assert (
            f".sheet(isPresented: {flag}, onDismiss: {{ model.player.playerDismissed() }}) {{ PlayerScreen("
            in source(screen)
        )


def test_remote_commands_are_on_only_while_something_is_loaded() -> None:
    audio = source(AUDIO)
    switch = _between(audio, "enum NowPlayingCommands {", "\n}\n")
    for command in (
        "playCommand",
        "pauseCommand",
        "togglePlayPauseCommand",
        "skipForwardCommand",
        "skipBackwardCommand",
        "changePlaybackPositionCommand",
        "nextTrackCommand",
        "previousTrackCommand",
    ):
        assert f"commands.{command}" in switch, command
    system = _between(audio, "    private func configureSystem() {", "systemObservers.append(")
    assert "NowPlayingCommands.setEnabled(false)" in system
    now = _between(audio, "    private func nowPlaying() {", "    /// Lock screen / Dynamic Island artwork")
    assert now.index("NowPlayingCommands.setEnabled(true)") < now.index(
        "commands.nextTrackCommand.isEnabled ="
    )
    assert "preferredIntervals = [skip]" in now


def test_an_open_episode_forgets_the_book_and_takes_the_headphones() -> None:
    watch = source(WATCH)
    appear = _between(
        watch, "            media.playerOpened(episode.id)", "        // A word graded in the word card"
    )
    assert "media.app.player.stop(releaseSession: false)" in appear
    assert "media.app.player.pause()" not in appear
    assert (
        appear.index("video.begin(episodeId: episode.id")
        < appear.index("video.takeRemoteCommands(title: episode.title, episode: episode.label)")
        < appear.index("video.player.play()")
    )
    take = _between(
        watch,
        "    func takeRemoteCommands(title: String, episode label: String) {",
        "    private func remote(",
    )
    assert take.index("releaseRemoteTargets()") < take.index("NowPlayingCommands.setEnabled(false)")
    for command in (
        "playCommand",
        "pauseCommand",
        "togglePlayPauseCommand",
        "skipForwardCommand",
        "skipBackwardCommand",
    ):
        assert f"remote(commands.{command})" in take, command
    assert "VideoNowPlaying.scrubTarget(seconds: seconds, durationMs: self.durationMs)" in take
    shown = _between(watch, "    private func showNowPlaying() {", "    /// Nothing here waits for the Mac")
    assert "MPNowPlayingInfoPropertyMediaType: MPNowPlayingInfoMediaType.video.rawValue" in shown
    assert "VideoNowPlaying.shownRate(paused: paused, rate: player.rate)" in shown
    close = _between(watch, "    func close(releaseAudio: Bool = true) {", "    // MARK: Log and watchdog")
    assert close.index("player.replaceCurrentItem(with: nil)") < close.index("releaseRemoteTargets()")
    released = close[close.index("if releaseAudio {") :]
    assert released.index("nowPlayingInfo = nil") < released.index("NowPlayingCommands.setEnabled(false)")
    assert released.index("NowPlayingCommands.setEnabled(false)") < released.index(
        "PlayerAudioSession.deactivate()"
    )


def test_the_episode_plays_on_behind_control_center() -> None:
    watch = source(WATCH)
    init = _between(
        watch,
        "    private init(item: AVPlayerItem?, stream: MacVideoStream?, startMs: Int64) {",
        "observer = player.addPeriodicTimeObserver",
    )
    assert "player.audiovisualBackgroundPlaybackPolicy = .continuesIfPossible" in init
    assert 'AppLog.write("player", "scene \\(newPhase) at \\(video.timeMs) ms' in watch
