"""An episode download goes on while Pudge is not in front on the iPhone or iPad.

iOS suspends Pudge 30 seconds after another app came to the front, and the download stopped with
it. The rest of the file is handed to iOS (a background URLSession), which resumes a cut
connection by itself with byte ranges counted from the start of what was asked for. A request
with a Range of its own would come back stitched wrong, so the Mac answers ``?from=<byte>`` with
the rest of the file as a file of its own.

The episodes waiting behind that download are handed over too, before the Mac has prepared them:
``GET media/episodes/<id>/content`` answers with the episode's copy once there is one.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import ssl
import threading
import time
import uuid
from collections.abc import Iterator
from types import SimpleNamespace

import pytest

from pudge.database import Database
from pudge.iphone_http import query_number, start_iphone_server
from pudge.iphone_service import IPhoneService
from pudge.iphone_turns import Turns
from test_iphone_audio_repository import allowed, audio_manifest

CONTENT = bytes(range(256)) * 40


@pytest.fixture
def mac(tmp_path) -> Iterator[SimpleNamespace]:
    service = IPhoneService(Database(tmp_path / "db.sqlite"), tmp_path / "mobile")
    server, thread, pin = start_iphone_server(service, host="127.0.0.1", port=0)
    context = ssl.create_default_context(cafile=str(service.root / "tls-cert.pem"))
    context.check_hostname = False
    connections: list[http.client.HTTPSConnection] = []

    def connect() -> http.client.HTTPSConnection:
        connections.append(
            http.client.HTTPSConnection("127.0.0.1", server.server_port, context=context, timeout=20)
        )
        return connections[-1]

    device = {"deviceId": str(uuid.uuid4()), "attemptId": str(uuid.uuid4()), "name": "Phone"}
    device["invitation"] = service.invite(f"https://127.0.0.1:{server.server_port}", pin)["invitation"]
    token = allowed(service, device)["token"]

    def get(route: str, connection=None, **headers: str) -> tuple[int, dict[str, str], bytes]:
        fields = {"Authorization": "Bearer " + token, **{k.replace("_", "-"): v for k, v in headers.items()}}
        connection = connection or connect()
        connection.request("GET", route, headers=fields)
        response = connection.getresponse()
        return response.status, dict(response.getheaders()), response.read()

    try:
        yield SimpleNamespace(
            service=service, device=device["deviceId"], token=token, connect=connect, get=get
        )
    finally:
        for connection in connections:
            connection.close()
        server.shutdown()
        server.wait_for_requests(timeout=5)
        server.server_close()
        thread.join(5)


@pytest.fixture
def phone(mac: SimpleNamespace) -> SimpleNamespace:
    manifest = audio_manifest(CONTENT)
    part = manifest["parts"][0]
    plan = mac.service.begin_archive(mac.device, manifest)
    mac.service.archive_chunk(mac.device, plan["transferId"], part["resourceId"], 0, CONTENT)
    mac.service.commit_archive(mac.device, plan["transferId"])
    route = f"/api/v2/resources/{part['resourceId']}/content?sha256={part['sha256']}"
    connection = mac.connect()
    return SimpleNamespace(
        get=lambda more="", **headers: mac.get(route + more, connection, **headers),
        sha=part["sha256"],
        connection=connection,
    )


def test_the_rest_of_a_file_is_a_file_of_its_own(phone: SimpleNamespace) -> None:
    status, headers, body = phone.get("&from=1000")
    assert status == 200 and body == CONTENT[1000:]
    assert headers["Content-Length"] == str(len(CONTENT) - 1000)
    assert headers["ETag"] == f'"{phone.sha}-1000"' and headers["Accept-Ranges"] == "bytes"
    # iOS resumes it after 500 bytes: counted from the start of the rest, not of the file.
    status, headers, body = phone.get("&from=1000", Range="bytes=500-", If_Range=f'"{phone.sha}-1000"')
    rest = len(CONTENT) - 1000
    assert status == 206 and body == CONTENT[1500:]
    assert headers["Content-Range"] == f"bytes 500-{rest - 1}/{rest}"
    # Another rest of the same file is another file: the whole of it comes.
    status, _headers, body = phone.get("&from=1000", Range="bytes=500-", If_Range=f'"{phone.sha}-900"')
    assert status == 200 and body == CONTENT[1000:]


def test_the_whole_file_is_answered_as_before(phone: SimpleNamespace) -> None:
    for more in ("", "&from=", "&from=0"):
        status, headers, body = phone.get(more)
        assert status == 200 and body == CONTENT and headers["ETag"] == f'"{phone.sha}"'
    status, headers, body = phone.get(Range="bytes=100-", If_Range=f'"{phone.sha}"')
    assert status == 206 and body == CONTENT[100:]
    assert headers["Content-Range"] == f"bytes 100-{len(CONTENT) - 1}/{len(CONTENT)}"


def test_a_rest_past_the_end_is_refused(phone: SimpleNamespace) -> None:
    for start in (len(CONTENT), len(CONTENT) + 5):
        status, headers, body = phone.get(f"&from={start}")
        assert status == 416 and body == b"" and headers["Content-Range"] == "bytes */0"
    # The connection is still good, and a wrong number is an error, not the start of the file.
    assert phone.get("&from=10")[2] == CONTENT[10:]
    status, _headers, body = phone.get("&from=-5")
    assert status >= 400 and CONTENT[:20] not in body


@pytest.mark.parametrize("value", ["-1", "1.5", "0x10", "１", "9" * 19, "10 "])
def test_only_a_whole_number_is_an_offset(value: str) -> None:
    with pytest.raises(ValueError):
        query_number({"from": [value]}, "from")


def test_the_phone_is_told_that_the_mac_can(mac: SimpleNamespace) -> None:
    _status, _headers, body = mac.get("/api/v2/capabilities")
    assert {"resource-rest", "episode-content"} <= set(json.loads(body)["capabilities"])


@pytest.fixture
def episode(mac: SimpleNamespace, tmp_path, monkeypatch) -> SimpleNamespace:
    """An episode whose preparation takes until ``ready`` is set (``fails``: with that message)."""
    ready, started = threading.Event(), threading.Event()
    state = SimpleNamespace(ready=ready, started=started, fails="", sha=hashlib.sha256(CONTENT).hexdigest())

    def prepare(_source, folder, **_kwargs):
        started.set()
        assert ready.wait(20)
        if state.fails:
            raise RuntimeError(state.fails)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "copy.mp4").write_bytes(CONTENT)
        return {"path": folder / "copy.mp4", "durationMs": 1000}

    monkeypatch.setattr("pudge.iphone_media.prepare_video", prepare)
    mac.service.api = SimpleNamespace(logger=None)
    monkeypatch.setattr(mac.service.media, "episode_subtitles", lambda _id: {"cues": []})
    video = tmp_path / "Paper Lantern Street - 03.mkv"
    video.write_bytes(b"x")
    with mac.service.db.connect() as conn:
        state.id = conn.execute(
            "INSERT INTO episodes(title,episode,video_path,state,updated_at) VALUES('Ep',3,?,'ready',0)",
            (str(video),),
        ).lastrowid
    state.route = f"/api/v2/media/episodes/{state.id}/content"
    yield state
    ready.set()


def _later(call) -> tuple[threading.Thread, list]:
    answers: list = []
    thread = threading.Thread(target=lambda: answers.append(call()), daemon=True)
    thread.start()
    return thread, answers


def test_an_episode_asked_for_early_comes_when_it_is_prepared(mac, episode) -> None:
    thread, answers = _later(lambda: mac.get(episode.route + "?quality=original"))
    assert episode.started.wait(10)
    thread.join(1.2)
    assert thread.is_alive() and not answers
    episode.ready.set()
    thread.join(15)
    status, headers, body = answers[0]
    assert status == 200 and body == CONTENT
    # The edition is in the answer: the phone did not know it when it asked.
    assert headers["ETag"] == f'"{episode.sha}"' and headers["Content-Length"] == str(len(CONTENT))
    # iOS resumes it, and the phone asks for the rest of a part it has.
    status, _headers, body = mac.get(episode.route, Range="bytes=100-", If_Range=f'"{episode.sha}"')
    assert status == 206 and body == CONTENT[100:]
    status, headers, body = mac.get(f"{episode.route}?from=500&sha256={episode.sha}")
    assert status == 200 and body == CONTENT[500:] and headers["ETag"] == f'"{episode.sha}-500"'


def test_a_part_of_another_edition_gets_no_rest(mac, episode) -> None:
    episode.ready.set()
    status, _headers, body = mac.get(f"{episode.route}?from=500&sha256={'0' * 64}")
    assert status == 409 and CONTENT[500:600] not in body


def test_an_episode_that_cannot_be_prepared_says_why(mac, episode) -> None:
    episode.fails = "ffmpeg could not prepare the episode"
    episode.ready.set()
    status, _headers, body = mac.get(episode.route)
    assert status == 422 and json.loads(body)["error"] == episode.fails
    status, _headers, body = mac.get("/api/v2/media/episodes/987654/content")
    assert status == 422 and "no longer on the Mac" in json.loads(body)["error"]


def test_a_phone_that_went_away_is_not_waited_for(mac, episode) -> None:
    connection = mac.connect()
    connection.request("GET", episode.route, headers={"Authorization": "Bearer " + mac.token})
    assert episode.started.wait(10)
    server = mac.service.http_server
    assert not server.wait_for_requests(timeout=0.7)
    connection.close()
    # The request ends before the preparation does; the copy is prepared all the same.
    assert server.wait_for_requests(timeout=5)
    episode.ready.set()
    until = time.monotonic() + 10
    while mac.service.media.episode(episode.id)["state"] != "ready":
        assert time.monotonic() < until
        time.sleep(0.05)


def _run(
    turns: Turns, place: int, log: list, hold: threading.Event, wanted=lambda: True, gather: float = 0
) -> threading.Thread:
    def body() -> None:
        with turns.turn("phone", place, wanted, gather=gather) as mine:
            log.append((place, mine))
            if mine:
                hold.wait(10)

    thread = threading.Thread(target=body, daemon=True)
    thread.start()
    return thread


def _until(condition) -> None:
    until = time.monotonic() + 10
    while not condition():
        assert time.monotonic() < until
        time.sleep(0.005)


def test_the_queue_is_answered_one_after_another_in_its_order() -> None:
    turns, log = Turns(step=0.01), []
    holds = {place: threading.Event() for place in range(5)}
    threads = [_run(turns, 3, log, holds[3])]
    _until(lambda: log == [(3, True)])
    # iOS asks for the others in any order, and one of them is not wanted any more.
    gone = threading.Event()
    threads += [_run(turns, place, log, holds[place]) for place in (4, 1)]
    threads.append(_run(turns, 0, log, holds[0], wanted=lambda: not gone.is_set()))
    _until(lambda: len(turns._waiting["phone"]) == 3)
    with turns.turn("another phone", 0, lambda: True) as mine:
        assert mine and log == [(3, True)]
    gone.set()
    _until(lambda: (0, False) in log)
    for place in (3, 1, 4):
        holds[place].set()
    for thread in threads:
        thread.join(10)
    assert log == [(3, True), (0, False), (1, True), (4, True)]
    assert not turns._waiting and not turns._taken


def test_a_new_line_forms_before_the_first_of_it_goes(monkeypatch) -> None:
    """iOS asked for the fourth episode a moment before the second, and it was prepared first."""
    from pudge import iphone_turns

    clock = [100.0]
    monkeypatch.setattr(iphone_turns, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    turns, log = Turns(step=0.01), []
    holds = {place: threading.Event() for place in range(5)}
    threads = [_run(turns, 3, log, holds[3], gather=3)]
    _until(lambda: len(turns._waiting.get("phone", ())) == 1)
    clock[0] += 2.9
    threads.append(_run(turns, 1, log, holds[1], gather=3))
    _until(lambda: len(turns._waiting["phone"]) == 2)
    time.sleep(0.05)
    assert log == []
    clock[0] += 0.2
    _until(lambda: log == [(1, True)])
    # Later ones join the line that is there; the first of the queue never waits.
    threads.append(_run(turns, 2, log, holds[2], gather=3))
    _until(lambda: len(turns._waiting["phone"]) == 2)
    holds[1].set()
    _until(lambda: log[1:] == [(2, True)])
    holds[2].set()
    _until(lambda: log[2:] == [(3, True)])
    holds[3].set()
    for thread in threads:
        thread.join(10)
    with turns.turn("phone", 0, lambda: True, gather=3) as mine:
        assert mine
    assert not turns._waiting and not turns._taken and not turns._since


def test_a_turn_ends_with_what_goes_wrong_in_it() -> None:
    turns = Turns(step=0.01)
    with pytest.raises(OSError):
        with turns.turn("phone", 0, lambda: True):
            raise OSError("the phone went away")

    def refused() -> bool:
        raise PermissionError("revoked")

    with turns.turn("phone", 0, lambda: True):
        with pytest.raises(PermissionError):
            with turns.turn("phone", 1, refused):
                pass
    with turns.turn("phone", 2, lambda: False) as mine:
        assert mine  # nobody before it: asked nothing


def test_the_next_episode_is_prepared_while_one_is_sent(mac, episode, monkeypatch) -> None:
    """Sent one at a time; the one behind is only prepared meanwhile."""
    from pudge.iphone_http import IPhoneHandler

    episode.ready.set()
    sending, go_on, sent = threading.Event(), threading.Event(), []
    real = IPhoneHandler.send_content

    def send(handler, *args) -> None:
        sent.append(args[-1]["place"][0])
        sending.set()
        assert go_on.wait(20)
        real(handler, *args)

    monkeypatch.setattr(IPhoneHandler, "send_content", send)
    first, one = _later(lambda: mac.get(episode.route + "?place=0"))
    assert sending.wait(10)
    prepared = threading.Event()
    asked = mac.service.media.wait_for_video

    def wait(*args, **kwargs):
        try:
            return asked(*args, **kwargs)
        finally:
            prepared.set()

    monkeypatch.setattr(mac.service.media, "wait_for_video", wait)
    second, two = _later(lambda: mac.get(episode.route + "?place=1"))
    assert prepared.wait(10)
    second.join(0.7)
    assert second.is_alive() and sent == ["0"]
    go_on.set()
    first.join(15)
    second.join(15)
    assert sent == ["0", "1"] and one[0][2] == two[0][2] == CONTENT
