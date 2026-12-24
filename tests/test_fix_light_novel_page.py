"""Light novels in the window's page: search hits in the order of the text, a player that does
not do what was asked, pairing an audiobook from the shelf. Invented text only."""

from __future__ import annotations

from t71g18_support import NO_LN_GATE, READER_VIEW, paired_ln

FIND_BOOK = r"""
const word = (start, end, surface, reading) => ({start, end, surface, reading, wordId: start + 1, readingIndex: 0});
__api.light_novel_open = async id => ({id, title: 'Novel', current_chapter: 0, current_offset: 0, chapters: [{chapter_index: 0, title: 'One'}]});
__api.light_novel_chapter = async (id, index) => ({book_id: id, chapter_index: index, text: '猫とねこと猫。\n犬と猫。', paragraphs: ['猫とねこと猫。', '犬と猫。'],
  vocabulary: [], tokens: [[word(0, 1, '猫', 'ねこ'), word(2, 4, 'ねこ', 'ねこ'), word(5, 6, '猫', 'ねこ')], [word(0, 1, '犬', 'いぬ'), word(2, 3, '猫', 'ねこ')]]});
"""


def test_words_found_by_their_reading_stand_in_the_order_of_the_text(page) -> None:
    result = page.run(
        r"""
        await __settle(openLightNovel(6)); await __tick(500);
        openLnFind(); $('lnFindInput').value = 'ねこ'; updateLnFindResults();
        const at = () => { const node = document.querySelector('#lnReader .ln-find-active'); return [node.textContent, node.dataset.lnToken]; };
        const seen = [at()];
        for (let step = 0; step < 3; step++) { moveLnFind(1); seen.push(at()); }
        return {seen, count: $('lnFindCount').textContent};
        """,
        before=FIND_BOOK,
        state=NO_LN_GATE,
    )
    assert result.value["seen"] == [["猫", "0:0"], ["ねこ", "0:1"], ["猫", "0:2"], ["猫", "1:1"]]
    assert result.value["count"] == "4/4"


def test_a_player_that_stays_paused_is_not_asked_without_end(page) -> None:
    """Paused again at once (the iPhone took over): the reader asked for its state every 15 ms
    until the next press, and showed Pause for a player that was paused."""
    result = page.run(
        READER_VIEW
        + r"""
        await __settle(openLightNovel(6)); await __tick(500);
        __api.audiobook_set_paused = async () => ({ok: true});       // taken, but nothing changes
        window.__state = {...window.__state, playing: false, paused: true, player_running: true};
        await __tick(1500);
        await __click('#lnPairedAudio');
        await __tick(20000);
        const asked = () => __apiCalls.filter(c => c.name === 'light_novel_paired_state').length;
        const before = asked(); await __tick(3500);
        return {perSecond: (asked() - before) / 3.5, label: transport().label, expected: PudgeI18n.t('ui.resume')};
        """,
        before=paired_ln(True),
        state=NO_LN_GATE,
    )
    assert result.value["perSecond"] <= 4  # the ordinary poll of a paused player
    assert result.value["label"] == result.value["expected"]


# Novel 9 in Planning, paired and unpaired with audiobook 77.
SHELF = r"""
window.__linked = LINKED;
const NOVEL = {id: 9, title: 'Novel 1', volume: 1, character_count: 1000, anilist_id: 5, anilist_status: 'PLANNING'};
const audio = () => window.__linked ? {paired_audio: {audiobook_id: 77, book: {id: 77}}, irodori_tts: {paired_kind: 'ordinary'}} : {};
__api.light_novel_state = async () => ({version: 1, settings: {}, books: [{...NOVEL, ...audio()}]});
__api.light_novel_audiobook_candidates = async () => [{id: 77, title: 'Novel 1 audiobook', signals: ['title']}];
__api.light_novel_link_audiobook = async () => { window.__linked = true; return {ok: true}; };
__api.light_novel_unlink_audiobook = async () => { window.__linked = false; return {ok: true}; };
__api.light_novel_open = async id => ({...NOVEL, id, current_chapter: 0, current_offset: 0, chapters: [{chapter_index: 0, title: 'One'}], ...audio()});
__api.light_novel_chapter = async (id, index) => ({book_id: id, chapter_index: index, text: '猫。', paragraphs: ['猫。'], vocabulary: [], tokens: [[]]});
"""


SHELF_VIEW = r"""
const badge = () => !!document.querySelector('#lightNovelsContent [data-ln-book="9"] .ln-paired-audio-badge');
const menu = async action => {
  await __fire('#lightNovelsContent [data-ln-book="9"]', 'contextmenu', {clientX: 20, clientY: 20}, 'MouseEvent');
  await __click(`#contextMenu [data-ln-context-action=${action}]`); await __tick(100);
};
"""


def test_pairing_from_the_shelf_does_not_start_the_novel_on_anilist(page) -> None:
    result = page.run(
        SHELF_VIEW
        + """
        setPage('lightnovels'); await __tick(100);
        await menu('pair-audiobook');
        await __click('#lnAudioLinkResults [data-ln-link-audio="77"]'); await __tick(200);
        const paired = badge();
        await menu('unpair-audiobook'); await __tick(200);
        return {paired, unpaired: badge()};
        """,
        before=SHELF.replace("LINKED", "false"),
        state=NO_LN_GATE,
    )
    assert result.value == {"paired": True, "unpaired": False}
    assert result.calls_of("light_novel_link_audiobook") == [[9, 77]]
    assert result.calls_of("light_novel_open") == []  # opening it is what sets Reading


def test_pairing_the_novel_that_is_open_shows_its_audiobook(page) -> None:
    result = page.run(
        """
        await __settle(openLightNovel(9)); await __tick(300);
        const before = __visible('#lnPairedTray');
        await showLnAudiobookLink(ui.lnBook); await __tick(100);
        await __click('#lnAudioLinkResults [data-ln-link-audio="77"]'); await __tick(300);
        return {before, after: __visible('#lnPairedTray')};
        """,
        before=SHELF.replace("LINKED", "false"),
        state=NO_LN_GATE,
    )
    assert result.value == {"before": False, "after": True}


def test_grading_a_word_while_the_colours_load_keeps_the_other_words_colours(page) -> None:
    """The states asked for before the grade were dropped with the answer: every other word of the
    page stayed in the colour of its last parse."""
    result = page.run(
        """
        const row = (wordId, state) => ({ok: true, wordId, readingIndex: 0, states: [state], normalizedState: state, studyDeckIds: [1]});
        let hold = null, asked = 0;
        __api.study_provider_capabilities = async () => ({account_key: 'me'});
        __api.study_states = async payload => {
          asked += 1;
          if (asked === 1) await new Promise(resolve => { hold = resolve; });
          return {ok: true, account_scope: 'me', states: payload.words.map(([id]) => row(id, 'mature'))};
        };
        const study = PudgeReadingTools.study, box = document.createElement('div');
        document.body.append(box);
        const word = (start, end, wordId) => ({start, end, wordId, readingIndex: 0});
        box.innerHTML = study.renderParsedText({paragraphs: ['猫と犬'], tokens: [[word(0, 1, 1), word(2, 3, 2)]],
          vocabulary: [1, 2].map(wordId => ({wordId, readingIndex: 0, states: ['new']}))}, {backend: 'jiten'});
        await __tick(200);
        const [cat, dog] = box.querySelectorAll('[data-pudge-study-token]');
        const before = dog.className;
        await study.openElement(cat); await __tick(50);
        document.querySelector('#pudgeStudyCard [data-pudge-study-review]:not([aria-disabled=true])').click();
        await __tick(50);
        hold(); await __tick(500);
        return {before, after: dog.className, asked};
        """,
        state=NO_LN_GATE,
    )
    assert "state-new" in result.value["before"] and "state-mature" in result.value["after"]
