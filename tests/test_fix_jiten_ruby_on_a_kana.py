"""Jiten's ruby can annotate one kana: the counter in 1[いっ]カ[か]月[げつ] (一か月).

The review cards before an episode showed "1 カ[か]月": a bracket was read only after kanji or
digits, so the one after カ stayed as text (and the readings came out いっかかげつ or with the
bracket in them). Now a kana read as itself shows plain, a kana read otherwise (ケ[か]) gets
its reading above it, and every reader on the Mac reads 1[いっ]カ[か]月[げつ] as いっかげつ.
"""

from __future__ import annotations

from pudge.iphone_media import IPhoneMedia
from pudge.jiten_ruby import ruby_reading


def test_every_reader_reads_a_bracketed_kana() -> None:
    assert ruby_reading("1[いっ]カ[か]月[げつ]") == "いっかげつ"
    assert ruby_reading("1ケ[か]月[げつ]") == "1かげつ"
    # As before: kana before kanji stay, digits share the kanji's reading, ordinals, plain text.
    assert ruby_reading("お茶[ちゃ]") == "おちゃ"
    assert ruby_reading("１０万[じゅうまん]") == "じゅうまん"
    assert ruby_reading("第[だい]2[に]") == "だいに"
    assert ruby_reading("生[せい]活[かつ]") == "せいかつ"
    assert ruby_reading("abc") == "abc"
    card = IPhoneMedia._gate_card(
        {
            "wordId": 1,
            "readingIndex": 0,
            "wordTextPlain": "1カ月",
            "readings": [{"readingIndex": 0, "text": "1[いっ]カ[か]月[げつ]"}],
        }
    )
    assert (card["word"], card["reading"]) == ("1カ月", "いっかげつ")


def test_the_review_card_shows_no_bracket_after_the_kana(page) -> None:
    from study_page_support import GATE, GATE_VIEW

    before = (
        GATE
        + "window.GATE_CARDS[0] = reviewCard(1, '1カ月', 'いっかげつ', {readings: ["
        + "{readingIndex: 0, text: 'いっかげつ', rubyText: '1[いっ]カ[か]月[げつ]'}]});"
        + "window.GATE_CARDS[1] = reviewCard(2, '1ケ月', 'いっかげつ', {readings: ["
        + "{readingIndex: 0, text: 'いっかげつ', rubyText: '1[いっ]ケ[か]月[げつ]'}]});"
    )
    result = page.run(
        GATE_VIEW
        + r"""
        const ruby = () => [...frontWord().querySelectorAll('ruby')].map(r => [r.firstChild.textContent, r.querySelector('rt').textContent]);
        const plain = () => frontWord().textContent;
        await startPlay(EPISODE); await __tick(20); await space();
        const out = {big: ruby(), text: plain(), kana: PudgeJitenWords.kana('1[いっ]カ[か]月[げつ]'),
                     tea: PudgeJitenWords.kana('お茶[ちゃ]')};
        await gradeKey(3); await space(); await __tick(20); await space();
        out.other = ruby();
        return out;
        """,
        before=before,
    )
    assert result.value["big"] == [["1", "いっ"], ["月", "げつ"]]
    assert "[" not in result.value["text"] and "カ" in result.value["text"]
    assert (result.value["kana"], result.value["tea"]) == ("いっかげつ", "おちゃ")
    assert result.value["other"] == [["1", "いっ"], ["ケ", "か"], ["月", "げつ"]]
