"""iPhone audiobook screen: the chapter rows show where the listening is.

Listened chapters are filled green, the place's chapter is filled with the accent as far as it
is listened, with a bar at its edge and a sound mark that moves while the book plays here
(paused: a pause mark). The rows follow the player while this book plays. Source guards: the
Swift runs only in Xcode on the Mac (PudgeCore's ChapterListeningTests cover the states).
"""

from __future__ import annotations

import re

from source_policy import source

LIBRARY = "ios/Pudge/UI/LibraryScreen.swift"


def _flat(start: str, end: str) -> str:
    text = source(LIBRARY)
    at = text.index(start)
    return re.sub(r"\s+", " ", text[at : text.index(end, at)])


def test_the_chapter_rows_are_filled_by_listening() -> None:
    detail = _flat('Section("Chapters") {', 'Section("Bookmarks") {')
    assert (
        "AudiobookChapterRows(model: model, player: model.player, book: book, ready: ready) { start in"
        in detail
    )
    rows = _flat("private struct AudiobookChapterRows: View {", "private struct ChapterFill: View {")
    assert "@ObservedObject var player: AudioPlayerService" in rows  # follows the playing place
    assert "if player.book?.assetId == book.assetId { return player.positionMs }" in rows
    assert (
        "ChapterListening.states(chapters: book.chapters, positionMs: positionMs, "
        "durationMs: book.durationMs, finished: model.isFinished(book))"
    ) in rows
    assert ".symbolEffect(.variableColor.iterative, isActive: playingHere)" in rows
    assert ".listRowBackground(ChapterFill(state: state))" in rows
    fill = _flat("private struct ChapterFill: View {", "extension PudgeModel {")
    assert "case .listened: PudgeTheme.good.opacity(0.16)" in fill
    assert (
        "case .current(let share): PudgeTheme.accent.opacity(0.28).frame(width: proxy.size.width * share)"
        in fill
    )
