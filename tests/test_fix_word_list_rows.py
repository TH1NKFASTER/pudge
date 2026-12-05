"""Word lists (Statistics "Met often, not in deck", an episode's new words): one tidy row per
word, the meaning blurred until the pointer is on it, a grade button that adds the word to the
chosen deck and grades it at once, and names Jiten spells out ("female name") hidden as names."""

from __future__ import annotations

from pudge.word_lexicon import is_proper_name

SCENARIO = """
const box = document.createElement('div'); document.body.appendChild(box);
const words = [
  {word_id: 5, reading_index: 0, spelling: '二階堂', reading: 'にかいどう', meaning: 'Nikaidou', count: 127},
  {word_id: 6, reading_index: 0, spelling: 'くっ', reading: 'くっ', meaning: 'tch', count: 84},
];
box.innerHTML = `<div>${PudgeWordLists.rowsHtml(words, {checked: false, backend: 'jiten'})}</div>`
  + PudgeWordLists.addControlsHtml([{id: 9, name: 'mining'}], '9');
const calls = [];
__api.study_action = async payload => { calls.push(payload); return {ok: true}; };
__api.set_study_deck_preference = async () => ({ok: true});
let added = null;
PudgeWordLists.bindAdd(box, () => words, 'jiten', done => { added = done.map(word => word.word_id); });
const rows = [...box.querySelectorAll('.word-list-row')];
const parts = [...rows[0].children].map(el => el.tagName === 'INPUT' ? 'box' : el.className);
const readings = rows.map(row => row.querySelector('.word-list-reading')?.textContent || '');
const checkedBefore = rows[1].querySelector('input').checked;
rows[1].querySelector('[data-word-list-grade="good"]').click();
await __tick(20);
return {parts, readings, calls, added, checkedAfter: rows[1].querySelector('input').checked, checkedBefore};
"""


def test_one_row_per_word_with_a_blurred_meaning_and_grade_buttons(page) -> None:
    result = page.run(SCENARIO).value
    assert result["parts"] == [
        "box",
        "word-list-count",
        "word-list-word",
        "word-list-meaning",
        "word-list-grades",
    ]
    # The reading only when it differs from how the word is written.
    assert result["readings"] == ["にかいどう", ""]
    call = result["calls"][0]
    assert (call["action"], call["word_id"], call["grade"], call["deck_id"], call["backend"]) == (
        "review",
        6,
        "good",
        "9",
        "jiten",
    )
    assert result["added"] == [6]
    assert result["checkedAfter"] == result["checkedBefore"]


def test_names_jiten_spells_out_are_names() -> None:
    assert is_proper_name(["family or surname", "place name"])
    assert is_proper_name(["female name"]) and is_proper_name(["male name"]) and is_proper_name(["name-fem"])
    assert not is_proper_name(["noun"]) and not is_proper_name(["interjection (kandoushi)"])
