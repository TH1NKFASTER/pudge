"""iPhone review cards before an episode: the next card at once, the grade sent behind it.

A grade waited for the Mac's answer (Jiten, and its budget wait) before the Previous line
showed it and the grade buttons came back. Now the graded card shows as Previous at once and
the next card can be graded straight away; the grades go to the Mac one at a time, in order,
each once (an unknown outcome or an error is said, never repeated). Undo takes back a grade
not sent yet on the phone, one on its way once the Mac has answered. The count shows the
grades on their way; with enough graded no further card comes while the Mac counts them.
Source guards: the Swift runs only in Xcode on the Mac.
"""

from __future__ import annotations

import re

from source_policy import source

WATCH = "ios/Pudge/UI/WatchScreen.swift"


def _gate() -> str:
    text = source(WATCH)
    at = text.index("private struct GateGraded: Identifiable {")
    return re.sub(r"\s+", " ", text[at : text.index('/// "Delete …?"', at)])


def _part(gate: str, start: str, end: str) -> str:
    at = gate.index(start)
    return gate[at : gate.index(end, at)]


def test_a_grade_shows_the_next_card_without_waiting_for_the_mac() -> None:
    gate = _gate()
    assert "enum Sent { case waiting, sending, counted }" in gate
    assert "Button(grade.label) { review(card, grade: grade.id) }" in gate
    review = _part(gate, "private func review(_ card: GateCard, grade: String) {", "private func send()")
    assert review.count("await") == 1  # only inside the background task
    assert "graded.append(GateGraded(card: card, grade: grade))" in review
    assert "if sender == nil { sender = Task { await send() } }" in review
    assert "}.disabled(undoing)" in gate and "}.disabled(working)" not in gate


def test_grades_go_one_at_a_time_in_order_and_once() -> None:
    send = _part(_gate(), "private func send() async {", "private func mark(")
    assert "while let next = graded.first(where: { $0.sent == .waiting }) {" in send
    assert "mark(next.id, .sending)" in send
    assert "let result = await media.gateReview(episode.id, card: next.card, grade: next.grade)" in send
    assert send.count("gateReview(") == 1
    assert (
        'if value.outcome == "confirmed" || value.outcome == "already_counted" { mark(next.id, .counted) }'
        in send
    )
    assert "graded.removeAll { $0.id == next.id }" in send


def test_undo_waits_for_a_grade_on_its_way() -> None:
    undo = _part(_gate(), "private func undo() async {", "private func putBack(")
    assert "if last.sent == .waiting { graded.removeLast() putBack(last.card) return }" in undo
    assert "if last.sent == .sending { await sender?.value }" in undo
    assert (
        "guard let counted = graded.last, counted.id == last.id, counted.sent == .counted else { return }"
        in undo
    )


def test_the_count_includes_grades_on_their_way() -> None:
    gate = _gate()
    assert "let done = min(status.required, status.completed + unsent)" in gate
    assert "return unsent >= status.remaining" in gate
    assert (
        'if enoughGraded || (queue.isEmpty && unsent > 0) { Spacer(); ProgressView("Sending the reviews to the Mac…"); Spacer()'
        in gate
    )
    apply = _part(gate, "private func apply(_ value: GateStatus) {", "private func review(")
    assert "graded.filter { $0.sent != .counted }.map(\\.card.id)" in apply
    assert "if !finished { finished = true; onGranted() }" in apply
