"""An upgrade check looks at where the lines are, not only at how sure the runs were.

All 81 prepared episodes of a real library were read against the English tracks of their files
(review of December 2026). Three had minutes of lines on another clock: Shouwa Genroku S2 E8 (the
first five minutes 20-80 s late) and E9 (four minutes, 10-79 s), prepared in October, and
Yojouhan Shinwa Taikei E6 (the cold open 5.2 s early, in a file re-timed for that very release).
The daily check had made right files for E8 and E9 since the alignment learned to, and rejected
them each day: the old ones were on record as surer. Invented data only.
"""

from __future__ import annotations

import json
import random
import time
from pathlib import Path

import pytest

from pudge import subtitle_migrations  # noqa: F401 - loaded before subprocess.Popen is patched
from pudge import pipeline_cache, syncing
from pudge.audiobooks import AudiobookService
from pudge.config import SyncConfig
from pudge.subtitle_formats import parse_srt, write_exact_srt
from pudge.subtitles import agreement, cold_open

KANA = "あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめも"


def _words(count: int, seed: int = 5) -> list[str]:
    rng = random.Random(seed)
    return ["".join(rng.choice(KANA) for _ in range(rng.randint(6, 14))) for _ in range(count)]


def _episode(lines: int = 240, seed: int = 5):
    """Right lines, and a track of another language whose lines start near them."""
    rng = random.Random(seed + 1)
    start, cues, track = 4.0, [], []
    for text in _words(lines, seed):
        start += rng.uniform(2.0, 6.5)
        cues.append((start, start + 1.8, text))
        track.append((start + rng.uniform(-0.15, 0.15), start + 1.9, "line"))
    return cues, track


def _shifted(cues, first: int, last: int, seconds: float):
    return [
        (a + seconds, b + seconds, text) if first <= i < last else (a, b, text)
        for i, (a, b, text) in enumerate(cues)
    ]


def test_the_file_whose_stretch_is_on_the_track_is_the_better_one() -> None:
    right, track = _episode()
    for seconds in (20.0, -5.2, 0.8):
        wrong = _shifted(right, 0, 30, seconds)
        found = agreement.compare(wrong, right, track)
        assert found["verdict"] == "better", (seconds, found)
        assert found["candidate_share"] > 0.9 and found["previous_share"] < 0.5
        assert agreement.compare(right, wrong, track)["verdict"] == "worse"
    # One end to the other on another clock.
    late = _shifted(right, 0, len(right), 7.0)
    assert agreement.compare(late, right, track)["verdict"] == "better"


def test_two_right_files_worded_or_split_in_another_way_are_the_same() -> None:
    right, track = _episode()
    assert agreement.compare(right, right, track)["verdict"] == "same"
    # Speaker names, readings, marks; every third line in two parts; a few words of its own.
    other = []
    for index, (start, end, text) in enumerate(right):
        if index % 3 == 0:
            other.append((start, start + 0.8, text[:5]))
            other.append((start + 0.9, end, text[5:] or "はい"))
        elif index % 7 == 0:
            other.append((start, end, "まったく別の言葉" + text))
        else:
            other.append((start + 0.1, end, f"（名前(なまえ)）{text[:4]}、{text[4:]}…"))
    for first, second in ((right, other), (other, right)):
        found = agreement.compare(first, second, track)
        assert found["verdict"] == "same" and not found["stretches"], found
    # Half of the lines the track does not have: no reason to change a right file.
    assert agreement.compare(right, other, track[::2])["verdict"] == "same"


def test_a_few_lines_or_a_silent_track_decide_nothing() -> None:
    right, track = _episode()
    assert agreement.compare(_shifted(right, 40, 42, 9.0), right, track)["verdict"] == "same"
    # Half of them on the track in one file, half in the other: neither clock is the right one.
    near = _shifted(track, 40, 44, 3.0)
    assert agreement.compare(_shifted(right, 40, 48, 3.0), right, sorted(near))["verdict"] == "same"
    # The track has nothing near either place of the stretch.
    hole = [cue for cue in track if not right[60][0] - 40 < cue[0] < right[100][0] + 40]
    assert agreement.compare(_shifted(right, 60, 100, 9.0), right, hole)["verdict"] == "same"
    assert agreement.compare(right[:30], right, track)["verdict"] == "unknown"
    assert agreement.compare(right, right, track[:30])["verdict"] == "unknown"
    others = [(a, b, text) for (a, b, _old), text in zip(right, _words(len(right), seed=99))]
    assert agreement.compare(right, others, track)["reason"] == "other_words"


def test_a_phrase_said_again_is_not_the_same_line() -> None:
    right, track = _episode()
    said_again = [
        (a, b, "ありがとうございます" if index % 12 == 0 else text)
        for index, (a, b, text) in enumerate(right)
    ]
    found = agreement.compare(said_again, said_again[::1], track)
    assert found["verdict"] == "same" and found["pairs"] == len(right) and not found["stretches"]


def test_the_files_are_read_against_the_videos_own_track(tmp_path: Path, monkeypatch) -> None:
    right, track = _episode()
    video, old, new, reference = (tmp_path / name for name in ("v.mkv", "old.srt", "new.srt", "en.srt"))
    write_exact_srt(_shifted(right, 0, 40, 20.0), old)
    write_exact_srt(right, new)
    write_exact_srt(track, reference)
    answers = [(reference, {"reason": "extracted"}), (None, {"reason": "timing_reference_not_found"})]
    calls = []

    def extract(path, cache_dir, **kwargs):
        calls.append((path, cache_dir, kwargs))
        return answers[len(calls) - 1]

    monkeypatch.setattr(syncing, "extract_embedded_timing_reference", extract)
    tools = {"ffmpeg": "ffmpeg", "ffprobe": "ffprobe"}
    assert agreement.compare_files(video, old, new, tmp_path, **tools)["verdict"] == "better"
    assert calls[0] == (video, tmp_path, {"ffmpeg_path": "ffmpeg", "ffprobe_path": "ffprobe"})
    silent = agreement.compare_files(video, old, new, tmp_path, **tools)
    assert silent["verdict"] == "unknown" and silent["reason"] == "timing_reference_not_found"
    # No answer instead of an error: the preparation itself is done.
    assert agreement.compare_files(video, old, new, tmp_path, **tools)["reason"].startswith("error")
    assert agreement.compare_files(video, old, tmp_path / "n.ass", tmp_path, **tools)["reason"] == "not_srt"
    assert agreement.verdict_of(None) == agreement.verdict_of({"timing_agreement": 3}) == ("", "")


def test_speech_that_moves_a_long_stretch_off_the_track_loses_to_the_timeline(tmp_path: Path) -> None:
    """Kingdom E38: ten minutes 0.45 s off by a speech map, over a timeline that was right."""
    right, track = _episode()
    paths = {}
    for name, cues in {
        "right": right,
        "off": _shifted(right, 0, 120, 0.45),
        "early": _shifted(right, 0, 120, -0.45),
        "jitter": [(a + 0.2 * (i % 3 - 1), b, text) for i, (a, b, text) in enumerate(right)],
        "track": track,
    }.items():
        paths[name] = tmp_path / f"{name}.srt"
        write_exact_srt(cues, paths[name])
    # Two clocks: the check of the cold open alone did not look at such a timeline.
    timeline = {"timeline_segments": [{"offset_seconds": -1.0, "support": 11}, {"offset_seconds": 4.0}]}

    def leaves(first: str, second: str):
        return syncing._speech_leaves_the_reference(timeline, paths[first], paths[second], paths["track"])

    for name in ("off", "early"):
        moved, meta = leaves("right", name)
        assert moved and meta["selection_reason"] == "embedded_timeline_over_speech_off_the_reference"
        assert meta["agreement"]["lines"] > 90
        assert not leaves(name, "right")[0]  # speech put them back: that is what it is asked for
    assert not leaves("right", "jitter")[0] and not leaves("right", "right")[0]
    assert syncing._speech_leaves_the_reference(timeline, paths["right"], None, paths["track"])[0] is False


def _answer(path: Path, score: float, confidence: str, verdict: str) -> str:
    meta = {
        "source": "jimaku",
        "name": path.name,
        "quality": {"score": score, "confidence": confidence, "accepted": True},
        "timing_agreement": {"verdict": verdict, "lines": 24},
    }
    return (
        f"PREPARED_SUBTITLE={path}\nSUBTITLE_CANDIDATE_FINGERPRINT=files-1\n"
        f"PREPARED_SUBTITLE_META={json.dumps(meta)}\nPREPARE_STATUS=ready\n"
    )


@pytest.mark.parametrize(
    ("verdict", "score", "confidence", "taken"),
    [
        ("better", 40.0, "C", True),  # surer numbers do not keep lines on a wrong clock
        ("same", 40.0, "C", False),
        ("same", 99.0, "A", True),
        ("worse", 99.0, "A", False),
        ("unknown", 99.0, "A", True),
    ],
)
def test_lines_on_the_clock_decide_an_upgrade(
    tmp_path, monkeypatch, verdict: str, score: float, confidence: str, taken: bool
) -> None:
    from tests.test_fix_library_data_review import _checked_library

    manager, video, chosen, worker, check = _checked_library(tmp_path, monkeypatch)
    before = chosen.read_text(encoding="utf-8")
    manager.db.record_subtitle_history(
        video_path=video,
        media_id=1,
        episode=1,
        source="jimaku",
        candidate_name="old",
        candidate_path=str(chosen),
        score=60.0,
        status="selected",
        reason="",
        details={"quality": {"score": 60.0, "confidence": "A", "accepted": True}},
    )
    new = (tmp_path / "new.srt").resolve()
    new.write_text("1\n00:00:03,000 --> 00:00:04,000\nあ\n", encoding="utf-8")
    worker.stdout = _answer(new, score, confidence, verdict)
    seen = []
    worker.on_start = staticmethod(
        lambda child: seen.append(
            Path(child.command[child.command.index("--compare-with") + 1]).read_text(encoding="utf-8")
        )
    )
    check()
    assert seen == [before]  # the subtitles in use, also when the new ones take their path
    row = manager.db.subtitle_history()[0]
    current = manager.db.episode_by_path(video)
    assert current.state == "ready"
    if taken:
        assert row["status"] == "upgraded" and current.subtitle_path != chosen
    else:
        assert row["status"] == "rejected" and current.subtitle_path == chosen
        assert chosen.read_text(encoding="utf-8") == before
    if verdict in {"better", "worse"}:
        assert "24 lines" in row["reason"]


@pytest.mark.parametrize("by_rule", [True, False])
def test_a_rebuild_rule_does_not_take_lines_off_the_clock(tmp_path, monkeypatch, by_rule: bool) -> None:
    """What the person asked for is taken; an automatic rebuild must not make it worse."""
    from tests.test_fix_library_data_review import _checked_library

    manager, video, chosen, worker, _check = _checked_library(tmp_path, monkeypatch)
    new = (tmp_path / "new.srt").resolve()
    new.write_text("1\n00:00:03,000 --> 00:00:04,000\nあ\n", encoding="utf-8")
    worker.stdout = _answer(new, 99.0, "A", "worse")
    if by_rule:
        assert manager._requeue_rebuild(manager.db.episode_by_path(video), "again")
    else:
        manager.force_fresh_subtitle_selection(video)
    manager.process_subtitle_jobs(limit=1)
    current = manager.db.episode_by_path(video)
    assert current.state == "ready" and (current.subtitle_path == chosen) is by_rule
    # Settled either way: not prepared again and again.
    assert manager.db.get_state(manager._subtitle_upgrade_state_key(video), "") == ""
    assert manager.db.subtitle_jobs() == []


def test_new_versions_of_the_alignment_look_at_old_selections_soon(tmp_path, monkeypatch) -> None:
    """Subtitles made by an old version were looked at every three days, with nothing new."""
    from tests.test_fix_library_data_review import _checked_library

    manager, video, *_rest = _checked_library(tmp_path, monkeypatch)
    attempts, checked = (
        manager._subtitle_upgrade_attempts_key(video),
        manager._subtitle_upgrade_checked_key(video),
    )

    def due(hours: float) -> int:
        manager.db.set_state(manager._subtitle_upgrade_state_key(video), "")
        manager.db.set_state(checked, str(time.time() - hours * 3600))
        return manager.schedule_subtitle_upgrades()

    manager.db.set_state(attempts, "9")
    assert due(5) == 0  # and the versions are noted
    assert due(7) == 1 and manager.db.get_state(attempts) == "1"
    # The same versions a day later: the usual pace again.
    note = json.loads(manager.db.get_state(manager.SUBTITLE_ENGINE_KEY))
    manager.db.set_state(
        manager.SUBTITLE_ENGINE_KEY, json.dumps({**note, "since": note["since"] - 90 * 3600})
    )
    manager.db.set_state(attempts, "9")
    assert due(70) == 0 and due(73) == 1
    # The next version.
    monkeypatch.setattr(agreement, "VERSION", "agreement-next")
    manager.db.set_state(attempts, "9")
    assert due(7) == 1
    assert "agreement-next" in pipeline_cache.subtitle_engine_version()


def test_titles_being_watched_are_checked_first(tmp_path, monkeypatch) -> None:
    from pudge.manager_models import LibraryAnime, LibraryEpisode
    from tests.test_fix_library_data_review import _checked_library

    manager, video, chosen, *_rest = _checked_library(tmp_path, monkeypatch)
    later = (tmp_path / "A planned show - 01.mkv").resolve()  # before "Show" by its name
    later.write_bytes(b"video")
    manager.db.upsert_anime(LibraryAnime(media_id=2, title="A planned show", status="PLANNING"))
    manager.db.upsert_episode(
        LibraryEpisode(
            media_id=2,
            title="A planned show",
            episode=1,
            video_path=later,
            subtitle_path=chosen,
            state="ready",
            subtitle_origin="jimaku",
        )
    )
    assert manager.schedule_subtitle_upgrades(limit=1) == 1
    assert manager.db.get_state(manager._subtitle_upgrade_state_key(video), "")
    assert manager.db.get_state(manager._subtitle_upgrade_state_key(later), "") == ""
    assert manager.schedule_subtitle_upgrades(limit=1) == 1
    assert manager.db.get_state(manager._subtitle_upgrade_state_key(later), "")


def _cold_open_file():
    """18 lines before the song 5.2 s early, the first ones cut at 0 s by the file's author."""
    rng = random.Random(3)
    right, start = [], 0.7
    for text in _words(18, seed=8):
        right.append((start, start + rng.uniform(1.2, 1.4), text))
        start += rng.uniform(1.5, 3.6)
    cues = []
    for a, b, text in right:
        a, b = a - 5.2, b - 5.2
        cues.append((a, b, text) if a >= 0 else (0.0, b - a, text))
    body, start = [], 140.0
    for text in _words(200, seed=9):
        body.append((start, start + 1.8, text))
        start += rng.uniform(2.5, 5.0)
    song = [(56.0, 62.0, "♪～"), (66.0, 130.0, "～♪")]
    return cues + song + body, right, body


def test_a_file_with_its_own_times_has_its_cold_open_looked_at(tmp_path: Path, monkeypatch) -> None:
    cues, right, body = _cold_open_file()
    cut = sum(cue[0] == 0.0 for cue in cues)
    assert cut >= 2
    video, path, reference = tmp_path / "v.mkv", tmp_path / "file.srt", tmp_path / "en.srt"
    write_exact_srt(cues, path)
    write_exact_srt([(a + 0.05, b, "line") for a, b, _text in right + body], reference)
    rng = random.Random(4)
    onsets = sorted([a + 0.15 for a, _b, _text in right + body] + [rng.uniform(0, 800) for _ in range(120)])
    monkeypatch.setattr(syncing, "_audio_speech_activity", lambda *_a, **_k: [1.0])
    monkeypatch.setattr("pudge.subtitles.onset_lead.speech_onsets", lambda _activity: onsets)
    timing = {"timing_reference": str(reference), "timing_reference_language": "eng"}
    for engine in ("exact-release-crc", "embedded-reference+timeline"):
        result: dict[str, object] = {"engine": engine, **timing}
        moved = syncing._correct_clock_blocks(video, path, path, result, tmp_path / "cache", SyncConfig())
        info = result["cold_open_check"]
        assert info["applied"] is True and info["shift_seconds"] == 5.25 and info["clamped_lines"] == cut
        assert result["clock_block_correction"]["reason"] == "own_times"
        lines = parse_srt(moved)
        for index, ((a, _b, text), (c, _d, other)) in enumerate(zip(right, lines)):
            assert text == other and (index < cut or abs(a - c) < 0.1)
        # The lines without a time of their own: one after the other, before the first with one.
        assert all(0.0 < a[0] < a[1] < b[0] for a, b in zip(lines[:cut], lines[1:]))
        assert [line[0] for line in lines[20:]] == pytest.approx([cue[0] for cue in body], abs=0.01)
    # A file whose cold open is where it belongs is played as it is.
    right_file = tmp_path / "right.srt"
    write_exact_srt(right + cues[18:], right_file)
    result = {"engine": "exact-release-crc", **timing}
    kept = syncing._correct_clock_blocks(
        video, right_file, right_file, result, tmp_path / "cache", SyncConfig()
    )
    assert kept == right_file and result["cold_open_check"]["applied"] is False


def test_lines_cut_at_the_file_start_go_back_before_the_next_line() -> None:
    block = [(0.0, 3.1, "a"), (0.0, 2.2, "b"), (1.2, 2.6, "c")]
    placed = cold_open._unstacked(block, [True, True, False])
    assert [tuple(round(v, 1) for v in cue[:2]) for cue in placed] == [(-4.3, -1.2), (-1.1, 1.1), (1.2, 2.6)]
    # A line that ends before the next one was not cut.
    whole = [(0.0, 1.0, "a"), (1.2, 2.6, "c")]
    assert cold_open._unstacked(whole, [True, False]) == whole
    assert cold_open._unstacked(whole, [True, True]) == whole


def test_a_pause_between_two_chapters_is_not_the_last_chapter() -> None:
    chapters = [{"start": s, "end": e} for s, e in ((0.5, 10.0), (10.2, 20.0), (20.0, 30.0))]
    found = AudiobookService._chapter_for_position
    assert [found(chapters, at)["start"] for at in (0.0, 5.0, 10.1, 10.2, 25.0, 99.0)] == [
        0.5,
        0.5,
        0.5,
        10.2,
        20.0,
        20.0,
    ]
    assert found([], 3.0) is None
