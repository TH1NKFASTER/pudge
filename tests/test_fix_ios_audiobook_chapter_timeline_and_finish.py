"""iPhone/iPad audiobook player: the current chapter marked on the timeline, its time left by
its title, and Mark finished in view (Swift; runs only in Xcode / `swift test` on the Mac).

The player's only Finished button sat below Read along (out of view without scrolling) and
the library offered none: a book could not be finished from the phone without listening to
the end. Mark finished is now in the player next to the sleep timer, on the book's screen and
on its card (Mark unfinished on a finished one). The timeline marks the start and end of the
chapter under the thumb (a book of more than one chapter), and the chapter line says what is
left of that chapter.
"""

from __future__ import annotations

from source_policy import source

CORE = "ios/PudgeCore/Sources/PudgeCore/ChapterTimeline.swift"
TESTS = "ios/PudgeCore/Tests/PudgeCoreTests/ChapterTimelineTests.swift"
PLAYER = "ios/Pudge/UI/PlayerScreen.swift"
LIBRARY = "ios/Pudge/UI/LibraryScreen.swift"
MODEL = "ios/Pudge/App/PudgeModel.swift"


def _between(text: str, start: str, end: str) -> str:
    text = text[text.index(start) :]
    return text[: text.index(end)]


def test_the_core_rules_have_xctests() -> None:
    core = source(CORE)
    assert "guard shown.count > 1, shown.number != nil, durationMs > 0 else { return nil }" in core
    assert '+ " left"' in core
    assert "return thumb / 2 + f * max(0, width - thumb)" in core
    tests = source(TESTS)
    for name in (
        "func testTheCurrentChaptersStartAndEndAreMarkedOnTheBook()",
        "func testTheChapterLineSaysWhatIsLeftOfTheChapter()",
        "func testTheThumbAndTheMarksShareOneTrack()",
    ):
        assert name in tests, name


def test_the_player_marks_the_chapter_and_says_what_is_left_of_it() -> None:
    player = source(PLAYER)
    screen = _between(player, "struct PlayerScreen: View {", "struct BookTimeline: View {")
    assert (
        "ChapterTimeline.chapterLine(positionMs: shown, durationMs: book.durationMs, chapters: book.chapters)"
        in screen
    )
    assert (
        "marks: ChapterTimeline.marks(positionMs: shown, durationMs: book.durationMs, chapters: book.chapters)"
        in screen
    )
    assert "Slider(" not in screen.split("Menu {", 1)[0]
    timeline = player[player.index("struct BookTimeline: View {") :]
    assert "ChapterTimeline.x(fraction: value, width: width, thumb: thumb)" in timeline
    assert "DragGesture(minimumDistance: 0)" in timeline
    assert '.accessibilityLabel("Position in audiobook")' in timeline
    assert ".accessibilityAdjustableAction" in timeline


def test_mark_finished_is_in_view_and_in_the_library() -> None:
    player = _between(source(PLAYER), "struct PlayerScreen: View {", "struct BookTimeline: View {")
    # "End of chapter" is named on the button too (nothing showed that it was set).
    sleep = player.index('"Sleep timer" : "Timer: end of chapter"), systemImage: "moon"')
    mark = player.index('label: { Label("Mark finished", systemImage: "checkmark.circle")')
    assert sleep < mark < player.index('Label("Read along"')
    # Far from the end it asks first (a stray tap marked a book finished at 2:19 of 7:21).
    assert "finishPrompt = true" in player and 'confirmationDialog("Mark this book finished?"' in player
    assert 'Button("Finished") { player.pause(); player.save("finish") }' not in player
    library = source(LIBRARY)
    card = _between(library, "struct BookCard: View {", "struct BookSeriesCard: View {")
    assert 'Button { model.markFinished(book) } label: { Label("Mark finished"' in card
    assert 'Button { model.markUnfinished(book) } label: { Label("Mark unfinished"' in card
    book = _between(library, "struct BookScreen", ".navigationTitle(")
    assert 'Button("Mark finished") { model.markFinished(book) }' in book
    model = _between(
        source(MODEL), "    func markFinished(_ book: AudioManifest) {", "private func adoptMacFinished"
    )
    assert 'player.pause(); player.save("finish")' in model
    assert 'reason: "finish")' in model
    assert "try store.enqueue(checkpoint); finishedHere[book.assetId] = true" in model
