"""The Mac's audiobook chapters show where the listening is, as on the iPhone.

Listened chapters are green with a check, the place's chapter is filled with the accent as
far as it is listened (a bar at its edge; a dot that pulses while the book plays) and the
rest stay plain. A finished book is listened through. While the book plays the buttons follow
the place without the card being drawn again. Invented data only.
"""

from __future__ import annotations

BOOK = r"""
window.__book = {id: 5, title: 'Audio', duration: 600, position: 400, speed: 1, bookmarks: [], playing: true,
  chapters: [{title: 'One', start: 0}, {title: 'Two', start: 300, end: 500}, {title: 'Three', start: 500}]};
__api.audiobook_state = async () => ({books: [{...window.__book}]});
"""

RUN = r"""
setPage('audiobooks'); await __tick(300);
const card = '[data-audiobook-id="5"]';
await __click(`${card} .audiobook-chapters summary`); await __tick(50);
const states = () => [...document.querySelectorAll(`${card} .chapter-list button`)].map(b =>
  [b.textContent, b.dataset.chapterState, b.style.getPropertyValue('--chapter-share')]);
const out = {first: states()};
const drawn = document.querySelector(`${card} .chapter-list button`);
window.__book = {...window.__book, position: 550};
await PudgeMedia.loadAudio(); await __tick(50);
out.moved = states();
out.sameButtons = document.querySelector(`${card} .chapter-list button`) === drawn;
window.__book = {...window.__book, playing: false, finished: true};
await PudgeMedia.loadAudio(); await __tick(50);
out.finished = states();
return out;
"""


def test_chapters_are_filled_by_listening_and_follow_the_place(page) -> None:
    out = page.run(RUN, before=BOOK).value
    assert out["first"] == [
        ["One", "listened", "100.0%"],
        ["Two", "current", "50.0%"],
        ["Three", "ahead", "0.0%"],
    ]
    # Playing: the same buttons follow the place.
    assert out["moved"] == [
        ["One", "listened", "100.0%"],
        ["Two", "listened", "100.0%"],
        ["Three", "current", "50.0%"],
    ]
    assert out["sameButtons"] is True
    assert [state for _title, state, _share in out["finished"]] == ["listened", "listened", "listened"]
