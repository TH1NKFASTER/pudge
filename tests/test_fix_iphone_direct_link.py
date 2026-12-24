"""Episodes straight from the Mac's Wi-Fi to the iPhone's, past the router (pudge/iphone_direct.py).

Both on one 2.4 GHz router, a 700 MB episode took 15 minutes: every byte is on the air twice.
"""

from __future__ import annotations

import http.client
import json
import os
import socket
import ssl
import time
import uuid
from types import SimpleNamespace

import pytest

from pudge import iphone_direct
from pudge.database import Database
from test_iphone_audio_repository import allowed


class _Log:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def info(self, text: str, *args) -> None:
        self.lines.append(text % args if args else text)

    warning = info


class _Advert:
    """Bonjour on the peer-to-peer interface: nothing leaves this computer in a test."""

    made: list["_Advert"] = []
    says: int | None = 0

    def __init__(self, name: str, port: int) -> None:
        self.name, self.port, self.closed = name, port, False
        _Advert.made.append(self)

    def answer(self) -> int | None:
        return _Advert.says

    def close(self) -> None:
        self.closed = True


def _until(condition, seconds: float = 10.0) -> bool:
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        time.sleep(0.02)
    return bool(condition())


@pytest.fixture
def mac(tmp_path, monkeypatch):
    """A running phone server on a Mac with the radio, one paired phone, one file of 3 MB."""
    from pudge.iphone_http import start_iphone_server
    from pudge.iphone_service import IPhoneService

    local = "::1"
    try:
        with socket.socket(socket.AF_INET6, socket.SOCK_STREAM) as probe:
            probe.bind((local, 0))
    except OSError:  # a container without IPv6
        local = "127.0.0.1"
        monkeypatch.setattr(iphone_direct.DirectServer, "address_family", socket.AF_INET)
        monkeypatch.setattr(iphone_direct.DirectServer, "everywhere", local)
    monkeypatch.setattr(iphone_direct, "available", lambda: True)
    monkeypatch.setattr(iphone_direct, "over_the_air", lambda _request: True)
    monkeypatch.setattr(iphone_direct, "Advert", _Advert)
    monkeypatch.setattr(iphone_direct, "_LOOKS_SECONDS", 0.02)
    _Advert.made, _Advert.says = [], 0
    service = IPhoneService(Database(tmp_path / "db.sqlite"), tmp_path / "mobile")
    service.api = SimpleNamespace(logger=_Log())
    folder = service.root / "video"
    folder.mkdir(parents=True)
    data = os.urandom(3 * 1024 * 1024)
    path = folder / "copy.mp4"
    path.write_bytes(data)
    sha, resource = service.file_sha256(path), str(uuid.uuid4())
    with service.db.connect() as conn:
        conn.execute("INSERT INTO iphone_resources VALUES(?,?,?,?)", (resource, sha, len(data), str(path)))
    server, thread, pin = start_iphone_server(service, host="127.0.0.1", port=0)
    invite = service.invite(f"https://127.0.0.1:{server.server_port}", pin)
    token = allowed(
        service,
        {
            "invitation": invite["invitation"],
            "deviceId": str(uuid.uuid4()),
            "attemptId": str(uuid.uuid4()),
            "name": "Phone",
        },
    )["token"]
    tls = ssl.create_default_context(cafile=str(service.root / "tls-cert.pem"))
    tls.check_hostname = False

    def ask(port: int, method: str, route: str, *, body=None, host=local, headers=None, signed=True):
        connection = http.client.HTTPSConnection(host, port, context=tls, timeout=10)
        try:
            sent = {"Authorization": f"Bearer {token}"} if signed else {}
            connection.request(
                method, route, None if body is None else json.dumps(body), {**sent, **(headers or {})}
            )
            answer = connection.getresponse()
            return answer.status, dict(answer.getheaders()), answer.read()
        finally:
            connection.close()

    def opened() -> dict:
        status, _headers, answer = ask(
            server.server_port, "POST", "/api/v2/direct", body={}, host="127.0.0.1"
        )
        assert status == 200
        return json.loads(answer)

    yield SimpleNamespace(
        service=service,
        server=server,
        ask=ask,
        opened=opened,
        data=data,
        sha=sha,
        token=token,
        tls=tls,
        local=local,
        file=f"/api/v2/resources/{resource}/content?sha256={sha}",
        lines=service.api.logger.lines,
    )
    server.shutdown()
    server.wait_for_requests(timeout=5)
    server.server_close()
    thread.join(5)


def _refuses(mac, port: int) -> bool:
    try:
        socket.create_connection((mac.local, port), timeout=2).close()
    except OSError:
        return True
    return False


def _reading(mac, port: int) -> ssl.SSLSocket:
    """A phone in the middle of the file."""
    connection = mac.tls.wrap_socket(socket.create_connection((mac.local, port), timeout=10))
    connection.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 16 * 1024)
    connection.sendall(
        f"GET {mac.file} HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer {mac.token}\r\n\r\n".encode()
    )
    assert connection.recv(12) == b"HTTP/1.1 200"
    return connection


def test_a_phone_gets_a_file_and_its_rest_over_the_direct_link(mac) -> None:
    link = mac.opened()
    assert link["type"] == "_pudge-direct._tcp" and link["port"] != mac.server.server_port
    assert [(advert.name, advert.port) for advert in _Advert.made] == [(link["name"], link["port"])]
    # The random name says nothing about which Mac this is.
    assert mac.service.server_id not in link["name"]
    assert mac.opened() == link  # open already: the same one

    status, headers, body = mac.ask(link["port"], "GET", mac.file)
    assert (status, body) == (200, mac.data) and headers["ETag"] == f'"{mac.sha}"'
    # A download cut on the router's way goes on here from the bytes the phone has.
    status, headers, body = mac.ask(
        link["port"],
        "GET",
        mac.file,
        headers={"Range": "bytes=1000000-", "If-Range": f'"{mac.sha}"', "Connection": "close"},
    )
    assert (status, body) == (206, mac.data[1_000_000:])
    assert headers["Content-Range"] == f"bytes 1000000-{len(mac.data) - 1}/{len(mac.data)}"

    def done() -> list[str]:
        return [line for line in mac.lines if line.startswith("EVENT iphone.transfer done")]

    assert _until(lambda: len(done()) == 2)
    assert all(line.endswith(" way=direct") for line in done())


def test_the_files_of_a_book_come_over_one_connection(mac) -> None:
    port = mac.opened()["port"]
    kept = http.client.HTTPSConnection(mac.local, port, context=mac.tls, timeout=10)
    kept.connect()
    line = kept.sock
    for first in (0, 2_000_000, len(mac.data) - 1):
        headers = {"Authorization": f"Bearer {mac.token}", "Range": f"bytes={first}-"}
        kept.request("GET", mac.file, headers=headers)
        answer = kept.getresponse()
        assert (answer.status, answer.getheader("Connection")) == (206, None)
        assert answer.read() == mac.data[first:]
        assert kept.sock is line  # not closed behind the file
    kept.close()


def test_a_file_begun_on_the_direct_link_ends_with_ios_over_the_router(mac) -> None:
    """An audiobook: iOS downloads it, and gets the rest of what came directly as a file of its own."""
    port = mac.opened()["port"]
    _status, _headers, begun = mac.ask(port, "GET", mac.file, headers={"Range": "bytes=0-1999999"})
    route = mac.file + "&from=2000000"
    status, headers, rest = mac.ask(mac.server.server_port, "GET", route, host="127.0.0.1")
    assert status == 200 and headers["ETag"] == f'"{mac.sha}-2000000"'
    assert begun + rest == mac.data


def test_only_files_of_a_paired_phone_go_over_it(mac) -> None:
    port = mac.opened()["port"]
    for method, route, body in (
        ("GET", "/api/v2/capabilities", None),
        ("GET", "/api/v2/catalog", None),
        ("GET", "/api/v2/media/episodes/1", None),
        ("POST", "/api/v2/pair", {"invitation": "x"}),
        ("POST", "/api/v2/direct", {}),
        ("PUT", mac.file, None),
    ):
        assert mac.ask(port, method, route, body=body)[0] == 404, route
    assert mac.ask(port, "GET", mac.file, signed=False)[0] == 401


def test_the_mac_says_whether_it_has_the_link(mac, monkeypatch) -> None:
    from pudge.iphone_http import start_iphone_server

    def capabilities(server) -> list[str]:
        answer = mac.ask(server.server_port, "GET", "/api/v2/capabilities", host="127.0.0.1")
        return json.loads(answer[2])["capabilities"]

    assert "direct-link" in capabilities(mac.server)
    monkeypatch.setattr(iphone_direct, "available", lambda: False)
    without, thread, _pin = start_iphone_server(mac.service, host="127.0.0.1", port=0)
    try:
        assert "direct-link" not in capabilities(without)
        asked = mac.ask(without.server_port, "POST", "/api/v2/direct", body={}, host="127.0.0.1")
        assert asked[0] == 404
    finally:
        without.shutdown()
        without.server_close()
        thread.join(5)


def test_a_connection_of_the_network_is_closed_before_tls(mac, monkeypatch) -> None:
    port = mac.opened()["port"]
    # Its port is open on every interface: only what came directly from the other device is served.
    monkeypatch.undo()
    with socket.create_connection((mac.local, port), timeout=5) as plain:
        plain.settimeout(5)
        try:
            assert plain.recv(1) == b""
        except ConnectionResetError:
            pass


@pytest.mark.parametrize(
    ("interface", "served"), [("awdl0", True), ("llw0", True), ("en0", False), ("utun4", False)]
)
def test_the_interface_decides(monkeypatch, interface, served) -> None:
    monkeypatch.setattr(iphone_direct.socket, "if_indextoname", lambda _index: interface)
    request = SimpleNamespace(getsockname=lambda: ("fe80::1", 1, 0, 9))
    assert iphone_direct.over_the_air(request) is served


def test_it_closes_when_nobody_uses_it_and_opens_under_another_name(mac, monkeypatch) -> None:
    first = mac.opened()
    monkeypatch.setattr(iphone_direct, "IDLE_SECONDS", 0.3)
    reading = _reading(mac, first["port"])
    time.sleep(0.8)
    assert not _Advert.made[0].closed, "a phone is still reading"
    reading.close()
    assert _until(lambda: _Advert.made[0].closed and _refuses(mac, first["port"]))
    second = mac.opened()
    assert second["name"] != first["name"]
    assert any(line.startswith("EVENT iphone.direct closed") for line in mac.lines)


def test_what_macos_does_not_advertise_is_closed(mac) -> None:
    _Advert.says = -65570  # no permission for the local network
    port = mac.opened()["port"]
    assert _until(lambda: _refuses(mac, port))
    assert any("bonjour=-65570" in line for line in mac.lines)


def test_it_ends_with_the_access_of_the_phone_and_with_the_server(mac) -> None:
    port = mac.opened()["port"]
    reading = _reading(mac, port)
    # Access turned off (or Pudge quits): the listener goes with the server.
    mac.server.shutdown()
    assert mac.server.wait_for_requests(timeout=5)
    assert _Advert.made[0].closed and _refuses(mac, port)
    reading.close()
    # A phone that asks for it in that moment does not open it again.
    mac.server.closing = True
    with pytest.raises(OSError):
        mac.server.direct.open()


def test_a_revoked_phone_is_cut_off(mac) -> None:
    port = mac.opened()["port"]
    reading = _reading(mac, port)
    device = mac.service.authenticate(mac.token)
    assert mac.server.close_requests(device) == 1
    reading.close()
    assert _until(lambda: mac.server.direct.close_requests(device) == 0)
