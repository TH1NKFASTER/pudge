"""Review round 7 (the changes after 0.8.1): small follow-ups.

* The review gate page asked for the count of an unsettled grade every 5 s for as long as
  the gate stayed open, also after Pudge had given up settling it (its last check is about
  14 minutes after the grade). It stops after 16 minutes now.
* iPhone audiobook timeline: a touch the system takes over (a call, a pulled-down
  notification) ends no drag, so the timeline stayed on the dragged place and ignored the
  playback. Its touch state now resets by itself.
* LibraryCards.swift: the doc comment of CardDownload sat on JobPhase.
"""

from __future__ import annotations

from source_policy import source
from test_fix_gate_unknown_grade_resolves import UNKNOWN_GATE
from test_fix_gate_save_queue import QUEUE_VIEW

PLAYER = "ios/Pudge/UI/PlayerScreen.swift"
CARDS = "ios/PudgeCore/Sources/PudgeCore/LibraryCards.swift"


def test_the_page_stops_asking_about_a_grade_pudge_gave_up_on(page) -> None:
    result = page.run(
        QUEUE_VIEW
        + r"""
        window.REQUIRED = 2;
        await startPlay(EPISODE); await __tick(20);
        await gradeGood();
        window.UNKNOWN = ['1:0'];
        await answer({ok: false, outcome: 'unknown', ...unknownStatus()});
        await __tick(20);
        const calls = () => __apiCalls.filter(call => call.name === 'review_gate_status').length;
        for (let i = 0; i < 12; i += 1) await __tick(5100);    // the first minute: asked each time
        const firstMinute = calls();
        for (let i = 0; i < 200; i += 1) await __tick(5100);   // 17 more minutes, never settled
        const afterAll = calls();
        for (let i = 0; i < 24; i += 1) await __tick(5100);
        return {firstMinute, afterAll, later: calls(), open: PudgeReviewGate.isOpen()};
        """,
        before=UNKNOWN_GATE,
    )
    out = result.value
    assert out["firstMinute"] >= 10
    assert out["afterAll"] <= 16 * 12 + 4  # about one check every 5 s for 16 minutes
    assert out["later"] == out["afterAll"]  # then no more
    assert out["open"] is True  # the gate itself stays (the grade may still be settled by hand)


def test_the_timeline_lets_go_of_a_touch_the_system_took() -> None:
    timeline = source(PLAYER)
    timeline = timeline[timeline.index("struct BookTimeline: View {") :]
    assert "@GestureState private var touching = false" in timeline
    assert ".updating($touching) { _, state, _ in state = true }" in timeline
    assert ".onChange(of: touching) { _, now in if !now && dragging { dragging = false } }" in timeline


def test_card_download_keeps_its_doc_comment() -> None:
    cards = source(CARDS)
    assert "/// Download state of a card's item on this device.\npublic enum CardDownload" in cards
    assert "/// The phases of the phone's own jobs (MediaModel's VideoJob).\npublic enum JobPhase" in cards
