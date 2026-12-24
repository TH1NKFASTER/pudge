"""Words written the same way say "Don't confuse with" on the card (as jpdb and Jiten).

Two due cards of 節 (せつ "section" and ふし "joint") came one after the other with
identical fronts, so the second looked like the first again. Each review card now carries
the other words of the review spelled like it (reading and first meaning), and the review
gate and the sidebar card show them under the word: "Don't confuse with: ふし — joint".
"""

from __future__ import annotations

from pathlib import Path

from pudge.confusable_words import annotate, front_spelling
from study_page_support import GATE_VIEW
from test_fix_gate_save_queue import QUEUE_GATE
from test_v227_r5_review_gate_cover_escape import FakeStudyService, _api


def _card(word_id, text, reading, meaning, **extra):
    return {
        "wordId": word_id,
        "readingIndex": 0,
        "wordText": f"{text}[{reading}]" if reading else text,
        "wordTextPlain": text,
        "definitions": [{"meanings": [meaning, "other sense"]}],
        **extra,
    }


SETSU = _card(1, "節", "せつ", "section; paragraph")
FUSHI = _card(2, "節", "ふし", "joint; knot; knuckle")
NEKO = _card(3, "猫", "ねこ", "cat")


def test_cards_spelled_alike_name_each_other() -> None:
    setsu, fushi, neko = annotate([SETSU, FUSHI, NEKO])
    assert setsu["pudgeConfusables"] == [{"reading": "ふし", "meaning": "joint; knot; knuckle"}]
    assert fushi["pudgeConfusables"] == [{"reading": "せつ", "meaning": "section; paragraph"}]
    assert "pudgeConfusables" not in neko


def test_the_review_pool_counts_and_a_word_never_names_itself() -> None:
    (setsu,) = annotate([SETSU], pool=[SETSU, dict(SETSU), FUSHI, NEKO])
    assert setsu["pudgeConfusables"] == [{"reading": "ふし", "meaning": "joint; knot; knuckle"}]
    # Jiten's reading rows (no ruby in wordText), a long meaning cut short, at most three.
    rows = _card(4, "節", "", "a" * 60, readings=[{"readingIndex": 0, "rubyText": "節[よ]"}])
    extra = [_card(5 + n, "節", f"せち{n}", "m") for n in range(4)]
    (out,) = annotate([SETSU], pool=[rows, *extra])
    assert out["pudgeConfusables"][0] == {"reading": "よ", "meaning": "a" * 39 + "…"}
    assert len(out["pudgeConfusables"]) == 3
    assert front_spelling({"wordText": "節[せつ]"}) == "節"


def test_the_phones_review_cards_name_them_too() -> None:
    """Sent and shown on the iPhone's review cards as well, before the answer: they had neither
    the review's other words written alike nor Jiten's other readings."""
    from pudge.iphone_media import IPhoneMedia

    setsu, _fushi, neko = annotate(
        [{**SETSU, "confusableReadings": ["ふし", " ", "ふし", "よ"]}, FUSHI, NEKO]
    )
    card = IPhoneMedia._gate_card(setsu)
    assert card["dontConfuse"] == [{"reading": "ふし", "meaning": "joint; knot; knuckle"}]
    assert card["confusableReadings"] == ["ふし", "よ"]
    assert (IPhoneMedia._gate_card(neko)["dontConfuse"], card["word"]) == ([], "節")


class _TwinService(FakeStudyService):
    def __init__(self) -> None:
        super().__init__()
        self.cards = [
            {**SETSU, "pudgeCardKey": "1:0"},
            {**FUSHI, "pudgeCardKey": "2:0"},
            {**NEKO, "pudgeCardKey": "3:0"},
        ]


def test_the_gate_issues_cards_with_their_lookalikes(tmp_path: Path) -> None:
    api, video, _service = _api(tmp_path, count=3, service=_TwinService())
    begun = api.review_gate_begin(str(video))
    by_id = {card["wordId"]: card for card in begun["cards"]}
    assert by_id[1]["pudgeConfusables"][0]["reading"] == "ふし"
    assert by_id[2]["pudgeConfusables"][0]["reading"] == "せつ"
    assert "pudgeConfusables" not in by_id[3]


TWIN_GATE = (
    QUEUE_GATE
    + r"""
window.GATE_CARDS[0] = reviewCard(1, '節', 'せつ', {pudgeConfusables: [{reading: 'ふし', meaning: 'joint; knot'}]});
window.GATE_CARDS[1] = reviewCard(2, '節', 'ふし', {pudgeConfusables: [{reading: 'せつ', meaning: 'section'}]});
"""
)


def test_the_gate_shows_dont_confuse_with_on_the_front_and_with_the_answer(page) -> None:
    result = page.run(
        GATE_VIEW
        + r"""
        await startPlay(EPISODE); await __tick(20);
        const note = (where = '.pudge-review-gate-front') => { const box = gate().querySelector(`${where} .pudge-review-gate-dont-confuse`); return box ? [...box.children].map(child => child.textContent.trim()) : null; };
        const out = {front: note(), label: PudgeI18n.t('gate.dontConfuseWith'), ru: null};
        out.backBeforeAnswer = gate().querySelector('.pudge-review-gate-back')?.hidden;
        await space(); await __tick(10);
        out.answer = note('.pudge-review-gate-back');
        return out;
        """,
        before=TWIN_GATE,
    )
    out = result.value
    assert out["label"] == "Don't confuse with"
    assert out["front"] == ["Don't confuse with", "ふし — joint; knot"]
    assert out["backBeforeAnswer"] is True  # the back (with its copy) shows only with the answer
    assert out["answer"] == out["front"]  # with the answer: under the reading and the pitch


def test_the_sidebar_card_shows_it_under_the_word(page) -> None:
    from test_sidebar_companion_followup import SLOT, card, reviews

    setsu = card(
        1, "節", "節[せつ]", pitchAccents=[], pudgeConfusables=[{"reading": "ふし", "meaning": "joint"}]
    )
    result = page.run(
        SLOT
        + r"""
        await __tick(1100);
        const note = () => { const box = slot().querySelector('.sidebar-due-card .sidebar-due-dont-confuse'); return box ? [...box.children].map(child => child.textContent.trim()) : null; };
        const out = {front: note()};
        await __click('[data-sc-reveal]'); await __tick(20);
        out.answer = note();
        return out;
        """,
        before=reviews(setsu),
    )
    assert result.value == {
        "front": ["Don't confuse with", "ふし — joint"],
        "answer": ["Don't confuse with", "ふし — joint"],
    }
