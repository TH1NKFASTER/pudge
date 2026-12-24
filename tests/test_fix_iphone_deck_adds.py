"""iPhone: new words already in a deck in their own colour, and words added to a deck from it.

* A token's flags say whether the word is in one of the user's decks (bits 11-12): "new" alone
  also stands for a word whose decks Jiten did not tell, so the phone could not colour the two
  apart.
* A word added from a subtitle line carries the line's place in its episode: the Mac cuts the
  frame and the line's audio and puts them on the word's Jiten card (Jiten+), behind the answer,
  or later for a word the phone added itself while the Mac was away (``study/clip``).
* Jiten takes 150 characters for an added word's sentence and refused the whole add for a longer
  one (long light-novel sentences): cut around the word.
Invented words only. The Swift runs in Xcode / ``swift test`` (DeckAddsTests, DirectStudyTests).
"""

from __future__ import annotations

import re
import shutil
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from source_policy import source
from test_iphone_media import _api, service  # noqa: F401 - service is a fixture

from pudge import subtitle_clip
from pudge.iphone_media import DECK_KNOWN_FLAG, IN_DECK_FLAG, deck_membership, token_flags
from pudge.light_novels import JitenUnavailableError, LightNovelError, LightNovelService, jiten_deck_sentence

CLIP = {"episodeId": 3, "startMs": 61_000, "endMs": 63_500, "atMs": 62_250}


def test_a_tokens_flags_say_whether_it_is_in_a_deck() -> None:
    both = DECK_KNOWN_FLAG | IN_DECK_FLAG
    bits = lambda card: token_flags(card, set(), set()) & both  # noqa: E731
    assert bits({"states": ["new"], "studyDeckIds": [12]}) == both
    assert bits({"states": ["new"], "studyDeckIds": []}) == DECK_KNOWN_FLAG
    assert bits({"states": [], "inDeck": True, "normalizedState": "new"}) == both  # jpdb
    assert bits({"states": [], "inDeck": False, "normalizedState": "not_in_deck"}) == DECK_KNOWN_FLAG
    assert bits({"normalizedState": "not_in_deck"}) == DECK_KNOWN_FLAG
    # Not said: "new" may be either, the phone keeps the usual New colour.
    assert bits({"states": ["new"]}) == 0 and bits(None) == 0
    assert deck_membership({"states": ["mature"], "studyDeckIds": [1, 2]}) is True


def test_the_word_card_knows_jpdbs_decks_too(service):  # noqa: F811
    card = {"wordId": 5, "readingIndex": 0, "readings": ["ねこ"], "dictionary_complete": True}

    def view(detail, live):
        return service.media._word_view(5, 0, {**card, **detail}, live, "猫")["inDeck"]

    assert view({"inDeck": False}, {}) is False  # jpdb: from the word's own card
    assert view({"inDeck": False}, {"studyDeckIds": [4]}) is True  # the live answer first
    assert view({}, {"states": ["new"]}) is None


class _Reader:
    """The Mac's reader service as the phone API uses it, with one word's decks and card."""

    def __init__(self, decks=(12,), media=None, upload=None):
        self.decks, self.media, self.uploads = decks, media or {}, []
        self._upload = upload

    def settings(self):
        return SimpleNamespace(study_backend="jiten", review_mode="native")

    def study_token_namespace(self):
        return "jiten"

    def fresh_study_deck_ids(self, word, reading):
        return None if self.decks is None else list(self.decks)

    def jiten_card_media(self, pairs):
        return {pair: self.media for pair in pairs}

    def jiten_upload_card_media(self, word, reading, data, *, filename, mime):
        if self._upload is not None:
            return self._upload(mime)
        self.uploads.append((word, reading, data, filename, mime))
        return True


@pytest.fixture
def clips(service, monkeypatch, tmp_path):  # noqa: F811
    video = tmp_path / "Show - 03.mkv"
    video.write_bytes(b"video")
    cut: list[tuple] = []

    def fake_cut(path, clip, *, ffmpeg, ffprobe, kinds):
        cut.append((path, clip, kinds))
        return {kind: kind.encode() for kind in kinds}

    monkeypatch.setattr(subtitle_clip, "cut", fake_cut)
    media = service.media
    monkeypatch.setattr(media, "_episode_row", lambda episode: {"video_path": str(video)})
    monkeypatch.setattr(media, "_graded_state_row", lambda word, reading: None)
    return SimpleNamespace(media=media, service=service, cut=cut, video=video)


def _wait_for(name: str) -> None:
    for thread in threading.enumerate():
        if thread.name == name:
            thread.join(10)


def test_an_added_subtitle_word_gets_its_frame_and_line(clips) -> None:
    reader, sent = _Reader(), []
    clips.service.api = _api(
        light_novels=reader,
        study_action=lambda payload: (
            sent.append(payload) or {"ok": True, "outcome": "confirmed", "provider": "jiten"}
        ),
    )
    value = {
        "action": "add",
        "wordId": 7,
        "readingIndex": 1,
        "deckId": "12",
        "sentence": "猫だ。",
        "surface": "猫",
        "attemptId": "a" * 32,
        "clip": CLIP,
    }
    assert clips.media.study_action(value)["ok"] is True
    _wait_for("iphone-card-clip")
    assert (sent[0]["surface"], sent[0]["media_source"], sent[0]["recheck"]) == ("猫", "anime", False)
    assert clips.cut[0][0] == clips.video and clips.cut[0][1] == subtitle_clip.SubtitleClip(
        3, 61000, 63500, 62250
    )
    assert reader.uploads == [
        (7, 1, b"image", "pudge-anime-frame.jpg", "image/jpeg"),
        (7, 1, b"audio", "pudge-anime-line.mp3", "audio/mpeg"),
    ]
    # Without a line (light novels) nothing is cut; a grade that put the word in the deck takes it too.
    reader.uploads.clear()
    clips.media.study_action({**value, "clip": None})
    _wait_for("iphone-card-clip")
    assert reader.uploads == [] and "media_source" not in sent[1]
    grade = {**value, "action": "review", "grade": "good"}
    clips.service.api.study_action = lambda payload: {"ok": True, "auto_added": False}
    clips.media.study_action(grade)
    _wait_for("iphone-card-clip")
    assert reader.uploads == []
    clips.service.api.study_action = lambda payload: {"ok": True, "auto_added": True}
    clips.media.study_action(grade)
    _wait_for("iphone-card-clip")
    assert [row[4] for row in reader.uploads] == ["image/jpeg", "audio/mpeg"]


def test_the_clip_of_a_word_added_without_the_mac(clips) -> None:
    def ask(reader):
        clips.service.api = _api(light_novels=reader)
        return clips.media.handle(
            "POST",
            "/api/v2/media/study/clip",
            {},
            lambda: {"wordId": 7, "readingIndex": 1, "clip": CLIP},
        )

    reader = _Reader()
    assert ask(reader)["state"] == "done" and len(reader.uploads) == 2
    assert ask(_Reader(decks=()))["state"] == "skipped"  # taken out of the deck meanwhile
    later = ask(_Reader(decks=None))
    assert later["state"] == "later" and later["ok"] is False

    def busy(mime):
        raise JitenUnavailableError("wait")

    assert ask(_Reader(upload=busy))["state"] == "later"
    assert ask(_Reader(upload=lambda mime: False))["state"] == "skipped"  # no Jiten+
    # What the card has already stays.
    clips.cut.clear()
    reader = _Reader(media={"image": {"url": "https://x"}, "audio": None})
    assert ask(reader)["state"] == "done"
    assert clips.cut[0][2] == ("audio",) and [row[4] for row in reader.uploads] == ["audio/mpeg"]
    from pudge.iphone_media import MediaError

    with pytest.raises(MediaError):
        clips.media.study_clip({"wordId": 7, "readingIndex": 1, "clip": {"episodeId": 3}})


def test_an_add_jiten_never_got_may_go_later(service):  # noqa: F811
    def refuse(error):
        def action(payload):
            raise error

        return action

    value = {
        "action": "add",
        "wordId": 7,
        "readingIndex": 1,
        "deckId": "12",
        "attemptId": "a" * 32,
        "recheck": True,
    }
    service.api = _api(light_novels=_Reader(), study_action=refuse(JitenUnavailableError("Jiten is resting")))
    answer = service.media.study_action(value)
    assert answer == {"ok": False, "outcome": "failed", "message": "Jiten is resting", "later": True}
    service.api = _api(light_novels=_Reader(), study_action=refuse(LightNovelError("No such deck")))
    assert "later" not in service.media.study_action(value)


def _jiten() -> tuple[LightNovelService, list]:
    reader = LightNovelService.__new__(LightNovelService)
    calls: list = []
    reader.settings = lambda: SimpleNamespace(jiten_api_key="key")
    reader._jiten_mutation = lambda path, body=None: calls.append((path, body)) or {}
    reader.invalidate_jiten_live_state = lambda word, reading: None
    reader._log = lambda *args: None
    return reader, calls


def test_a_long_sentence_is_cut_around_the_word() -> None:
    assert jiten_deck_sentence("") is None and jiten_deck_sentence("短い。") == "短い。"
    long = "い" * 150 + "猫" + "い" * 149
    assert jiten_deck_sentence(long, "猫") == "い" * 72 + "猫" + "い" * 73
    assert jiten_deck_sentence(long) == "い" * 150
    reader, calls = _jiten()
    reader.study_action("jiten", "add", 5, 0, deck_id="12", sentence=long, surface="猫")
    assert calls[0][0] == "srs/study-decks/12/words" and len(calls[0][1]["sentence"]) <= 150
    assert "猫" in calls[0][1]["sentence"] and len(calls) == 1
    # A subtitle line of the phone's player keeps its marked sentence on the card, like a manga page.
    calls.clear()
    reader.study_action(
        "jiten", "add", 5, 0, deck_id="12", sentence="猫だ。", surface="猫", media_source="anime"
    )
    assert [path for path, _ in calls] == ["srs/study-decks/12/words", "user/example-sentences/5/0"]
    assert calls[1][1]["text"] == "**猫**だ。"


def test_an_add_that_may_have_arrived_reads_the_decks_first() -> None:
    reader, calls = _jiten()
    reader.fresh_study_deck_ids = lambda word, reading: [12]
    result = reader.study_action("jiten", "add", 5, 0, deck_id="12", sentence="猫だ。", recheck=True)
    assert result["ok"] is True and result["already_added"] is True and calls == []
    reader.fresh_study_deck_ids = lambda word, reading: None
    assert reader.study_action("jiten", "add", 5, 0, deck_id="12", recheck=True)["outcome"] == "unknown"
    reader.fresh_study_deck_ids = lambda word, reading: []
    assert reader.study_action("jiten", "add", 5, 0, deck_id="12", recheck=True)["ok"] is True
    assert len(calls) == 1


def test_jiten_media_tells_what_may_be_sent_again(monkeypatch) -> None:
    from pudge import light_novels

    reader, _calls = _jiten()
    posted = []

    def answer(status):
        def request(method, url, **kwargs):
            posted.append((url, kwargs["files"]["file"]))
            return SimpleNamespace(status_code=status, json=lambda: {})

        return request

    monkeypatch.setattr(light_novels.jiten_client, "request", answer(200))
    assert reader.jiten_upload_card_media(7, 1, b"mp3", filename="line.mp3", mime="audio/mpeg") is True
    assert posted[0][0].endswith("/srs/card-media/7/1") and posted[0][1] == ("line.mp3", b"mp3", "audio/mpeg")
    assert reader.jiten_upload_card_media(7, 1, b"", filename="x", mime="x") is False
    monkeypatch.setattr(light_novels.jiten_client, "request", answer(429))
    with pytest.raises(JitenUnavailableError):
        reader.jiten_upload_card_media(7, 1, b"mp3", filename="line.mp3", mime="audio/mpeg")
    monkeypatch.setattr(light_novels.jiten_client, "request", answer(403))
    with pytest.raises(LightNovelError):
        reader.jiten_upload_card_media(7, 1, b"mp3", filename="line.mp3", mime="audio/mpeg")
    assert reader.jiten_upload_card_media(7, 1, b"mp3", filename="line.mp3", mime="audio/mpeg") is False


def test_the_clip_from_the_phone_is_checked() -> None:
    assert subtitle_clip.parse(CLIP) == subtitle_clip.SubtitleClip(3, 61000, 63500, 62250)
    # Paused outside the line: its middle. A line held for minutes: its first 20 s.
    assert subtitle_clip.parse({**CLIP, "atMs": 99_000}).at_ms == 62_250
    assert subtitle_clip.parse({**CLIP, "endMs": 600_000}).end_ms == 81_000
    for bad in (None, [], {}, {**CLIP, "episodeId": 0}, {**CLIP, "endMs": 61_000}, {**CLIP, "startMs": "x"}):
        assert subtitle_clip.parse(bad) is None
    clip = subtitle_clip.parse({**CLIP, "startMs": 100, "endMs": 900, "atMs": 500})
    audio = subtitle_clip.audio_command("ffmpeg", Path("v.mkv"), clip, 2)
    assert audio[audio.index("-ss") + 1] == "0.000" and audio[audio.index("-t") + 1] == "1.200"
    assert audio[audio.index("-map") + 1] == "0:2"


def test_ffmpeg_cuts_a_picture_and_a_sound(tmp_path) -> None:
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("needs ffmpeg")
    encoders = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
    if "libmp3lame" not in encoders:
        pytest.skip("this ffmpeg has no MP3 encoder")
    video = tmp_path / "clip.mkv"
    source_args = [
        "-f",
        "lavfi",
        "-i",
        "testsrc=size=320x180:rate=10:duration=4",
        "-f",
        "lavfi",
        "-i",
        "sine=duration=4",
    ]
    subprocess.run(
        [ffmpeg, "-v", "error", *source_args, "-c:v", "mpeg4", "-c:a", "aac", str(video)], check=True
    )
    parts = subtitle_clip.cut(
        video, subtitle_clip.SubtitleClip(1, 1000, 2000, 1500), ffmpeg=ffmpeg, ffprobe=ffprobe
    )
    assert parts["image"][:2] == b"\xff\xd8" and len(parts["audio"]) > 1000
    assert (
        subtitle_clip.cut(
            tmp_path / "gone.mkv", subtitle_clip.SubtitleClip(1, 0, 1, 0), ffmpeg=ffmpeg, ffprobe=ffprobe
        )
        == {}
    )


def _flat(path: str, start: str, end: str) -> str:
    text = source(path)
    at = text.index(start)
    return re.sub(r"\s+", " ", text[at : text.index(end, at)])


def test_the_phone_adds_without_the_mac_and_colours_words_in_decks() -> None:
    media = "ios/Pudge/Features/Media/MediaModel.swift"
    deliver = _flat(media, "private func deliver(_ add: PendingDeckAdd)", "/// Added without the Mac:")
    # An add without a known answer is never simply repeated: the decks are read first.
    assert "recheck: uncertain ? true : nil" in deliver
    assert deliver.index("guard let inDeck = await direct.inDeck(") < deliver.index("await direct.add(")
    assert "if !failure.nothingSent { uncertain = true }" in deliver
    back = _flat(media, "func reconnected() async {", "/// After connecting:")
    assert "await sendDeckAdds()" in back
    assert "MainActor.assumeIsolated { self?.sendDeckAddsSoon() }" in source(media)
    player = _flat("ios/Pudge/UI/WatchScreen.swift", "private func lookUp(", "// MARK: Gestures on the video")
    assert "media.isOtherMac(episode) ? nil : DeckClip(episodeId: episode.id, startMs: start" in player
    text = _flat("ios/Pudge/UI/JapaneseText.swift", "func stateColor(", "func subtitleFill(")
    assert text.count("wordMarks.color(for: token)") == 2
    settings = source("ios/Pudge/UI/SettingsScreen.swift")
    assert "WordMarkRows(media: model.media)" in settings
    for path in ("WatchScreen", "StudyViews", "ReadScreen"):
        assert "wordMarks: media.wordMarks)" in source(f"ios/Pudge/UI/{path}.swift"), path
