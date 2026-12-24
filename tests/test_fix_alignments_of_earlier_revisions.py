"""After a change of the alignment itself every light novel is aligned again (twenty after pudge-dec24a):
each looked through a hundred alignments of earlier revisions, two minutes of Pudge's own time, and held
its transcript while it waited for its turn (1.3 GB). The old files stayed for good (374 MB)."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

from pudge import audiobooks
from test_fix_audiobook_alignment_heavy_work import _quiet_alignment
from test_fix_audiobook_leftovers import _older_alignment
from test_v224_alignment_vn_generation import _paired_audio, _wait_until


def test_an_alignment_of_an_earlier_revision_is_made_again(tmp_path: Path, monkeypatch) -> None:
    audio, ln_id, audio_id = _paired_audio(tmp_path)
    made, order = [], []

    def fake_align(*_args, **_kwargs):
        made.append(1)
        return {"schema": "reading-audio-v3", "chapters": [], "confidence": 0.9, "anchor_count": 0}

    _quiet_alignment(audio, monkeypatch, fake_align)
    monkeypatch.setattr(audio, "_transcript_fingerprint", lambda _audio_id, **_kwargs: "transcript")
    for name, revision in (("without", ""), ("earlier", "reading-audio-v3-leading-prefix-v22")):
        _older_alignment(audio, ln_id, audio_id, revision).rename(
            audio.cache_dir / "reading-audio-alignment" / f"{name}.json"
        )
    # The transcript (megabytes) is not held while the book waits for the slot behind other work.
    load, slot = audio._load_transcript, audio._alignment_heavy_lease

    def note(what: str) -> None:
        if threading.current_thread().name.startswith("reading-audio-align"):
            order.append(what)

    monkeypatch.setattr(audio, "_load_transcript", lambda *a: note("read") or load(*a))
    monkeypatch.setattr(audio, "_alignment_heavy_lease", lambda *a: note("slot") or slot(*a))
    audio.prepare_alignment(ln_id)
    _wait_until(lambda: audio.alignment_status(ln_id).get("ready") is True)
    assert made == [1]
    assert order[-2:] == ["slot", "read"]


def test_alignments_nobody_reads_any_more_are_removed(tmp_path: Path, monkeypatch) -> None:
    audio, ln_id, audio_id = _paired_audio(tmp_path)
    monkeypatch.setattr(audio, "_transcript_fingerprint", lambda _audio_id, **_kwargs: "transcript")
    folder = audio.cache_dir / "reading-audio-alignment"
    earlier = "reading-audio-v3-leading-prefix-v22"
    in_use = audio._alignment_fingerprint(ln_id, audio_id, revision=earlier)
    month_ago = time.time() - 30 * 86400
    for name, revision, age in (
        (in_use, earlier, month_ago),  # read until the book is aligned again
        (
            "current",
            audiobooks._READING_AUDIO_ALIGNMENT_REVISION,
            month_ago,
        ),  # a link made again takes it over
        ("old", earlier, month_ago),
        ("oldest", "", month_ago),
        ("new", earlier, time.time()),
    ):
        path = _older_alignment(audio, ln_id, audio_id, revision).rename(folder / f"{name}.json")
        path.with_suffix(".report.json").write_text("{}", encoding="utf-8")
        os.utime(path, (age, age))
    assert audio.prune_alignments() == 2
    names = {path.name for path in folder.iterdir()}
    assert names == {
        f"{name}{end}" for name in (in_use, "current", "new") for end in (".json", ".report.json")
    }
    assert audio.prune_alignments() == 0
