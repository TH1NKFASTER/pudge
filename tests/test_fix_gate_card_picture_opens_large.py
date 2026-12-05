"""The picture of a review card is larger and opens large on a click or a trackpad pinch.

Jiten's card pictures (a frame of the episode, a manga page) were shown at their own small
size in the review gate before an episode, and could not be opened. Now the gate shows them
taller (30 % of the window, 160-320 px; the sidebar card 96-150 px), and a click or
a pinch opens the picture over the gate like a cover; while it is open the gate's keys do
nothing and Escape closes the picture first.
"""

from __future__ import annotations

from css_support import css_rules
from study_page_support import GATE_VIEW
from test_fix_gate_save_queue import QUEUE_GATE

PICTURE_GATE = (
    QUEUE_GATE
    + r"""
window.GATE_CARDS[0] = reviewCard(1, '猫', 'ねこ', {pudgeContextImage: 'covers/scene.jpg'});
"""
)

VIEW = (
    GATE_VIEW
    + r"""
const picture = () => gate().querySelector('.pudge-review-gate-image img');
const preview = () => document.querySelector('.pudge-cover-preview.open img')?.getAttribute('src') ?? null;
const gesture = (img, type, scale) => { const event = new Event(type, {bubbles: true, cancelable: true}); event.scale = scale; img.dispatchEvent(event); };
const opened = () => ({preview: preview(), gate: PudgeReviewGate.isOpen(), sent: window.SENT.length});
"""
)


def test_a_click_on_the_cards_picture_opens_it_over_the_gate(page) -> None:
    result = page.run(
        VIEW
        + r"""
        await startPlay(EPISODE); await __tick(20);
        await space(); await __tick(10);                       // the answer side, with its picture
        await __click('.pudge-review-gate-image img'); await __tick(300);
        const out = {clicked: opened()};
        await __key('3', {code: 'Digit3'}, 'body'); await space(); await __tick(20);
        out.keys = opened();                                   // the gate's keys wait for the picture
        await __key('Escape', {code: 'Escape'}, 'body'); await __tick(300);
        out.escaped = opened();                                // Escape closes the picture, not the gate
        gesture(picture(), 'gesturestart', 1); gesture(picture(), 'gesturechange', 2); gesture(picture(), 'gestureend', 2);
        await __tick(300);
        out.pinched = opened();
        return out;
        """,
        before=PICTURE_GATE,
    )
    out = result.value
    assert out["clicked"] == {"preview": "covers/scene.jpg", "gate": True, "sent": 0}
    assert out["keys"] == {"preview": "covers/scene.jpg", "gate": True, "sent": 0}
    assert out["escaped"] == {"preview": None, "gate": True, "sent": 0}
    assert out["pinched"] == {"preview": "covers/scene.jpg", "gate": True, "sent": 0}


def test_the_pictures_are_taller_and_open_above_the_gate() -> None:
    gate = css_rules("review_gate.css").declarations(".pudge-review-gate-image img")
    assert gate["height"] == "clamp(160px,30vh,320px)" and gate["max-height"] == "320px"
    assert (gate["max-width"], gate["object-fit"], gate["cursor"]) == ("100%", "contain", "zoom-in")
    sidebar = css_rules("sidebar_companion.css").declarations(".sidebar-due-image img")
    assert sidebar["height"] == "clamp(96px,16vh,150px)" and sidebar["max-height"] == "150px"
    over = int(css_rules("cover_preview.css").declarations(".pudge-cover-preview")["z-index"])
    under = int(css_rules("review_gate.css").declarations(".pudge-review-gate")["z-index"])
    assert over > under
