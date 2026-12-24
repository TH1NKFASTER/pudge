"""The Audiobooks and Light Novels pages stay where they are read when their cards change.

While an audiobook was analysed its list crept up, 3 to 11 px at every poll (1.4 s): each report
of the analysis had other numbers, so all cards were drawn again, and WebKit moved the list when
the drop-downs in them were drawn after its place was set. The pages were measured in WebKit
itself; node has no layout, so these tests give the cards one.
"""

from __future__ import annotations

import json
import time

import pytest

from pudge.audiobooks import AudiobookService
from pudge.database import Database


def _book(book_id: int, **more) -> dict:
    return {
        "id": book_id,
        "title": f"Lanterns {book_id}",
        "series_key": "lanterns",
        "series_title": "Lanterns",
        "volume": book_id,
        "duration": 36000,
        "position": 0,
        "speed": 1,
        "chapters": [{"title": "One", "start": 0}, {"title": "Two", "start": 1800}],
        "current_chapter": {"title": "One"},
        "transcription": {"status": "ready", "ready": True},
        **more,
    }


# Heights as in the window: a card is 250 px, a pixel more until its drop-downs are the page's own;
# a line about the analysis and a row of bookmarks add theirs. The series' list shows 430 px of it.
LAYOUT = r"""
window.__tops = [];
Object.defineProperty(Element.prototype, 'scrollTop', {configurable: true, get() { return this.__top || 0; }, set(value) {
  this.__top = Math.max(0, Math.trunc(value));
  if (this.classList?.contains('audiobook-series-scroll') && this.isConnected) __tops.push(document.querySelectorAll('#audiobooksContent select:not(.pudge-select-native)').length);
}});
const card = node => 250 + (node.querySelector('.audiobook-preparation') ? 48 : 0) + (node.querySelector('.audiobook-bookmarks') ? 40 : 0)
  + (node.querySelector('select:not(.pudge-select-native)') ? 1 : 0);
const above = (node, height) => { let sum = 0; for (let other = node.previousElementSibling; other; other = other.previousElementSibling) sum += height(other) + 10; return sum; };
const tile = node => node.classList.contains('audiobook-series-card') ? 520 : card(node);
Object.defineProperty(Element.prototype, '__rect', {configurable: true, get() {
  const page = document.querySelector('.page-scroll'), list = this.parentNode;
  if (this === page) return {x: 0, y: 60, width: 900, height: 700};
  if (this.classList.contains('audiobook-series-scroll')) return {x: 0, y: this.closest('.audiobook-series-card').getBoundingClientRect().top + 70, width: 880, height: 430};
  if (list?.classList?.contains('audiobook-series-scroll')) return {x: 0, y: list.getBoundingClientRect().top + above(this, card) - list.scrollTop, width: 870, height: card(this)};
  if (list?.classList?.contains('audiobook-list')) return {x: 0, y: 80 + above(this, tile) - page.scrollTop, width: 880, height: tile(this)};
  return {x: 0, y: 0, width: 10, height: 10};
}});
window.__books = BOOKS;
__api.audiobook_state = async () => ({books: JSON.parse(JSON.stringify(__books))});
window.__at = id => document.querySelector(`.audiobook-card[data-audiobook-id="${id}"]`).getBoundingClientRect().top;
"""


def _layout(books: list[dict]) -> str:
    return LAYOUT.replace("BOOKS", json.dumps(books))


@pytest.fixture
def service(tmp_path) -> AudiobookService:
    return AudiobookService(
        Database(tmp_path / "db.sqlite"), ffprobe="ffprobe", mpv="mpv", cache_dir=tmp_path / "cache"
    )


def test_a_running_analysis_draws_no_card_again(page, service, monkeypatch) -> None:
    """What the page is told of it changes with every report; the card shows the percent."""

    def report(seconds: float) -> dict:
        monkeypatch.setattr(time, "time", lambda: 1_800_000_000.0 + seconds)
        done = 9000.0 + 20 * seconds
        service._set_transcription_job(
            2,
            {
                "status": "transcribing",
                "ready": False,
                "phase": "transcribing",
                "file": 1,
                "file_count": 2,
                "chunk": 30 + int(seconds // 4),
                "chunk_count": 94,
                "chunk_progress_percent": int(seconds * 25) % 100,
                "progress_percent": done / 360,
                "processed_audio_seconds": done,
                "remaining_audio_seconds": 36000 - done,
                "total_duration": 36000.0,
                "mlx_memory": {"peak_bytes": int(1e9 + seconds)},
                "started_at": 1_799_999_000.0,
            },
        )
        return service.transcription_status(2)

    reports = [report(1.4 * step) for step in range(1, 8)]
    monkeypatch.undo()
    assert len({json.dumps({**item, "progress_percent": 0}) for item in reports}) == len(reports)
    queued = {"status": "queued", "ready": False, "background": True, "elapsed_seconds": 5}
    books = [_book(1), _book(2, transcription=reports[0]), _book(3, transcription=queued), _book(4)]
    result = page.run(
        r"""
        setPage('audiobooks'); await __tick(2000);
        const cards = [...document.querySelectorAll('.audiobook-card')], lines = [];
        const line = id => document.querySelector(`.audiobook-card[data-audiobook-id="${id}"] .audiobook-preparation`)?.innerText ?? null;
        for (const [step, report] of REPORTS.entries()) {
          __books[1].transcription = report;
          Object.assign(__books[2].transcription, {elapsed_seconds: 5 + step, queue_position: 7 - step, queue_size: 7});
          await __tick(1500); lines.push([line(2), line(3)]);
        }
        // It ends, and the next one begins: a line goes, another changes. No card is drawn for that either.
        __books[1].transcription = {status: 'ready', ready: true};
        __books[2].transcription = {...REPORTS[0], progress_percent: 1};
        __books[3].transcription = {status: 'queued', ready: false, elapsed_seconds: 0, queue_position: 1, queue_size: 1};
        await __tick(1500);
        const now = [...document.querySelectorAll('.audiobook-card')];
        return {lines, end: [1, 2, 3, 4].map(line), same: now.length === cards.length && now.every((card, index) => card === cards[index]),
                order: [...document.querySelector('.audiobook-card[data-audiobook-id="4"]').children].map(node => node.className.split(' ')[0])};
        """.replace("REPORTS", json.dumps(reports)),
        before=_layout(books),
        api={"sidebar_audio_state": {"books": []}},
    )
    value = result.value
    shown = [line[0].split("\n")[-1].strip() for line in value["lines"]]
    assert shown == [f"{round(item['progress_percent'])}%" for item in reports]
    assert "7 of 7" in value["lines"][0][1] and "1 of 7" in value["lines"][-1][1]
    assert value["same"] is True
    assert value["end"][:2] == [None, None] and "1%" in value["end"][2] and "1 of 1" in value["end"][3]
    # The new line stands where a drawn card has it: under the title, above the buttons.
    order = value["order"]
    assert order.index("audiobook-main") + 1 == order.index("audiobook-preparation")
    assert order.index("audiobook-preparation") < order.index("audiobook-controls")


def test_cards_drawn_again_leave_the_lists_where_they_were(page) -> None:
    books = [_book(number) for number in range(1, 14)]
    books += [_book(number, series_key="", title=f"Harbour {number}") for number in range(14, 20)]
    result = page.run(
        r"""
        setPage('audiobooks'); await __tick(2000);
        const list = () => document.querySelector('.audiobook-series-scroll'), scroll = document.querySelector('.page-scroll');
        list().scrollTop = 1100; const inList = __at(5), first = document.querySelector('.audiobook-card');
        __books[0].finished = true;  // any change of a card draws them all
        __tops.length = 0; await PudgeMedia.loadAudio(); await __tick(50);
        const redrawn = document.querySelector('.audiobook-card') !== first;
        const plain = {moved: __at(5) - inList, top: list().scrollTop, native: Math.max(...__tops)};
        // Two books above get a row of bookmarks: the one that is read stays where it is on the screen.
        __books[0].bookmarks = __books[1].bookmarks = [{id: 1, position: 5, title: 'Here'}];
        await PudgeMedia.loadAudio(); await __tick(50);
        const taller = {moved: __at(5) - inList, top: list().scrollTop};
        // The page below the series, and the very top of both.
        scroll.scrollTop = 900; const onPage = __at(15); __books[13].bookmarks = [{id: 2, position: 5, title: 'Here'}];
        await PudgeMedia.loadAudio(); await __tick(50);
        const below = {moved: __at(15) - onPage, top: scroll.scrollTop, list: list().scrollTop};
        scroll.scrollTop = 0; list().scrollTop = 0; __books[2].finished = true;
        await PudgeMedia.loadAudio(); await __tick(50);
        // A book read at the top goes away: the list keeps its number.
        list().scrollTop = 1100; __books.splice(4, 1); await PudgeMedia.loadAudio(); await __tick(50);
        return {redrawn, plain, taller, below, start: [scroll.scrollTop], gone: list().scrollTop > 0};
        """,
        before=_layout(books),
        api={"sidebar_audio_state": {"books": []}},
    )
    value = result.value
    assert value["redrawn"] is True
    # The place is set once the drop-downs are drawn: a card is a pixel lower with them.
    assert value["plain"] == {"moved": 0, "top": 1100, "native": 0}
    assert value["taller"] == {"moved": 0, "top": 1180}
    assert value["below"] == {"moved": 0, "top": 940, "list": 1180}
    assert value["start"] == [0] and value["gone"] is True


def test_the_note_about_another_device_stays_while_the_line_follows_the_place(page) -> None:
    conflict = {"conflicts": [{"checkpointId": "c"}], "revision": 3}
    choice = {"checkpoint_id": "c", "device_name": "iPad", "position": 700, "revision": 3}
    books = [
        _book(1, iphone_progress=conflict, iphone_positions=[choice], sleep_timer_seconds=600),
        _book(2, transcription={"status": "queued", "ready": False, "elapsed_seconds": 1}),
    ]
    result = page.run(
        r"""
        setPage('audiobooks'); await __tick(2000);
        const card = document.querySelector('.audiobook-card[data-audiobook-id="1"]'), line = () => __text('[data-audio-live-summary="1"]');
        const before = line();
        // Counted down and synced by the phone: nothing of it is on the card.
        Object.assign(__books[0], {sleep_timer_seconds: 590, current_chapter: {title: 'Two'}, iphone_progress: {...__books[0].iphone_progress, revision: 4}});
        await __tick(5500);
        const kept = document.querySelector('.audiobook-card[data-audiobook-id="1"]') === card, after = line();
        __books[0].position = 1900; await __tick(5500);
        return {before, after, kept, play: __text('.audiobook-card[data-audiobook-id="1"] .audiobook-controls button'), last: line()};
        """,
        before=_layout(books),
        api={"sidebar_audio_state": {"books": []}},
    )
    value = result.value
    assert "One" in value["before"] and "iPad" in value["before"]
    assert value["kept"] is True and "Two" in value["after"] and "iPad" in value["after"]
    # Begun meanwhile: the button says so.
    assert value["play"] == "Resume" and value["last"].startswith("31:40 / ")


NOVELS = [
    {
        "id": 10 * series + volume,
        "title": f"Tower {series} {volume}",
        "volume": volume,
        "series_key": f"tower-{series}",
        "series_title": f"Tower {series}",
        "finished": volume == 1,
    }
    for series in range(1, 7)
    for volume in range(1, 5)
]


def test_the_light_novels_stay_where_they_were(page) -> None:
    """Each series lists its volumes in a list of its own: a volume scrolled out of that list is no
    landmark of the page, and the lists have no height before they are measured."""
    result = page.run(
        r"""
        setPage('lightnovels', true); await __tick(500);
        const scroll = document.querySelector('.page-scroll'), series = () => document.querySelector('[data-ln-series-key="tower-3"]');
        scroll.scrollTop = 700; const at = series().getBoundingClientRect().top, first = series();
        const seen = [];
        // Volumes looked through in the series above: its list goes back to the one being read.
        document.querySelector('[data-ln-series-key="tower-2"] [data-series-scroll]').scrollTop = 0;
        for (let step = 0; step < 3; step++) { renderLightNovels(); seen.push(series().getBoundingClientRect().top - at); await __tick(100); seen.push(series().getBoundingClientRect().top - at); }
        return {at, seen, redrawn: series() !== first, top: scroll.scrollTop};
        """,
        before=r"""
        const books = node => parseFloat(node.style.height) || 150;  // the list of a series, until it is measured
        const group = node => 90 + books(node.querySelector('[data-series-scroll]'));
        const above = (node, height, gap) => { let sum = 0; for (let other = node.previousElementSibling; other; other = other.previousElementSibling) sum += height(other) + gap; return sum; };
        Object.defineProperty(Element.prototype, '__rect', {configurable: true, get() {
          const page = document.querySelector('.page-scroll'), list = this.closest?.('[data-series-scroll]'), owner = this.closest?.('.ln-series-group');
          if (this === page) return {x: 0, y: 60, width: 900, height: 700};
          if (this === owner) return {x: 0, y: 80 + above(this, group, 12) - page.scrollTop, width: 440, height: group(this)};
          if (this === list) return {x: 0, y: owner.getBoundingClientRect().top + 80, width: 430, height: books(this)};
          if (list && this.dataset.lnBook) return {x: 0, y: list.getBoundingClientRect().top + above(this, () => 96, 7) - list.scrollTop, width: 420, height: 96};
          return {x: 0, y: 0, width: 10, height: 10};
        }});
        """,
        api={"light_novel_state": {"version": 1, "settings": {}, "books": NOVELS}},
    )
    value = result.value
    assert value["redrawn"] is True and value["at"] < 60  # its tile is cut by the top of the page
    assert value["seen"] == [0] * 6 and value["top"] == 700
