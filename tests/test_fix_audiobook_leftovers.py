"""An audiobook stopped while mpv did not answer a speed change started again by itself, and a linked
light novel whose alignment lay in the cache under an older name (its EPUB read again with one more
front page) was aligned a second time."""

from __future__ import annotations

import json
from pathlib import Path

from pudge import audiobooks
from pudge.reading_audio_alignment import normalize_reading_text
from test_fix_audiobook_alignment_heavy_work import _quiet_alignment
from test_v0730_audio_transport_regressions import _live_book
from test_v224_alignment_vn_generation import _paired_audio, _wait_until


def test_a_book_stopped_during_an_unanswered_speed_change_stays_stopped(tmp_path: Path, monkeypatch) -> None:
    service, book_id, _process, _ipc_path, _live = _live_book(tmp_path, monkeypatch)
    played = []
    monkeypatch.setattr(service, "play", lambda *args, **kwargs: played.append((args, kwargs)))

    def no_answer(_path, payload):
        if payload[:2] == ["set_property", "speed"]:
            with service._lock:  # Stop, from another thread
                service._players.pop(book_id, None)
                service._ipc_paths.pop(book_id, None)
        return None

    monkeypatch.setattr(service, "_ipc_command", no_answer)
    monkeypatch.setattr(service, "is_playing", lambda _book: True)  # the answer it had before
    assert service.set_speed(book_id, 1.25)["speed"] == 1.25
    assert played == []


def test_a_player_that_never_answers_is_started_again_at_the_new_speed(tmp_path: Path, monkeypatch) -> None:
    service, book_id, _process, _ipc_path, _live = _live_book(tmp_path, monkeypatch)
    played = []
    monkeypatch.setattr(service, "play", lambda *args, **kwargs: played.append(kwargs["speed"]))
    monkeypatch.setattr(service, "_ipc_command", lambda _path, _payload: None)
    service.set_speed(book_id, 1.25)
    assert played == [1.25]


def _older_alignment(
    audio, ln_id: int, audio_id: int, revision: str = audiobooks._READING_AUDIO_ALIGNMENT_REVISION
) -> Path:
    with audio.db.connect() as conn:
        rows = conn.execute(
            "SELECT chapter_index,text FROM ln_chapters WHERE book_id=? ORDER BY chapter_index", (ln_id,)
        ).fetchall()
        text = str(rows[-1]["text"])
        for index in (1, 2):  # a book of a few chapters
            conn.execute(
                "INSERT INTO ln_chapters(book_id,chapter_index,title,text,text_hash) VALUES(?,?,?,?,?)",
                (ln_id, len(rows) + index - 1, f"第{index}話", text * (index + 1), f"h{index}"),
            )
        lengths = [
            (int(row["chapter_index"]), len(normalize_reading_text(row["text"])))
            for row in conn.execute("SELECT chapter_index,text FROM ln_chapters WHERE book_id=?", (ln_id,))
        ]
    chapters = [
        {
            "chapter_index": index,
            "title": "",
            "normalized_length": length,
            "start": 10.0 * index,
            "end": 10.0 * index + 9,
            "confidence": 0.9,
            "anchors": [{"offset": 0, "time": 10.0 * index}, {"offset": length, "time": 10.0 * index + 9}],
        }
        for index, length in lengths
    ]
    path = audio.cache_dir / "reading-audio-alignment" / "older-name.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    value = {
        "schema": "reading-audio-v3",
        "confidence": 0.9,
        "chapters": chapters,
        "processing": {"transcript_fingerprint": "transcript", "alignment_algorithm_revision": revision},
    }
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def test_an_alignment_under_an_older_name_is_taken_over(tmp_path: Path, monkeypatch) -> None:
    audio, ln_id, audio_id = _paired_audio(tmp_path)
    made = []

    def fake_align(*_args, **_kwargs):
        made.append(1)
        return {"schema": "reading-audio-v3", "chapters": [], "confidence": 0.9, "anchor_count": 0}

    _quiet_alignment(audio, monkeypatch, fake_align)
    monkeypatch.setattr(audio, "_transcript_fingerprint", lambda _audio_id, **_kwargs: "transcript")
    _older_alignment(audio, ln_id, audio_id)
    output = audio._alignment_path(ln_id, audio_id)
    audio.prepare_alignment(ln_id)
    _wait_until(lambda: audio.alignment_status(ln_id).get("ready") is True)
    assert made == []
    assert json.loads(output.read_text("utf-8"))["processing"]["migrated_from_fingerprint"] == "older-name"

    audio.prepare_alignment(ln_id, force=True)  # "Align again" makes a new one
    _wait_until(lambda: bool(made) and audio.alignment_status(ln_id).get("ready") is True)
