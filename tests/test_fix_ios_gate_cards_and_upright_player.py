"""iPhone review cards before an episode, and the video player held upright.

* In landscape the definition was below the fold under the large word: the word and its
  answer are side by side there now.
* Cancel on the cards, then Play again: the episode played without them (the Mac never got a
  request; the last quick check had said "unavailable" while the Mac answered the reviews).
  Reviews begun and left are asked for again on the local network whatever that check said.
* The previous card and its grade with Undo, as on the Mac: the Mac takes the grade back
  (episodes/<id>/gate/undo) and the card is reviewed again.
* The player follows the phone: upright it shows the picture at the top and the subtitles,
  as large as on the side, under it; it opens the way the phone is held (it opened upright
  and turned to landscape a moment later); its lock keeps the side shown.
Invented data only. Source guards: the Swift runs only in Xcode on the Mac (PudgeCore's
PlayerOrientationTests cover the orientation rule).
"""

from __future__ import annotations

import re

from source_policy import source
from test_iphone_media import _api, _episode, service  # noqa: F401 - service is a fixture

WATCH = "ios/Pudge/UI/WatchScreen.swift"
MEDIA = "ios/Pudge/Features/Media/MediaModel.swift"


def _flat(path: str, start: str, end: str | None = None) -> str:
    text = source(path)
    at = text.index(start)
    part = text[at : text.index(end, at)] if end else text[at:]
    return re.sub(r"\s+", " ", part)


def test_the_phone_takes_the_previous_grade_back_on_the_mac(service, tmp_path) -> None:  # noqa: F811
    episode = _episode(service, tmp_path, "1\n00:00:01,000 --> 00:00:02,000\nうん\n")
    calls = []
    status = {
        "enabled": True,
        "blocking": True,
        "granted": False,
        "required": 3,
        "completed": 1,
        "remaining": 2,
        "review_actions": {"actions": [{"id": "pass", "label_en": "Pass", "tone": "good"}]},
    }
    service.api = _api(
        review_gate_undo=lambda *args: calls.append(args) or {**status, "ok": True, "outcome": "undone"}
    )
    view = service.media.handle(
        "POST", f"/api/v2/media/episodes/{episode}/gate/undo", {}, lambda: {"wordId": 9, "readingIndex": 1}
    )
    assert view["outcome"] == "undone" and view["completed"] == 1 and view["blocking"] is True
    assert [g["id"] for g in view["grades"]] == ["pass"] and view["cards"] == []
    assert calls[0][1:] == (9, 1) and calls[0][0].endswith("ep.mkv")


def test_the_cards_show_the_answer_beside_the_word_in_landscape() -> None:
    gate = _flat(WATCH, "struct ReviewGateScreen: View {", '/// "Delete …?"')
    assert "@Environment(\\.verticalSizeClass) private var verticalSize" in gate
    assert "private var wide: Bool { verticalSize == .compact }" in gate
    assert (
        "HStack(alignment: .top, spacing: 24) { ScrollView { front(card).frame(maxWidth: .infinity) } "
        "ScrollView { answer(card).frame(maxWidth: .infinity, alignment: .leading) } }"
    ) in gate


def test_words_written_alike_are_named_before_the_answer() -> None:
    """The Mac's "Don't confuse with" and "Confusable readings" (sent by _gate_card, see
    test_fix_dont_confuse_same_spelling.py) under the word; absent from an older Mac's answer."""
    fields = _flat("ios/PudgeCore/Sources/PudgeCore/MediaContracts.swift", "public struct GateCard:")
    assert "public let dontConfuse: [GateConfusable]?" in fields
    assert "public let confusableReadings: [String]?" in fields
    front = _flat(WATCH, "private func front(_ card: GateCard)", "private func answer(")
    assert "confusables(card)" in front and "Don't confuse with" in front


def test_the_previous_card_can_be_undone() -> None:
    gate = _flat(WATCH, "struct ReviewGateScreen: View {", '/// "Delete …?"')
    assert "if let last = graded.last { previous(last) }" in gate
    assert 'Button("Undo") { Task { await undo() } }' in gate
    review = gate[gate.index("private func review(") : gate.index("private func undo()")]
    assert 'if value.outcome == "confirmed" || value.outcome == "already_counted" {' in review
    assert "graded.append(GateGraded(card: card, grade: grade))" in review
    undo = gate[gate.index("private func undo()") :]
    assert 'case .success(let value) where value.outcome == "undone":' in undo
    assert "putBack(last.card)" in undo and "graded.removeLast()" in undo
    assert "queue.insert(card, at: 0)" in undo
    media = _flat(MEDIA, "func gateUndo(", "/// The saved copy of the period")
    assert 'connection().media("episodes/\\(episode)/gate/undo", post: request, as: GateStatus.self)' in media


def test_reviews_left_unfinished_are_asked_for_again() -> None:
    media = _flat(MEDIA, "private static let gateUnfinishedKey", "func gateReview(")
    assert "if status.blocking && !status.granted { ids.append(episode) }" in media
    assert "noteGate(episode, status)" in media
    start = _flat(WATCH, "func start(_ local: LocalEpisode, media: MediaModel) {", "func watch(")
    assert "let unfinished = media.gateUnfinished(local.id) && media.app.onLocalNetwork" in start
    assert "guard media.app.macConnection != nil, unfinished || !media.app.macOffline else {" in start
    assert "guard reached || unfinished else {" in start
    assert "try await media.gateBegin(local.id, within: reached ? nil : 6)" in start
    watch = _flat(WATCH, "func watch(_ item: EpisodeItem, media: MediaModel) {", "func streamNow(")
    assert "for attempt in 0..<2 {" in watch


def test_the_upright_player_shows_the_subtitles_under_the_picture() -> None:
    player = _flat(WATCH, "struct VideoPlayerScreen: View {", "struct SeekBar: View {")
    assert (
        "private var upright: Bool { UIDevice.current.userInterfaceIdiom != .pad && "
        "screenBox.height > screenBox.width }"
    ) in player
    assert ".frame(height: upright ? pictureHeight(screenBox) : nil)" in player
    assert ".frame(maxHeight: .infinity, alignment: upright ? .top : .center)" in player
    assert "if upright { uprightSubtitle }" in player
    assert "top: upright && pictureBottom > 0 ? pictureBottom + 4 : nil)" in player
    # As large as on the side, not scaled to the small picture.
    assert (
        "let box = upright ? CGSize(width: screenBox.height, height: screenBox.width) : screenBox" in player
    )
    touch = _flat(WATCH, "final class PlayerTouchView: UIView {", "/// Handles first, then the line")
    assert "let y = top.map { fromWindow(CGPoint(x: 0, y: $0)).y } ?? bottom - height" in touch
