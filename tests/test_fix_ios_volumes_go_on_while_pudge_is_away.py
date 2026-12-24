"""iPhone/iPad: a light novel or manga volume comes past the router with Pudge away too.

policy: the app is Swift, built and run only in Xcode on the Mac.

A volume asked for just before another app was opened went on with iOS, over the router: 20 MB in a
minute. Past the router it is here in seconds, and iOS lets Pudge run for about 25 of them. The
light novel that follows its audiobook was not downloaded at all when Pudge was suspended while
the Mac packed it ("The network connection was lost").
"""

from __future__ import annotations

import re

from source_policy import source

MEDIA = "ios/Pudge/Features/Media/MediaModel.swift"
LANE = "ios/Pudge/Features/Transfers/DirectLane.swift"


def _swift(start: str, end: str, relative: str = MEDIA) -> str:
    text = source(relative)
    at = text.index(start)
    return re.sub(r"\s+", " ", text[at : text.index(end, at + len(start))])


def test_volumes_and_their_ocr_go_on_here_and_episodes_with_ios() -> None:
    transfer = _swift("    private func transfer(", "    private func rangedAttempt(")
    assert (
        "let stays = volume && volumesStay != nil && direct.mayBring(sizeBytes - offset, current) "
        "if already || (carriesOn && !stays) {" in transfer
    )
    assert "volume: true" in _swift("func downloadReading(", "/// Asks the Mac to pack a volume")
    assert "volume: true" in _swift("private func downloadOCR(", "try FileIntegrity.verify(partial")
    assert "volume:" not in _swift("private func fetch(", "/// Downloads a file the Mac prepared")
    # Only where that way gave more before: elsewhere iOS has them in the moment Pudge is left.
    assert "&& volumesStay != nil && direct.works) }" in _swift(
        "private func handOverDownloads()", "private func watchCarried("
    )
    may = _swift("func mayBring(", "    }", LANE)
    assert "open(client) != nil || (uses(client) && works && (search != nil || way.looks(" in may


def test_ios_gets_what_is_left_before_pudges_time_is_over() -> None:
    left = _swift("    private func leftFront()", "    }")
    assert left.index("letVolumesStay()") < left.index("handOverDownloads()")
    stay = _swift("private func letVolumesStay()", "private func cameToFront()")
    assert "UIApplication.shared.backgroundTimeRemaining > 5" in stay
    assert "volumesStay = nil handOverDownloads()" in stay
    assert (
        stay.index("backgroundTime(") < stay.index("handOverDownloads()") < stay.index("endBackgroundTime(")
    )
    # One that follows its audiobook begins just after Pudge was left.
    begin = _swift("func downloadReading(", "let partial = readingFolder")
    assert "letVolumesStay()" in begin
    # The Mac does not answer past the router: iOS has it at once, not after those seconds.
    assert "if await direct.find(client) || carriesOn, goesOn(front, target) { front.move() }" in _swift(
        "private func watchRouter(", "private func watchDirectWay("
    )


def test_a_question_the_mac_does_not_answer_for_a_moment_is_asked_again() -> None:
    again = _swift("private func askAgain<T>(", "/// The record of a volume unpacked")
    assert "guard TransferRetry.isTransient(error), unanswered < 30 else { throw error } return nil" in again
    for start, end in (
        ("private func packed(", "private func askAgain<T>("),
        ("func getOCR(", "private func downloadOCR("),
        ("private func preparedVideo(", "private func fetch("),
    ):
        assert "try await askAgain(&unanswered" in _swift(start, end), start
    for start in ("func downloadReading(", "private func downloadOCR("):
        assert "try await packed(route, client: client)" in _swift(start, "try await transfer("), start
