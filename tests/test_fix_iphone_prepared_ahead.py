"""An episode the phone has to wait for less, or not at all.

- a video the iPhone does not decode is re-encoded with VideoToolbox's fast 10-bit HEVC (it was
  H.264 at two thirds of the speed), the old way stays for a Mac or an ffmpeg without it;
- the sound of a copied video is encoded by AudioToolbox (4 s where ffmpeg's encoder took 13);
- the next episodes' re-encodes are made before a phone asks (iphone_ahead), by their score
  (iphone_next), as many as fit; behind everything else, and a phone goes first.
"""

from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from test_fix_iphone_video_quality import _source, _Uname
from test_fix_iphone_video_stream import service  # noqa: F401 - fixture

from pudge import iphone_ahead, iphone_media, process_priority
from pudge.iphone_media import prepare_video

PROBE = """#!{python}
import json, sys
name = sys.argv[-1]
pix = "yuv420p10le" if "Hi10P" in name else "yuv420p"
print(json.dumps({{"streams": [{{"index": 0, "codec_type": "video", "codec_name": "h264", "pix_fmt": pix}},
                              {{"index": 1, "codec_type": "audio", "codec_name": "{audio}", "sample_rate": "{rate}"}}],
                  "format": {{"duration": "60", "bit_rate": "8000000"}}}}))
"""

# Logs its arguments and whether it was started behind everything else; reports its progress in
# 100 steps and waits at step HOLD while the gate file is there.
FFMPEG = """#!{python}
import json, os, sys, time
with open({log!r}, "a") as log:
    log.write(json.dumps({{"argv": sys.argv[1:], "behind": os.environ.get("BEHIND") == "1"}}) + "\\n")
if any(word in sys.argv for word in {missing!r}) or any(word in " ".join(sys.argv) for word in {broken!r}):
    sys.stderr.write("Error: not here\\n")
    sys.exit(1)
with open(sys.argv[-1], "wb") as out:
    for step in range(1, 101):
        print(f"out_time_us={{step * 600000}}", flush=True)
        while step == {hold} and os.path.exists({gate!r}):
            time.sleep(0.01)
    out.write(b"copy of " + os.path.basename(sys.argv[sys.argv.index("-i") + 1]).encode())
"""


class Tools:
    def __init__(self, folder: Path, monkeypatch) -> None:
        from pudge.subtitles import stt

        monkeypatch.setattr(stt, "_select_japanese_audio_stream", lambda _source, _ffprobe: (1, {}))
        # A prefix the fake sees on every system (taskpolicy is macOS's).
        monkeypatch.setattr(iphone_media, "background_command", lambda command: ["env", "BEHIND=1", *command])
        self.folder, self.log, self.gate = folder, folder / "calls.jsonl", folder / "gate"
        self.write()

    def write(self, *, audio="flac", rate=48000, missing=(), broken=(), hold=0) -> "Tools":
        self.ffprobe, self.ffmpeg = self.folder / "ffprobe", self.folder / "ffmpeg"
        self.ffprobe.write_text(PROBE.format(python=sys.executable, audio=audio, rate=rate))
        self.ffmpeg.write_text(
            FFMPEG.format(
                python=sys.executable,
                log=str(self.log),
                gate=str(self.gate),
                hold=hold,
                missing=list(missing),
                broken=list(broken),
            )
        )
        for tool in (self.ffprobe, self.ffmpeg):
            tool.chmod(0o755)
        return self

    def calls(self) -> list[dict]:
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def commands(self) -> list[str]:
        return [" ".join(call["argv"]) for call in self.calls()]


@pytest.fixture
def tools(tmp_path, monkeypatch) -> Tools:
    folder = tmp_path / "tools"
    folder.mkdir()
    return Tools(folder, monkeypatch)


def _prepare(tools: Tools, source: Path, monkeypatch, system: str = "Darwin", **kwargs) -> list[str]:
    with monkeypatch.context() as patch:
        patch.setattr(iphone_media.os, "uname", lambda: _Uname(system))
        result = prepare_video(
            source, source.parent / "video", ffmpeg=str(tools.ffmpeg), ffprobe=str(tools.ffprobe), **kwargs
        )
    assert result["path"].is_file()
    assert not list((source.parent / "video").glob("*.part.mp4"))
    return tools.commands()


def _hi10p(tmp_path: Path) -> Path:
    source = tmp_path / "Show - 01 [Hi10P].mkv"
    source.write_bytes(b"source")
    return source


# ------------------------------------------------------------------------ faster
def test_a_video_the_iphone_does_not_decode_becomes_fast_10_bit_hevc(tools, tmp_path, monkeypatch) -> None:
    (command,) = _prepare(tools, _hi10p(tmp_path), monkeypatch)
    assert "-c:v hevc_videotoolbox -prio_speed 1 -profile:v main10 -pix_fmt p010le -b:v 2500k" in command
    assert "-vf scale='min(1920,iw)':-2 -tag:v hvc1" in command
    # The video takes longer than the sound: AudioToolbox at its best setting.
    assert "-c:a aac_at -aac_at_quality 0 -b:a 160k -ac 2" in command
    assert "-map 0:0 -map 0:1" in command and "-movflags +faststart" in command


@pytest.mark.parametrize("missing", [("-prio_speed",), ("hevc_videotoolbox",), ("aac_at",)])
def test_the_way_of_before_stays_for_a_mac_or_an_ffmpeg_without_it(
    tools, tmp_path, monkeypatch, missing
) -> None:
    tools.write(missing=missing)
    first, second = _prepare(tools, _hi10p(tmp_path), monkeypatch)
    assert missing[0] in first
    assert "-c:v h264_videotoolbox -b:v 3500k -pix_fmt yuv420p" in second and "-tag:v avc1" in second
    assert "-c:a aac -b:a 160k -ac 2" in second


def test_the_sound_of_a_copied_video_is_encoded_quickly(tools, tmp_path, monkeypatch) -> None:
    (command,) = _prepare(tools, _source(tmp_path), monkeypatch)
    assert "-c:v copy -tag:v avc1 -c:a aac_at -aac_at_quality 2 -b:a 160k -ac 2" in command
    assert "-ar" not in command.split()


def test_an_ffmpeg_without_audiotoolbox_uses_its_own_encoder(tools, tmp_path, monkeypatch) -> None:
    tools.write(missing=("aac_at",))
    _first, second = _prepare(tools, _source(tmp_path), monkeypatch)
    assert "-c:v copy -tag:v avc1 -c:a aac -b:a 160k -ac 2" in second


def test_aac_is_copied_and_a_96_khz_track_brought_to_48(tools, tmp_path, monkeypatch) -> None:
    tools.write(audio="aac")
    (command,) = _prepare(tools, _source(tmp_path), monkeypatch)
    assert "-c:v copy -tag:v avc1 -c:a copy" in command
    other = tmp_path / "other"
    other.mkdir()
    tools.write(rate=96000)
    assert (
        "-c:a aac_at -aac_at_quality 2 -b:a 160k -ac 2 -ar 48000"
        in _prepare(tools, _source(other), monkeypatch)[-1]
    )


def test_off_the_mac_nothing_changed(tools, tmp_path, monkeypatch) -> None:
    (command,) = _prepare(tools, _hi10p(tmp_path), monkeypatch, "Linux")
    assert "-c:v libx264 -b:v 3500k -pix_fmt yuv420p" in command and "-c:a aac -b:a 160k -ac 2" in command


def test_work_nobody_waits_for_runs_in_the_background_state(monkeypatch) -> None:
    found = {"taskpolicy": "/usr/sbin/taskpolicy", "nice": "/usr/bin/nice"}
    monkeypatch.setattr(process_priority.shutil, "which", lambda name, path=None: found.get(name))
    assert process_priority.background_command(["ffmpeg", "-i", "x"]) == [
        "/usr/sbin/taskpolicy",
        "-b",
        "ffmpeg",
        "-i",
        "x",
    ]
    del found["taskpolicy"]
    assert process_priority.background_command(["ffmpeg"]) == ["/usr/bin/nice", "-n", "15", "ffmpeg"]
    found.clear()
    assert process_priority.background_command(["ffmpeg"]) == ["ffmpeg"]


# ------------------------------------------------------------------------- ahead
class Library:
    """The Mac's library with a paired phone, and what is made ahead for it."""

    def __init__(self, service, folder: Path, tools: Tools, monkeypatch) -> None:  # noqa: F811
        self.service, self.media, self.ahead = service, service.media, service.media.ahead
        self.folder, self.tools = folder, tools
        self.idle = True
        service.api.config = SimpleNamespace(
            tools=SimpleNamespace(ffmpeg=str(tools.ffmpeg), ffprobe=str(tools.ffprobe))
        )
        monkeypatch.setattr(self.media, "_mac_idle", lambda: self.idle)
        monkeypatch.setattr(
            self.media, "episode_subtitles", lambda _id: {"schema": 1, "tokenized": True, "cues": []}
        )
        monkeypatch.setattr(iphone_ahead, "QUIET_SECONDS", 0.0)
        monkeypatch.setattr(iphone_ahead, "HOLD_SECONDS", 0.0)
        monkeypatch.setattr(
            iphone_ahead.disk_space, "volume_usage", lambda _path: (10**12, 5 * 10**11), raising=True
        )
        self.titles = 0
        with service.db.connect() as conn:
            conn.execute(
                "INSERT INTO iphone_devices(id,name,token_hash,revoked) VALUES('phone','iPhone','x',0)"
            )

    def title(self, *numbers: int, kind="Hi10P", status="CURRENT", progress=0, name="") -> dict[int, int]:
        """A title with these episodes ready: number -> episode id."""
        self.titles += 1
        media_id = 1000 + self.titles
        name = name or f"Show {self.titles}"
        ids = {}
        with self.service.db.connect() as conn:
            conn.execute(
                "INSERT INTO anime(media_id,title,status,progress,updated_at) VALUES(?,?,?,?,0)",
                (media_id, name, status, progress),
            )
            for number in numbers:
                video = self.folder / f"{name} - {number:02d} [{kind}].mkv"
                video.write_bytes(b"x" * (10 + number))
                subtitle = video.with_suffix(".srt")
                subtitle.write_text("1\n00:00:01,000 --> 00:00:02,000\nあ\n", encoding="utf-8")
                ids[number] = conn.execute(
                    "INSERT INTO episodes(media_id,title,episode,video_path,subtitle_path,state,updated_at) "
                    "VALUES(?,?,?,?,?,'ready',0)",
                    (media_id, "Ep", number, str(video), str(subtitle)),
                ).lastrowid
        return ids

    def play(self, episode: int, *, on="phone", days=0.0) -> None:
        """The episode was begun there so many days ago (as Statistics keep it)."""
        at = time.time() - days * 86400
        with self.service.db.connect() as conn:
            row = conn.execute("SELECT media_id,episode FROM episodes WHERE id=?", (episode,)).fetchone()
            item = f"{row['media_id']}:{row['episode']}"
            conn.execute(
                "INSERT OR IGNORE INTO consumption_media(media_uuid,kind,current_library_kind,current_library_id,"
                "created_at,updated_at) VALUES(?,'anime_episode','anime_episode',?,0,0)",
                (item, item),
            )
            conn.execute(
                "INSERT INTO consumption_sessions(session_id,device_id,activity_group_id,kind,primary_media_uuid,"
                "started_at_utc) VALUES(?,?,'g','anime',?,?)",
                (f"{item}@{at}@{on}", on, item, at),
            )

    def ask(self, episode: int, quality: str = "original") -> dict:
        """The phone asks for the episode and waits until it is ready."""
        self.media.prepare_episode(episode, quality=quality)
        return self.wait(episode, quality=quality)

    def wait(self, episode: int, state: str = "ready", quality: str = "original") -> dict:
        deadline = time.monotonic() + 30
        while (value := self.media.episode(episode, quality=quality))["state"] != state:
            assert time.monotonic() < deadline, value
            time.sleep(0.02)
        return value

    def on_phone(self, *episodes: int, days: float = 0.0) -> None:
        moment = int((time.time() - days * 86400) * 1000)
        with self.service.db.connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO iphone_inventory(device,idiom,body,reported_at) VALUES('phone','phone',?,?)",
                (json.dumps({"episodes": list(episodes)}), moment),
            )

    def wanted(self) -> list[tuple[int, str]]:
        plan = self.ahead.wanted(
            self.ahead._asks(time.time()), iphone_ahead.episodes_on_devices(self.service.db)
        )
        return [(item.episode_id, item.quality) for item in plan]

    def settle(self) -> None:
        """Everything that is wanted is made."""
        for _ in range(20):
            if not self.ahead.check():
                return
        raise AssertionError("still making copies")

    def prepared(self) -> set[int]:
        with self.service.db.connect() as conn:
            rows = conn.execute("SELECT source FROM iphone_prepared WHERE source LIKE 'video:%'").fetchall()
        return {int(row["source"].split(":")[1]) for row in rows}

    def in_background(self) -> list[str]:
        """The files a copy was made of behind everything else."""
        return [
            Path(call["argv"][call["argv"].index("-i") + 1]).name
            for call in self.tools.calls()
            if call["behind"]
        ]


@pytest.fixture
def library(service, tmp_path, tools, monkeypatch) -> Library:  # noqa: F811
    folder = tmp_path / "library"
    folder.mkdir()
    return Library(service, folder, tools, monkeypatch)


def test_the_episode_after_the_next_is_made_once_the_one_before_it_was_begun(library) -> None:
    show = library.title(*range(1, 7))
    library.play(show[1])
    library.on_phone(show[1], show[2])  # two at a time
    assert library.wanted() == [(show[3], "original")]
    library.settle()
    assert library.prepared() == {show[3]}
    assert library.in_background() == ["Show 1 - 03 [Hi10P].mkv"]
    # The phone gets it at once; the one after it waits until 2 is begun.
    assert library.media.prepare_episode(show[3])["state"] == "ready"
    library.on_phone(show[1], show[2], show[3])
    library.settle()
    assert library.prepared() == {show[3]}
    library.play(show[2])
    library.settle()
    assert library.prepared() == {show[3], show[4]}


def test_nothing_is_made_while_no_phone_plays_or_takes_episodes(library) -> None:
    show = library.title(1, 2, 3)
    library.settle()
    library.play(show[1], on="mac")
    library.settle()
    assert library.tools.calls() == []
    with library.service.db.connect() as conn:
        conn.execute("DELETE FROM iphone_devices")
    library.play(show[1], on="phone")
    library.settle()  # paired no more
    assert library.tools.calls() == []


def test_a_video_that_is_only_copied_is_never_made_ahead(library) -> None:
    copied = library.title(*range(1, 5), kind="8bit")
    library.play(copied[1])
    library.on_phone(copied[1])
    library.settle()
    assert library.tools.calls() == []
    # A smaller copy is always a re-encode: made ahead in the quality the phone takes.
    library.ask(copied[2], quality="smaller")
    library.on_phone(copied[1], copied[2])
    assert library.wanted() == [(copied[3], "smaller")]


def test_as_many_as_fit_the_likeliest_first(library, monkeypatch) -> None:
    lately, before = library.title(1, 2, 3), library.title(1, 2, 3)
    library.play(before[1], days=3)
    library.play(lately[1])
    library.on_phone(lately[1], before[1])
    sizes = dict.fromkeys(lately.values(), 1000) | dict.fromkeys(before.values(), 1000)
    monkeypatch.setattr(library.media, "copy_bytes", lambda episode, _quality: sizes[episode])
    ids = lambda: [episode for episode, _quality in library.wanted()]  # noqa: E731
    assert ids() == [lately[2], before[2], lately[3], before[3]]
    monkeypatch.setattr(iphone_ahead, "BYTES", 2500)
    assert ids() == [lately[2], before[2]]
    # A film that does not fit leaves the room to the next ones.
    sizes[lately[2]] = 9000
    assert ids() == [before[2], lately[3]]
    assert any("EVENT iphone.ahead plan=" in line for line in library.service.api.logger.lines)


def test_an_unlikely_one_is_not_made(library) -> None:
    show = library.title(1, 2, 3)
    library.play(show[1], days=12)
    library.on_phone(show[1])
    assert library.wanted() == [(show[2], "original")]  # 0.17
    library.service.db.set_state(iphone_ahead._STATE, "{}")
    with library.service.db.connect() as conn:
        conn.execute("UPDATE consumption_sessions SET started_at_utc=started_at_utc-86400*3")
    assert library.wanted() == []  # 0.11


def test_it_waits_for_the_mac_the_phone_and_free_space(library, monkeypatch) -> None:
    show = library.title(1, 2)
    library.play(show[1])
    library.ask(show[1])
    library.on_phone(show[1])
    library.idle = False  # a video in mpv, energy saving, heat
    assert library.ahead.check() is False
    library.idle = True
    library.service.api.safe_mode = SimpleNamespace(active=True)
    assert library.ahead.check() is False
    library.service.api.safe_mode.active = False
    library.media.video_jobs[99] = {"state": "preparing"}  # a phone waits for another copy
    assert library.ahead.check() is False
    library.media.video_jobs.clear()
    monkeypatch.setattr(iphone_ahead, "QUIET_SECONDS", 60.0)  # it may ask for the next one now
    assert library.ahead.check() is False
    monkeypatch.setattr(iphone_ahead, "QUIET_SECONDS", 0.0)
    monkeypatch.setattr(iphone_ahead.disk_space, "volume_usage", lambda _path: (10**12, 5 * 10**10))
    assert library.ahead.check() is False  # 5 % of the disk stay free
    assert library.prepared() == {show[1]}
    monkeypatch.setattr(iphone_ahead.disk_space, "volume_usage", lambda _path: (10**12, 10**11))
    assert library.ahead.check() is True
    assert library.prepared() == {show[1], show[2]}


def test_nothing_is_looked_up_again_until_something_changes(library, monkeypatch) -> None:
    show = library.title(1, 2, 3)
    library.play(show[1])
    library.settle()
    listed = []
    anime = library.media.anime
    monkeypatch.setattr(library.media, "anime", lambda: listed.append(1) or anime())
    library.settle()
    library.settle()
    assert listed == []
    library.play(show[2])
    library.settle()
    assert listed


def _in_thread(library: Library) -> threading.Thread:
    """The look of the background thread, held in the middle of a copy by the gate."""
    library.tools.gate.touch()
    before = len(library.tools.calls())
    thread = threading.Thread(target=library.settle)
    thread.start()
    deadline = time.monotonic() + 20
    while len(library.tools.calls()) == before or library.ahead._current is None:
        assert time.monotonic() < deadline
        time.sleep(0.01)
    return thread


def _begun(library: Library) -> dict[int, int]:
    """A title of two episodes, the first one begun on the phone: the second is made ahead."""
    show = library.title(1, 2)
    library.play(show[1])
    library.ask(show[1])
    library.on_phone(show[1])
    return show


def test_the_phone_does_not_see_what_nobody_asked_for(library) -> None:
    show = _begun(library)
    library.tools.write(hold=50)
    thread = _in_thread(library)
    state = library.media.episode(show[2])
    listed = {item["id"]: item for item in library.media.episodes()["items"]}
    library.tools.gate.unlink()
    thread.join(20)
    assert state["state"] == "idle" and listed[show[2]]["preparing"] is False
    assert library.media.episode(show[2])["state"] == "ready"


def test_the_phone_asking_for_it_early_has_it_at_full_speed(library) -> None:
    show = _begun(library)
    library.tools.write(hold=30)
    thread = _in_thread(library)
    while library.ahead._current.job["progress"] < 0.3:
        time.sleep(0.01)
    library.tools.write()  # the next run is not held
    assert library.media.prepare_episode(show[2])["state"] == "preparing"
    ready = library.wait(show[2])
    thread.join(20)
    calls = library.tools.calls()
    assert [call["behind"] for call in calls] == [False, True, False]
    # The one called off tidies up its own partial file, not the one being written by then.
    assert calls[1]["argv"][-1] != calls[2]["argv"][-1]
    copy = library.media._prepared_video(show[2])
    assert Path(copy["path"]).read_bytes() == b"copy of Show 1 - 02 [Hi10P].mkv" and ready["video"]
    assert not list((library.service.root / "video").glob("*.part.mp4"))


def test_the_phone_asking_when_it_is_nearly_done_waits_for_that_one(library) -> None:
    show = _begun(library)
    library.tools.write(hold=90)
    thread = _in_thread(library)
    while library.ahead._current.job["progress"] < 0.9:
        time.sleep(0.01)
    state = library.media.prepare_episode(show[2])
    assert state["state"] == "preparing" and state["progress"] >= 0.9
    # Another phone's episode, or a video opened meanwhile, does not take it away any more.
    library.ahead.give_way(77, encodes=True)
    library.idle = False
    library.tools.gate.unlink()
    library.wait(show[2])
    thread.join(20)
    assert [call["behind"] for call in library.tools.calls()] == [False, True]


def test_a_phone_that_needs_the_encoder_goes_first(library) -> None:
    show, other = _begun(library), library.title(1, status="PLANNING")
    library.tools.write(hold=50)
    thread = _in_thread(library)
    library.tools.write()
    library.ask(other[1])
    thread.join(20)
    assert library.prepared() == {show[1], other[1]}
    library.settle()  # made again once the phone has its episode
    assert library.prepared() == {show[1], show[2], other[1]}
    assert [call["behind"] for call in library.tools.calls()] == [False, True, False, True]


def test_a_copy_that_only_copies_the_video_leaves_it_alone(library) -> None:
    show, copied = _begun(library), library.title(1, status="PLANNING", kind="8bit")
    library.media.encodes(copied[1], "original", wait=True)  # its sizes are in the phone's list
    library.tools.write(hold=50)
    thread = _in_thread(library)
    library.tools.write()
    library.ask(copied[1])
    assert library.ahead._current is not None
    library.tools.gate.unlink()
    thread.join(20)
    assert library.prepared() == {show[1], show[2], copied[1]}
    assert [call["behind"] for call in library.tools.calls()] == [False, True, False]


def test_a_video_opened_on_the_mac_ends_it(library) -> None:
    show = _begun(library)
    library.tools.write(hold=50)
    thread = _in_thread(library)
    library.idle = False
    library.tools.gate.unlink()
    thread.join(20)
    assert library.prepared() == {show[1]}
    library.idle = True
    library.settle()
    assert library.prepared() == {show[1], show[2]}


def test_a_file_that_cannot_be_prepared_is_not_tried_again_and_not_shown(library) -> None:
    show = library.title(1, 2, 3)
    library.play(show[1])
    library.on_phone(show[1])
    library.tools.write(broken=("- 02 ",))
    library.settle()
    library.ahead._settled = None
    library.settle()
    # Once in both ways, then the next episode.
    assert len([name for name in library.in_background() if "- 02 " in name]) <= 2
    assert library.prepared() == {show[3]}
    assert library.media.episode(show[2])["state"] == "idle"


def test_a_file_that_changes_while_it_is_prepared_does_not_keep_the_mac_busy(library, monkeypatch) -> None:
    _begun(library)
    sha256 = library.service.file_sha256

    def changed_meanwhile(path):
        with next(library.folder.glob("*- 02 *.mkv")).open("ab") as video:
            video.write(b"more")
        return sha256(path)

    monkeypatch.setattr(library.service, "file_sha256", changed_meanwhile)
    library.settle()
    assert len(library.in_background()) == 1


def test_turning_the_phone_access_off_ends_it(library, monkeypatch) -> None:
    show = _begun(library)
    library.tools.write(hold=50)
    library.tools.gate.touch()
    monkeypatch.setattr(iphone_ahead, "CHECK_SECONDS", 0.01)
    library.ahead.start()
    library.ahead.start()  # one thread
    deadline = time.monotonic() + 20
    while len(library.tools.calls()) < 2:
        assert time.monotonic() < deadline
        time.sleep(0.01)
    thread = library.ahead._thread
    library.ahead.stop()
    thread.join(20)
    assert not thread.is_alive() and library.prepared() == {show[1]}
    library.tools.gate.unlink()
    library.ahead.start()  # and on again
    while library.prepared() != {show[1], show[2]}:
        assert time.monotonic() < deadline + 20
        time.sleep(0.02)
    library.ahead.stop()
