"""Small things the reviews of the phone's server had left: a paired phone back after an hour kept out
by strangers, a guessed pairing code taking the library's write lock, the token of an allowed phone
given again for ever, and a file that cannot be read answered with a 200 that breaks off."""

from __future__ import annotations

import http.client
import socket
import sqlite3
import ssl
import time
from contextlib import closing

import pytest

from pudge.iphone_service import PairingRefused
from test_fix_iphone_connection_slots_and_bonjour import (
    _as_hosts,
    _capabilities,
    _connect_as,
    _server,
    _stop,
)
from test_fix_iphone_pairing_confirmation import _approved_token, _big_resource, _request
from test_iphone_audio_repository import service  # noqa: F401


def _held(server, hosts, *counts: int) -> list[socket.socket]:
    sockets = []
    for number, count in enumerate(counts, start=2):
        sockets += [_connect_as(hosts, server.server_port, f"127.0.0.{number}") for _ in range(count)]
    deadline = time.monotonic() + 30
    while len(server._active_requests) < sum(counts) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert len(server._active_requests) == sum(counts)
    return sockets


def test_a_phone_the_mac_no_longer_knows_gets_a_place_from_the_address_that_holds_most() -> None:
    server, thread = _server(max_connections=24, max_client_connections=8, max_unknown_connections=10)
    sockets = []
    try:
        hosts = _as_hosts(server)
        sockets = _held(server, hosts, 7, 3)
        assert _capabilities(hosts, server.server_port, "127.0.0.40") == 200
        sockets[0].settimeout(5)
        assert sockets[0].recv(1) == b""  # the oldest one of the address with seven
        for sock in sockets[7:]:
            sock.settimeout(0.05)
            with pytest.raises(TimeoutError):
                sock.recv(1)  # the other address keeps its three
    finally:
        for sock in sockets:
            sock.close()
        _stop(server, thread)


def test_addresses_with_a_place_or_two_each_keep_them() -> None:
    server, thread = _server(max_connections=24, max_client_connections=8, max_unknown_connections=4)
    sockets = []
    try:
        hosts = _as_hosts(server)
        sockets = _held(server, hosts, 1, 1, 1, 1)
        assert _capabilities(hosts, server.server_port, "127.0.0.40") != 200
    finally:
        for sock in sockets:
            sock.close()
        _stop(server, thread)


def test_a_guessed_code_and_a_phone_asking_again_take_no_write_lock(service):  # noqa: F811
    invite = service.invite("https://192.168.1.20:8766", "0" * 64)
    waiting = _request(invite)
    service.pair(waiting)
    with closing(sqlite3.connect(service.db.path, isolation_level=None)) as writer:
        writer.execute("BEGIN IMMEDIATE")  # somebody writes to the library for a long time
        began = time.monotonic()
        with pytest.raises(PairingRefused, match="Unknown"):
            service.pair({**waiting, "invitation": "x" * 40})
        assert service.pair(waiting)["status"] == "pending"
        assert time.monotonic() - began < 2
        writer.execute("ROLLBACK")


def test_the_token_is_given_again_for_a_while_only(service, monkeypatch):  # noqa: F811
    invite = service.invite("https://192.168.1.20:8766", "0" * 64)
    request = _request(invite)
    service.pair(request)
    service.approve_pairing(request["deviceId"])
    token = service.pair(request)["token"]
    # The answer was lost on the way: the phone asks once more.
    monkeypatch.setattr("pudge.iphone_service.now_ms", lambda: invite["expiresAt"] + 9 * 60_000)
    assert service.pair(request)["token"] == token
    monkeypatch.setattr("pudge.iphone_service.now_ms", lambda: invite["expiresAt"] + 11 * 60_000)
    with pytest.raises(PairingRefused, match="expired"):
        service.pair(request)
    assert service.authenticate(token) == request["deviceId"]  # the phone itself stays paired


def test_a_file_that_cannot_be_read_is_an_error_not_a_cut_download(service, monkeypatch):  # noqa: F811
    from pudge.iphone_http import start_iphone_server

    server, thread, pin = start_iphone_server(service, host="127.0.0.1", port=0)
    try:
        device, token = _approved_token(service, service.invite("https://127.0.0.1", pin))
        route, size = _big_resource(service, device, size=1024 * 1024)
        real = service.resource
        gone = service.root / "gone.bin"
        monkeypatch.setattr(service, "resource", lambda *_args: gone)
        context = ssl.create_default_context(cafile=str(service.root / "tls-cert.pem"))
        context.check_hostname = False

        def get() -> tuple[int, int]:
            with closing(
                http.client.HTTPSConnection("127.0.0.1", server.server_port, context=context, timeout=10)
            ) as connection:
                connection.request("GET", route, headers={"Authorization": "Bearer " + token})
                response = connection.getresponse()
                return response.status, len(response.read())

        assert get()[0] == 503
        monkeypatch.setattr(service, "resource", real)
        assert get() == (200, size)
    finally:
        _stop(server, thread)
