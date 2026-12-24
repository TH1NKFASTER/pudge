"""Pudge's servers start without asking DNS for a host name.

http.server.HTTPServer asks for the name of its address when it starts (socket.getfqdn). Nobody
reads that name, and where DNS does not answer (GitHub's Macs, a network without internet) it took
35 seconds: the window's page server and the phone's server started that much later, once a process.
"""

from __future__ import annotations

import socket
from http.server import BaseHTTPRequestHandler
from types import SimpleNamespace

import pytest

from pudge import iphone_direct
from pudge.iphone_http import IPhoneHTTPServer
from pudge.web_app import _AssetServer


@pytest.fixture(autouse=True)
def no_dns(monkeypatch):
    def asked(*args):
        raise AssertionError(f"a server asked for a host name: {args}")

    for name in ("getfqdn", "gethostbyaddr", "gethostname"):
        monkeypatch.setattr(socket, name, asked)


def _starts(server) -> None:
    try:
        host, port = server.server_address[:2]
        assert port > 0 and (server.server_name, server.server_port) == (host, port)
        socket.create_connection((host, port), timeout=10).close()
    finally:
        server.server_close()


def test_the_page_server_of_the_window() -> None:
    _starts(_AssetServer(("127.0.0.1", 0), BaseHTTPRequestHandler))


def test_the_servers_for_phones(monkeypatch) -> None:
    main = IPhoneHTTPServer(("127.0.0.1", 0), SimpleNamespace())
    monkeypatch.setattr(iphone_direct.DirectServer, "address_family", socket.AF_INET)  # no IPv6 in containers
    monkeypatch.setattr(iphone_direct.DirectServer, "everywhere", "127.0.0.1")
    _starts(iphone_direct.DirectServer(main))
    _starts(main)
