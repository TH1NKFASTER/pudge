"""iPhone audiobook: ±15 s stops at a chapter's start, and the audio session is set off the main thread.

User: "при нажатии на +-15 при переходе на некст/пред главу нужно просто переходить на начало
некст главы или на начало текущей". Forward past the next chapter's start stops at it; back past
the current chapter's start stops at it, and the next press (right at the start) goes on into the
previous chapter. The player's, the reader's and the lock screen's buttons.

Xcode's "AVAudioSession Hang Risk": the audiobook set its audio session on the main thread; it is
set on the video player's serial queue now, awaited before the book plays.

Source guards: the Swift runs only in Xcode on the Mac (PudgeCore's NowPlayingChaptersTests cover
the chapter stops).
"""

from __future__ import annotations

import re

from source_policy import source

SERVICE = "ios/Pudge/Features/Audio/AudioPlayerService.swift"
SCREEN = "ios/Pudge/UI/PlayerScreen.swift"
READER = "ios/Pudge/UI/ReadScreen.swift"
WATCH = "ios/Pudge/UI/WatchScreen.swift"
CHAPTERS = "ios/PudgeCore/Sources/PudgeCore/NowPlayingChapters.swift"


def _flat(path: str, start: str, end: str) -> str:
    text = source(path)
    at = text.index(start)
    return re.sub(r"\s+", " ", text[at : text.index(end, at)])


def test_fifteen_seconds_stop_at_a_chapter_start() -> None:
    chapters = re.sub(r"\s+", " ", source(CHAPTERS))
    assert (
        "if let next = list.first(where: { $0.startMs > positionMs })?.startMs, plain > next { return next }"
        in chapters
    )
    assert "if plain < start && positionMs - start > skipStopMs { return start }" in chapters
    skip = _flat(SERVICE, "func skip(_ seconds: Int64) {", "func nextChapter()")
    assert "NowPlayingChapters.skipTarget(positionMs: positionMs, deltaMs: seconds * 1000," in skip
    for path in (SCREEN, READER):
        text = source(path)
        assert "player.jump(-15)" not in text and "player.jump(15)" not in text
        assert "Button { player.skip(-15) }" in text and "Button { player.skip(15) }" in text
    service = source(SERVICE)
    assert "self?.skip(skip)" in service and "self?.skip(-skip)" in service


def test_the_audiobook_session_is_set_off_the_main_thread() -> None:
    service = source(SERVICE)
    assert "AVAudioSession.sharedInstance().setActive" not in service
    play = _flat(SERVICE, "func play(_ book: AudioManifest", "func seek(_ target: Int64")
    assert "try await PlayerAudioSession.activateSpokenAudio()" in play
    assert "guard sessionId == session, self.book?.assetId == book.assetId else { return }" in play
    assert "if releaseSession { PlayerAudioSession.deactivate() }" in _flat(
        SERVICE, "func stop(releaseSession: Bool = true) {", "func playerDismissed() {"
    )
    session = _flat(WATCH, "static func activateSpokenAudio() async throws {", "static func deactivate()")
    assert "queue.async {" in session and "setCategory(.playback, mode: .spokenAudio)" in session
