"""Tests never reach the aria2 of the user's own Pudge (its RPC port 6801 on the Mac running them).

Tests that built the window API or a torrent client with the default port connected to it and
sent requests with a token of their own. aria2 answers a wrong token late on purpose and spun
one core at 100 % meanwhile, as long as the suite ran; the suite itself took twice as long.
A connection there is refused now, as on a machine without aria2.
"""

from __future__ import annotations

import errno
import socket
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from network_isolation import install
from pudge.providers.aria2 import Aria2Client, Aria2Error


def _fake_socket_module():
    calls: list[tuple] = []

    class Socket:
        family = 2

        def connect(self, address):
            calls.append(("connect", address))

        def connect_ex(self, address):
            calls.append(("connect_ex", address))
            return 0

        def sendto(self, *args):
            calls.append(("sendto", args))
            return len(args[0])

    module = SimpleNamespace(
        socket=Socket,
        AF_UNIX=1,
        getaddrinfo=lambda *a: [],
        gethostbyname=lambda *a: "",
        gethostbyname_ex=lambda *a: (),
        gethostbyaddr=lambda *a: (),
    )
    install(module)
    return module, calls


@pytest.mark.parametrize("address", [("127.0.0.1", 6801), ("localhost", 6801), ("::1", 6801, 0, 0)])
def test_the_host_aria2_port_is_refused_before_the_socket(address) -> None:
    module, calls = _fake_socket_module()
    sock = module.socket()
    with pytest.raises(ConnectionRefusedError):
        sock.connect(address)
    assert sock.connect_ex(address) == errno.ECONNREFUSED
    assert calls == []
    sock.connect(("127.0.0.1", 46801))  # a port of a test's own server
    assert calls == [("connect", ("127.0.0.1", 46801))]


def test_the_real_socket_module_refuses_it_and_keeps_local_servers() -> None:
    with pytest.raises(ConnectionRefusedError):
        socket.create_connection(("127.0.0.1", 6801), timeout=0.5)
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
        with socket.create_connection(("127.0.0.1", port), timeout=2.0):
            pass


def test_a_client_with_the_default_port_fails_at_once(tmp_path: Path) -> None:
    client = Aria2Client(state_dir=tmp_path / "aria2", auto_start=False)
    try:
        assert client.rpc_port == 6801
        started = time.monotonic()
        assert client._rpc_port_held_by_stranger() is False  # nobody listens, as far as tests see
        with pytest.raises(Aria2Error):
            client._rpc_raw("aria2.getVersion")
        assert time.monotonic() - started < 2.0
    finally:
        client.close()
