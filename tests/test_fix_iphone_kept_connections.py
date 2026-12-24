"""The iPhone does not send a request on a connection the Mac is closing.

The Mac closes a connection 5 seconds after its last answer. iOS kept it for longer and sent the
next POST on it in that moment: "The network connection was lost", a few syncs a day and the first
search for the direct way (iOS repeats only GETs by itself).
"""

from __future__ import annotations

import http.client
import re
import ssl

import pytest

from pudge import iphone_http
from pudge.database import Database
from pudge.iphone_service import IPhoneService


@pytest.fixture
def ask(tmp_path):
    service = IPhoneService(Database(tmp_path / "db.sqlite"), tmp_path / "mobile")
    server, thread, _pin = iphone_http.start_iphone_server(service, host="127.0.0.1", port=0)
    tls = ssl.create_default_context(cafile=str(service.root / "tls-cert.pem"))
    tls.check_hostname = False
    connection = http.client.HTTPSConnection("127.0.0.1", server.server_port, context=tls, timeout=10)

    def request(route: str, **headers: str) -> http.client.HTTPResponse:
        connection.request("GET", route, headers=headers)
        answer = connection.getresponse()
        answer.read()
        return answer

    yield request
    connection.close()
    server.shutdown()
    server.server_close()
    thread.join(5)


def test_the_phone_hears_that_a_connection_ends_before_it_does(ask) -> None:
    for _ in range(2):  # the second one comes on the kept connection
        answer = ask("/api/v2/capabilities")
        said = re.fullmatch(r"timeout=(\d+)", answer.getheader("Keep-Alive") or "")
        assert answer.status == 200 and said
        # Room for an answer that takes a while over a bad Wi-Fi.
        assert int(said.group(1)) <= iphone_http._IDLE_TIMEOUT - 2


@pytest.mark.parametrize(
    ("route", "headers", "status"),
    [("/api/v2/nothing", {}, 401), ("/api/v2/capabilities", {"Connection": "close"}, 200)],
)
def test_the_last_answer_of_a_connection_says_nothing_of_the_kind(ask, route, headers, status) -> None:
    answer = ask(route, **headers)
    assert answer.status == status and answer.getheader("Keep-Alive") is None
