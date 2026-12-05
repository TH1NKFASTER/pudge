"""iPhone/iPad audiobook timeline: the chapter's marks stay in sight under the thumb (Swift;
runs only in Xcode / `swift test` on the Mac).

In a chapter's last minutes the thumb stood on its end mark: the thumb was drawn after the
marks and is wider than them, so the end could not be seen. The marks now go over the
thumb, taller than it, white with a dark edge (seen on the white thumb and on the track).
"""

from __future__ import annotations

from source_policy import source

PLAYER = "ios/Pudge/UI/PlayerScreen.swift"


def test_the_chapter_marks_stay_in_sight_under_the_thumb() -> None:
    player = source(PLAYER)
    timeline = player[player.index("struct BookTimeline: View {") :]
    thumb = timeline.index("Circle().fill(Color.white).frame(width: CGFloat(thumb)")
    marks = timeline.index("ForEach(Array([marks.start, marks.end].enumerated())")
    assert thumb < marks
    assert ".frame(width: 3, height: CGFloat(thumb) + 8)" in timeline
    assert ".overlay(Capsule().stroke(Color.black.opacity(0.6), lineWidth: 1))" in timeline
    assert ".allowsHitTesting(false)" in timeline[marks:]
