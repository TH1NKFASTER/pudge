"""iPhone/iPad: following the audio keeps the spoken text between 10 % and 90 % of the screen
(Swift; runs only in Xcode / `swift test` on the Mac).

The light-novel reader centred the spoken line, but at a chapter's start or end centring
could not scroll any further: the line stood at the very top or ran down to the very bottom
(under the audio bar). The read-along text of the audiobook player centred a whole
paragraph, so in a long paragraph the spoken sentence sat at an edge or out of view. Now
both keep a tenth of the screen free above and below the text while the audio is followed,
and the player puts the spoken sentence as high on screen as it stands in its paragraph,
clamped to 10-90 %; a place restored with the audio comes back a tenth down the screen."""

from __future__ import annotations

from source_policy import source

CORE = "ios/PudgeCore/Sources/PudgeCore/ReadAlong.swift"
TESTS = "ios/PudgeCore/Tests/PudgeCoreTests/ReadFollowTests.swift"
READER = "ios/Pudge/UI/ReadScreen.swift"
PLAYER = "ios/Pudge/UI/PlayerScreen.swift"


def test_the_core_anchor_stays_within_the_middle_eighty_percent() -> None:
    core = source(CORE)
    assert "public static let edge = 0.1" in core
    assert "return min(1 - edge, max(edge, middle))" in core
    assert "public func followAnchor(paragraph range: Range<Int>, current: Int) -> Double" in core
    tests = source(TESTS)
    assert "func testTheSpokenPartStandsAsHighAsInItsParagraphWithinTheMiddleEightyPercent()" in tests
    assert "func testAChapterParagraphAnchorsOnItsSpokenSentence()" in tests


def test_the_reader_keeps_room_at_a_chapters_start_and_end_while_following() -> None:
    reader = source(READER)
    assert "struct FollowEdgeRoom: View" in reader
    assert ".containerRelativeFrame(.vertical) { length, _ in length * ReadFollow.edge }" in reader
    stack = reader[reader.index("LazyVStack(alignment: .leading, spacing: style.fontSize * 0.6) {") :]
    stack = stack[: stack.index("} else if let failure {")]
    assert stack.count("if follower.active { FollowEdgeRoom() }") == 2
    assert stack.index("if follower.active { FollowEdgeRoom() }") < stack.index("Text(chapter.title)")
    assert stack.rindex("if follower.active { FollowEdgeRoom() }") > stack.index("footer")
    assert "let anchor = follower.active ? UnitPoint(x: 0.5, y: ReadFollow.edge) : .top" in reader


def test_the_players_read_along_anchors_on_the_spoken_sentence() -> None:
    player = source(PLAYER)
    screen = player[player.index("struct ReadAlongScreen: View {") :]
    assert screen.count("FollowEdgeRoom()") == 2
    assert "anchor: .center" not in screen[: screen.index("private func paragraph(")]
    assert screen.count("chapter.followAnchor(paragraph: range, current: value)") == 2
