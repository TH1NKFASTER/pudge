"""With the answer, "Don't confuse with" stands under the reading and the pitch.

The front keeps only a 70 px word slot once the answer shows, and the note in it ran over
the pitch line (湖: the pitch drawn across "DON'T CONFUSE WITH"). The answer now carries its
own copy under the reading and the pitch, and the front's copy hides with the answer.
"""

from __future__ import annotations

from css_support import css_rules


def test_with_the_answer_the_note_leaves_the_word_slot_for_the_back() -> None:
    rules = css_rules("review_gate.css")
    hidden = ".pudge-review-gate-card.answer-shown .pudge-review-gate-front .pudge-review-gate-dont-confuse"
    assert rules.get(hidden, "display") == "none!important"
    assert rules.get(".pudge-review-gate-back-dont-confuse", "justify-items") == "center"
