"""iPhone audiobook: what the Mac's player and reader already did.

* The sleep timer's "End of chapter" stopped playback at once after a jump into the next chapter;
  it waits for the end of the chapter reached, and the button says that it is set.
* Play or Continue on a book standing at its very end ended again at once; it starts over.
* A light novel whose audiobook was loaded and paused further back opened at the audiobook's
  place, and leaving the reader kept that place as the one read. It opens at the place read unless
  the audio plays or was heard since; Play follows the audio again.
Source guards: the Swift runs only in Xcode on the Mac (PudgeCore's NowPlayingChaptersTests,
LibraryCardsTests and ReadFollowTests cover the rules).
"""

from __future__ import annotations

import re

from source_policy import source

SERVICE = "ios/Pudge/Features/Audio/AudioPlayerService.swift"
READER = "ios/Pudge/UI/ReadScreen.swift"
MEDIA = "ios/Pudge/Features/Media/MediaModel.swift"


def _flat(path: str, start: str, end: str) -> str:
    text = source(path)
    at = text.index(start)
    return re.sub(r"\s+", " ", text[at : text.index(end, at)])


def test_end_of_chapter_follows_a_jump_but_not_the_next_file() -> None:
    seek = _flat(SERVICE, "func seek(_ target: Int64", "private func failJump(")
    assert "if !nextFile, let waited = sleepChapterEnd {" in seek
    assert "NowPlayingChapters.sleepEnd(waited, positionMs: positionMs, chapters: book.chapters)" in seek
    following = _flat(SERVICE, "private func nextPart() async {", "private func nowPlaying() {")
    assert 'offsetMs, reason: "chapter", nextFile: true)' in following
    assert '"Timer: end of chapter"' in source("ios/Pudge/UI/PlayerScreen.swift")


def test_play_at_the_very_end_starts_over() -> None:
    play = _flat(SERVICE, "func play(_ book: AudioManifest", "func seek(_ target: Int64")
    assert (
        "position == nil && AudiobookFinish.startsOver(" in play and 'reason: over ? "reset" : "seek"' in play
    )
    resume = _flat(SERVICE, "func resume() {", "private func reclaimSession() {")
    assert "if needsSeek || over {" in resume and "let target = over ? 0 : positionMs" in resume


def test_an_interrupted_drag_lets_the_players_controls_hide() -> None:
    """The video's position bar: a drag the system took over (a swipe home, a call) never ended,
    and the controls stayed over the picture (the audiobook's timeline had this fixed)."""
    bar = _flat("ios/Pudge/UI/WatchScreen.swift", "struct SeekBar: View {", "private struct ChromeIdle")
    assert ".updating($touching) { _, state, _ in state = true }" in bar
    assert "if !now && dragging { dragging = false; onEditingChanged(false) }" in bar


def test_a_paused_audiobook_does_not_take_the_reader_back() -> None:
    opening = _flat(READER, "let value = try await media.novel(bookId)", "catch { failure = error")
    assert "if follower.active, media.opensAtAudio(bookId, value.marker), let spoken" in opening
    assert "if follower.active { follow = false; followOnPlay = true }" in opening
    save = _flat(READER, "private func save(force: Bool) {", "// MARK: Read marker")
    assert "if !follower.playing { media.readByEye[bookId] = Date().timeIntervalSince1970 }" in save
    assert "if playing, followOnPlay { followOnPlay = false; follow = true }" in source(READER)
    rule = _flat(MEDIA, "func opensAtAudio(", "func startPosition(")
    assert "ReadFollow.opensAtAudio(playing: app.player.playing, heardAt: app.player.heardAt," in rule
