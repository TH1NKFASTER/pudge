"""New words in no deck that are frequent have a colour of their own in the Mac's readers, up to a
frequency rank (Reader appearance in a novel; "Off" as before)."""

from __future__ import annotations

from pathlib import Path

import pytest

from css_support import css_rules
from pudge.config import AppConfig
from pudge.light_novels import LightNovelService
from pudge.word_states import POPULAR_WORD_COLOR, POPULAR_WORD_RANK


def _service(tmp_path: Path) -> LightNovelService:
    config = AppConfig()
    config.library.root_dir = tmp_path / "library"
    config.library.database_path = tmp_path / "pudge.sqlite3"
    config.paths.cache_dir = tmp_path / "cache"
    config.library.root_dir.mkdir(parents=True)
    config.paths.cache_dir.mkdir(parents=True)
    return LightNovelService(config)


def test_the_limit_and_the_colour_are_settings(tmp_path: Path) -> None:
    service = _service(tmp_path)
    payload = service.settings_payload()
    assert (payload["popular_word_rank"], payload["word_color_popular"]) == (30_000, "#fde047")
    assert (POPULAR_WORD_RANK, POPULAR_WORD_COLOR) == (30_000, "#fde047")
    service.save_settings({"popular_word_rank": 5000, "word_color_popular": "#ABCDEF"})
    again = LightNovelService(service.config).settings_payload()
    assert (again["popular_word_rank"], again["word_color_popular"]) == (5000, "#abcdef")
    # Saving something else keeps both; what is no number or colour changes nothing; 0 is off.
    saved = service.save_settings({"reader_font_size": 20})
    assert (saved["popular_word_rank"], saved["word_color_popular"]) == (5000, "#abcdef")
    for junk in ("", None, "many", float("nan"), float("inf")):
        saved = service.save_settings({"popular_word_rank": junk, "word_color_popular": "red"})
        assert (saved["popular_word_rank"], saved["word_color_popular"]) == (5000, "#abcdef")
    assert service.save_settings({"popular_word_rank": 0})["popular_word_rank"] == 0
    assert LightNovelService(service.config).settings().popular_word_rank == 0


CARDS = r"""
const card = (id, rank, decks, states = ['new']) => ({wordId: id, readingIndex: 0, spelling: '語', reading: 'ご',
  frequencyRank: rank, states, studyDeckIds: decks, normalizedState: states[0] === 'new' && decks?.length === 0 ? 'not_in_deck' : states[0]});
const vocabulary = [card(1, 30000, []), card(2, 30001, []), card(3, 50, [7]), card(4, null, []), card(5, 50, [], ['mature']), card(6, 50, null)];
const text = '一二三四五六';
const tokens = [vocabulary.map((item, index) => ({start: index, end: index + 1, wordId: item.wordId, readingIndex: 0}))];
"""


def test_only_a_frequent_new_word_in_no_deck_takes_the_colour(page) -> None:
    result = page.run(
        CARDS
        + r"""
        const study = PudgeReadingTools.study, box = document.createElement('div'); document.body.appendChild(box);
        const popular = settings => { box.innerHTML = study.renderParsedText({paragraphs: [text], tokens, vocabulary, settings}, {backend: 'jiten'});
          return [...box.querySelectorAll('.pudge-popular-word')].map(node => node.textContent); };
        return [popular({popular_word_rank: 30000, word_color_popular: '#010203'}),
                document.documentElement.style.getPropertyValue('--pudge-study-popular'),
                popular({popular_word_rank: 100000}), popular({}), popular({popular_word_rank: 0})];
        """
    )
    # A text kept with older settings (no limit in them) changes nothing.
    assert result.value == [["一"], "#010203", ["一", "二"], ["一", "二"], []]
    # The class only swaps the colour "not in deck" stands for: underlines, colours and the word
    # card's badge all take it from there.
    assert css_rules("reading_tools.css").get(".pudge-popular-word", "--pudge-study-not_in_deck") == (
        "var(--pudge-study-popular,#fde047)"
    )


def test_a_word_added_to_a_deck_loses_the_colour_at_once(page) -> None:
    result = page.run(
        CARDS
        + r"""
        const study = PudgeReadingTools.study, box = document.createElement('div'); document.body.appendChild(box);
        study.applyAppearance({popular_word_rank: 30000});
        box.innerHTML = study.renderParsedText({paragraphs: [text], tokens, vocabulary}, {backend: 'jiten'});
        const node = box.querySelector('[data-pudge-study-token]'), before = [...node.classList];
        __api.study_states = async () => ({ok: true, account_scope: 'me',
          states: [{ok: true, provider: 'jiten', wordId: 1, readingIndex: 0, states: ['new'], studyDeckIds: [7], normalizedState: 'new'}]});
        __api.study_provider_capabilities = async () => ({account_key: 'me'});
        study.queueLiveStateHydration({tokens, vocabulary}, 'jiten');
        await __tick(200);
        return [before, [...node.classList]];
        """
    )
    assert result.value == [
        ["pudge-study-word", "state-not_in_deck", "pudge-popular-word"],
        ["pudge-study-word", "state-new"],
    ]


CHAPTER = (
    "const {vocabulary, tokens, text} = (() => {"
    + CARDS
    + "return {vocabulary, tokens, text}; })();"
    + r"""
window.STATES = [];
__api.light_novel_open = async id => ({id, title: 'Novel', current_chapter: 0, current_offset: 0, chapters: [{chapter_index: 0, title: 'One'}]});
__api.light_novel_chapter = async (id, index) => ({book_id: id, chapter_index: index, paragraphs: [text], tokens, vocabulary,
  settings: {jiten_configured: true, study_backend: 'jiten'}});
__api.study_states = async () => ({ok: true, account_scope: 'me', states: window.STATES});
__api.study_provider_capabilities = async () => ({account_key: 'me'});
"""
)
READER = {
    "version": 1,
    "settings": {"jiten_configured": True, "popular_word_rank": 30_000, "word_color_popular": "#fde047"},
    "books": [{"id": 6, "title": "Novel"}],
}
WORDS = r"""
await __settle(openLightNovel(6)); await __tick(300);
const popular = () => [...document.querySelectorAll('#lnReader .pudge-popular-word')].map(node => node.textContent);
"""


def test_the_novel_reader_marks_them_and_follows_the_setting(page) -> None:
    result = page.run(
        WORDS
        + r"""
        const first = popular();
        populateLnReaderAppearance(ui.lnState.settings);
        await __input('#lnrPopularRank', '100000');
        const wider = popular();
        await __input('#lnrPopularRank', '0');
        const off = popular();
        await __input('#lnrWordPopular', '#0a0b0c');
        const colour = document.documentElement.style.getPropertyValue('--pudge-study-popular');
        await __tick(400);
        const saved = __apiCalls.filter(call => call.name === 'light_novel_save_settings').map(call => call.args[0]).at(-1);
        return [first, wider, off, colour, saved.popular_word_rank, saved.word_color_popular];
        """,
        before=CHAPTER,
        api={"light_novel_state": READER},
    )
    assert result.value == [["一"], ["一", "二"], [], "#0a0b0c", 0, "#0a0b0c"]


def test_fresh_states_move_the_colour_in_the_novel_reader(page) -> None:
    result = page.run(
        WORDS
        + r"""
        const classes = index => [...document.querySelectorAll('#lnReader [data-ln-token]')][index].className.split(/\s+/).sort();
        const before = [classes(0), classes(2)];
        const row = (id, states, decks) => ({ok: true, provider: 'jiten', wordId: id, readingIndex: 0, states, studyDeckIds: decks,
          normalizedState: states[0] === 'new' && !decks.length ? 'not_in_deck' : states[0], rawStateLabel: 'x'});
        window.dispatchEvent(new CustomEvent('pudge-study-pairs-updated', {detail: {backend: 'jiten',
          rows: [row(1, ['young'], [7]), row(3, ['new'], []), {ok: false, wordId: 2, readingIndex: 0, states: ['mature']}]}}));
        const after = [classes(0), classes(1), classes(2)];
        renderLnChapterPayload(ui.lnChapter);
        return [before, after, [classes(0), classes(1), classes(2)], ui.lnTokenMap.get('0:0').card.rawStateLabel];
        """,
        before=CHAPTER,
        api={"light_novel_state": READER},
    )
    before, after, rendered, label = result.value
    assert before == [
        ["ln-study-mark-enabled", "ln-word", "pudge-popular-word", "state-not_in_deck"],
        ["ln-study-mark-enabled", "ln-word", "state-new"],
    ]
    assert after == [
        ["ln-study-mark-enabled", "ln-word", "state-young"],
        ["ln-study-mark-enabled", "ln-word", "state-not_in_deck"],
        ["ln-study-mark-enabled", "ln-word", "pudge-popular-word", "state-not_in_deck"],
    ]
    assert rendered == after and label == "x"


@pytest.mark.parametrize(
    ("lang", "labels"),
    [
        ("en", ["Popular, not in deck", "Popular: frequency up to", "Off", "30,000", "12,345"]),
        ("ru", ["Частые, нет в колоде", "Частые: частотность до", "Выключено", "30\u00a0000", "12\u00a0345"]),
    ],
)
def test_the_settings_offer_a_colour_and_a_limit(page, lang, labels) -> None:
    result = page.run(
        r"""
        populateLnReaderAppearance({...ui.lnState.settings, popular_word_rank: 12345});
        const select = $('lnrPopularRank'), text = value => [...select.options].find(option => option.value === value)?.textContent;
        const shown = select.value;
        populateLnReaderAppearance({jiten_configured: true});
        return [[$('lnrWordPopularName').textContent, document.querySelector('label[for="lnrPopularRank"]').textContent, text('0'), text('30000'), text('12345')],
                shown, select.value, $('lnrWordPopular').value];
        """,
        lang=lang,
        api={"light_novel_state": READER},
    )
    assert result.value == [labels, "12345", "30000", "#fde047"]
