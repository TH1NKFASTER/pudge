"""The text of a linked light novel goes by the narrator's own pauses, not by the transcript's
word times (these slid by half a second around a pause, and a misheard line had none at all)."""

from __future__ import annotations

import json
import random
import shutil
import wave
from pathlib import Path

import numpy as np
import pytest

from pudge import audiobooks, read_along, reading_audio_alignment_worker as worker
from pudge.audio_activity import book_loudness, has_pauses, speech_regions
from pudge.reading_audio_alignment import align_light_novel_to_transcript, normalize_reading_text
from pudge.reading_pauses import pause_marks, spoken_weight
from test_v209_ln_local_rate_envelope import paired_book, write_alignment

PACE = 8.0


def _words(seed: int, count: int) -> list[str]:
    rng = random.Random(seed)
    kana = "あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわ"
    return ["".join(rng.choice(kana) for _ in range(rng.randint(8, 22))) for _ in range(count)]


def _read(chapters: list[list[str]], *, titles: list[str] | None = None, misheard: set[str] = frozenset()):
    """``(speech regions, transcript segments, when each sentence begins)`` of a narrator."""
    rng = random.Random(5)
    now, regions, words, begins = 3.0, [], [], {}

    def say(text: str, heard: bool) -> None:
        nonlocal now
        start = now
        now += sum(spoken_weight(character) for character in text) / PACE
        regions.append({"start": round(start, 3), "end": round(now, 3)})
        pieces = [text[k : k + 2] for k in range(0, len(text), 2)] if heard else ["ん"]
        for k, piece in enumerate(pieces):
            at = start + (now - start) * k / len(pieces)
            # The first and last word slide into the pause, as a small model hears them.
            slip = rng.uniform(-0.45, 0.1) if k == 0 else rng.uniform(-0.05, 0.1)
            words.append({"word": piece, "start": at + slip, "end": at + slip + 0.12})

    for index, sentences in enumerate(chapters):
        if titles is not None:
            say(normalize_reading_text(titles[index]), False)
            now += 1.5
        for sentence in sentences:
            begins[sentence] = now
            say(sentence, sentence not in misheard)
            now += rng.choice((0.35, 0.6, 1.1))
        now += 2.0
    segments = [
        {"start": word["start"], "end": word["end"], "text": word["word"], "words": [word]} for word in words
    ]
    return regions, segments, begins, now


def _rows(chapters: list[list[str]], titles: list[str] | None = None) -> list[dict]:
    return [
        {
            "chapter_index": index,
            "title": titles[index] if titles else f"part{index:04d}",
            "text": "\n".join(f"{sentence}。" for sentence in sentences),
        }
        for index, sentences in enumerate(chapters)
    ]


def _starts(result: dict, chapters: list[list[str]]) -> dict[str, float]:
    out = {}
    for chapter in result["chapters"]:
        offset = 0
        for sentence in chapters[chapter["chapter_index"]]:
            out[sentence] = next(
                (row["time"] for row in reversed(chapter["anchors"]) if row["offset"] == offset), float("nan")
            )
            offset += len(sentence)
    return out


def test_every_sentence_begins_at_the_end_of_its_pause() -> None:
    text = _words(1, 120)
    chapters = [text[:50], text[50:90], text[90:]]
    # Three lines in a row that the transcript does not have, and a chapter's first one.
    regions, segments, begins, duration = _read(chapters, misheard={*text[20:23], text[50]})
    rows = _rows(chapters)
    exact = align_light_novel_to_transcript(
        rows, segments, duration=duration, model="x", speech_regions=regions, exact_regions=True
    )
    off = {sentence: abs(at - begins[sentence]) for sentence, at in _starts(exact, chapters).items()}
    assert len(off) == 120 and max(off.values()) < 0.01
    assert exact["confidence"] > 0.8 and all(row["exact_pauses"] for row in exact["chapters"])
    # By the transcript alone they were off by a good part of a second.
    old = align_light_novel_to_transcript(
        rows, segments, duration=duration, model="x", speech_regions=regions
    )
    assert not any(row.get("exact_pauses") for row in old["chapters"])


def test_a_title_page_the_transcript_missed_has_its_place() -> None:
    text = _words(2, 70)
    chapters = [text[:30], ["だいにしょうかてい"], text[30:]]
    regions, segments, begins, duration = _read(chapters, misheard={"だいにしょうかてい"})
    result = align_light_novel_to_transcript(
        _rows(chapters), segments, duration=duration, model="x", speech_regions=regions, exact_regions=True
    )
    assert [row["chapter_index"] for row in result["chapters"]] == [0, 1, 2]
    assert result["chapters"][1]["interpolated"] and result["chapters"][1]["start"] == pytest.approx(
        begins["だいにしょうかてい"], abs=0.01
    )
    # A page that nobody reads (a notice) gets none.
    chapters[1] = ["よみあげられないおしらせのぶんしょうがここにならんでいてだれもよまないのです"] * 2
    result = align_light_novel_to_transcript(
        _rows(chapters), segments, duration=duration, model="x", speech_regions=regions, exact_regions=True
    )
    assert [row["chapter_index"] for row in result["chapters"]] == [0, 2]


def test_a_spoken_title_that_is_not_in_the_text_holds_the_first_line() -> None:
    text, titles = _words(3, 90), ["第一幕", "第二幕", "第三幕"]
    chapters = [text[:30], text[30:60], text[60:]]
    regions, segments, begins, duration = _read(chapters, titles=titles)
    result = align_light_novel_to_transcript(
        _rows(chapters, titles),
        segments,
        duration=duration,
        model="x",
        speech_regions=regions,
        exact_regions=True,
    )
    for row, sentences in zip(result["chapters"], chapters):
        first = begins[sentences[0]]
        assert [point["offset"] for point in row["anchors"][:2]] == [0, 0]
        assert row["anchors"][1]["time"] == pytest.approx(first, abs=0.01)
        assert first - 3.0 < row["start"] < first - 1.4  # with the title, not with the prose


def test_marks_are_counted_like_the_reader_counts_characters() -> None:
    text = "「はい……そうです」と言った。\n攻撃魔術──相手を、3.5倍だ！\n★★★\n次"
    spoken = normalize_reading_text(text)
    around = {
        spoken[max(0, offset - 2) : offset] + "|" + spoken[offset : offset + 2]
        for offset, _ in pause_marks(text)
    }
    assert {"はい|そう", "った|攻撃", "手を|35", "だ★|次"} - around == {"だ★|次"} and "★★|次" in around
    assert "──|相手" in around  # a ruled dash is a character of the text


def _levels(parts: list[tuple[float, int]]) -> np.ndarray:
    return np.concatenate([np.full(round(seconds * 100), level, np.int8) for seconds, level in parts])


def test_speech_is_told_from_breath_noise_and_music() -> None:
    reading = [(2.0, -20), (0.4, -100), (0.25, -58), (0.45, -100)] * 60
    found = speech_regions(_levels(reading))
    assert len(found) == 60 and has_pauses(found)
    assert [found[1]["start"], found[1]["end"]] == [3.1, 5.1]  # the breath at 2.4 s is none
    assert len(speech_regions(_levels([(2.0, -18), (0.8, -55)] * 60))) == 60  # a noisy room
    assert not has_pauses(speech_regions(_levels([(2.0, -18), (0.8, -30)] * 60)))  # music under it
    assert speech_regions(np.empty(0, np.int8)) == []


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_the_files_are_measured_on_the_books_clock(tmp_path: Path) -> None:
    rate, files = 8000, []
    for index in range(2):
        tone = (0.2 * 32767 * np.sin(np.arange(rate * 3) * 0.3)).astype("<i2")
        tone[rate : rate * 2] = 0
        path = tmp_path / f"{index}.wav"
        with wave.open(str(path), "wb") as out:
            out.setnchannels(1), out.setsampwidth(2), out.setframerate(rate)
            out.writeframes(tone.tobytes())
        files.append({"path": str(path), "start": index * 3.0, "end": index * 3.0 + 3.0})
    ffmpeg = str(shutil.which("ffmpeg"))
    levels = book_loudness(files, ffmpeg)
    assert levels is not None and len(levels) == 600
    assert [(row["start"], row["end"]) for row in speech_regions(levels)] == [
        (pytest.approx(0.0, abs=0.03), pytest.approx(1.0, abs=0.03)),
        (pytest.approx(2.0, abs=0.03), pytest.approx(4.0, abs=0.03)),
        (pytest.approx(5.0, abs=0.03), pytest.approx(6.0, abs=0.03)),
    ]
    plan = {"files": files, "ffmpeg": ffmpeg, "output": str(tmp_path / "speech.json")}
    assert len(worker.measured_speech(plan) or []) == 3
    kept = json.loads((tmp_path / "speech.json").read_text())
    assert kept["schema"] == worker.ACTIVITY_SCHEMA and len(kept["regions"]) == 3
    # One file is gone or cut short: the transcript's times are used, nothing is kept.
    (tmp_path / "1.wav").write_bytes(b"broken")
    assert book_loudness(files, ffmpeg) is None
    assert worker.measured_speech({**plan, "output": str(tmp_path / "other.json")}) is None
    assert not (tmp_path / "other.json").exists()


def test_the_earlier_alignment_is_read_until_the_new_one_is_made(tmp_path: Path) -> None:
    audio, ln_id, audio_id = paired_book(
        tmp_path, [("一", "吾輩は猫である。名前はまだない。")] * 2, duration=20.0
    )
    earlier = audiobooks._EARLIER_ALIGNMENT_REVISIONS[0]
    name = audio._alignment_fingerprint(ln_id, audio_id, revision=earlier)
    old = audio._alignment_path(ln_id, audio_id).with_name(f"{name}.json")
    chapters = [
        {
            "chapter_index": index,
            "title": "一",
            "normalized_length": 14,
            "confidence": 0.9,
            "anchors": [{"offset": 0, "time": 10.0 * index}, {"offset": 14, "time": 10.0 * index + 9.0}],
        }
        for index in range(2)
    ]
    write_alignment(audio, audio_id, old, chapters, earlier)
    assert audio.alignment_status(ln_id)["algorithm_revision"] == earlier
    assert read_along.alignment_file(audio, ln_id, audio_id) == old
    current = audio._alignment_path(ln_id, audio_id)
    write_alignment(audio, audio_id, current, chapters, audiobooks._READING_AUDIO_ALIGNMENT_REVISION)
    assert audio.alignment_status(ln_id)["algorithm_revision"] == audiobooks._READING_AUDIO_ALIGNMENT_REVISION
    assert read_along.alignment_file(audio, ln_id, audio_id) == current


def test_both_ends_of_a_pause_reach_the_phone() -> None:
    points = [[0, 0], [900, 8], [1000, 9], [1300, 9], [1301, 9], [1500, 11], [1700, 12], [2600, 20]]
    assert read_along.thin_anchors(points) == [[0, 0], [900, 8], [1000, 9], [1300, 9], [1700, 12], [2600, 20]]
    assert read_along.thin_anchors([[0, 0], [500, 6], [400, 7], [900, 5], [1000, 12]]) == [
        [0, 0],
        [500, 6],
        [1000, 12],
    ]
