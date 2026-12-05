"""Word lists: the checked words can be added with one grade for all (or none), from one line of
controls (Show more, deck, grade, Add). "Check with Jiten" is gone: the check runs by itself."""

from __future__ import annotations


BULK = """
const box = document.createElement('div'); document.body.appendChild(box);
const words = [
  {word_id: 5, reading_index: 0, spelling: '栗鼠', reading: 'りす', meaning: 'squirrel', count: 79},
  {word_id: 6, reading_index: 0, spelling: '毒蛾', reading: 'どくが', meaning: 'tussock moth', count: 61},
  {word_id: 7, reading_index: 0, spelling: '烏', reading: 'カラス', meaning: 'crow', count: 54},
];
box.innerHTML = `<div>${PudgeWordLists.rowsHtml(words, {checked: false, backend: 'jiten'})}</div>`
  + PudgeWordLists.addControlsHtml([{id: 9, name: 'mining'}], '9', {backend: 'jiten', before: '<button type="button" data-more>Show more</button>'});
const calls = [];
__api.study_action = async payload => { calls.push(payload); return {ok: true}; };
__api.set_study_deck_preference = async () => ({ok: true});
let added = null;
PudgeWordLists.bindAdd(box, () => words, 'jiten', done => { added = done.map(word => word.word_id); });
const row = box.querySelector('.word-list-add-row');
const inline = [...row.children].map(el => el.dataset.more !== undefined ? 'more' : el.dataset.wordListDeck !== undefined ? 'deck'
  : el.dataset.wordListBulkGrade !== undefined ? 'grade' : el.dataset.wordListAdd !== undefined ? 'add' : el.tagName);
box.querySelectorAll('[data-word-list-item]')[0].checked = true;
box.querySelectorAll('[data-word-list-item]')[2].checked = true;
box.querySelector('[data-word-list-bulk-grade]').value = 'easy';
box.querySelector('[data-word-list-add]').click();
await __tick(30);
return {inline, calls: calls.map(call => [call.action, call.word_id, call.grade || '', call.deck_id]), added};
"""


def test_checked_words_can_be_added_with_one_grade_from_one_line_of_controls(page) -> None:
    result = page.run(BULK).value
    assert result["inline"] == ["more", "deck", "grade", "add"]
    assert result["calls"] == [["review", 5, "easy", "9"], ["review", 7, "easy", "9"]]
    assert result["added"] == [5, 7]
