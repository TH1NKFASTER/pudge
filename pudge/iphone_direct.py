"""Files straight from this Mac's Wi-Fi to the phone's, past the router (as AirDrop sends them).

Over the router a download is on the air twice, Mac to router and router to phone, on the same
channel: a 2.4 GHz router left an episode 1-2 MB/s. Apple's devices also talk to each other
directly (peer-to-peer Wi-Fi, the interface ``awdl0``). Only Bonjour and Network.framework reach
it, so a phone asks for it (POST /api/v2/direct): a second listener opens, advertised on that
interface alone under a random name, and closes once nobody has used it for a while, because the
radio changes channels for it and every other connection of the Mac pays a little.
"""

from __future__ import annotations

import ctypes
import re
import secrets
import select
import socket
import ssl
import sys
import threading
import time
from typing import Any
from urllib.parse import urlparse

from .iphone_http import IPhoneHandler, IPhoneHTTPServer, phone_logger

SERVICE = "_pudge-direct._tcp"
INTERFACE = "awdl0"
# <sys/socket.h>: macOS takes no connection over such an interface on a socket without it.
_SO_RECV_ANYIF = 0x1104
# The next episode of a queue is asked for within this time once the Mac has it.
IDLE_SECONDS = 90.0
_LOOKS_SECONDS = 1.0
_FILES = re.compile(r"/api/v2/(?:resources/[^/]+|media/episodes/[0-9]{1,18})/content")


def available() -> bool:
    """Whether this computer has such a radio."""
    try:
        return sys.platform == "darwin" and socket.if_nametoindex(INTERFACE) > 0
    except OSError:
        return False


def over_the_air(request: Any) -> bool:
    """The connection came directly from the other device (the port is open on every interface)."""
    try:
        return socket.if_indextoname(request.getsockname()[3]).startswith(("awdl", "llw"))
    except (OSError, IndexError):
        return False


class Advert:
    """The listener's Bonjour service. Asked of macOS by this process, not through ``dns-sd``: one
    left behind by a killed Pudge would keep the radio changing channels for good."""

    def __init__(self, name: str, port: int) -> None:
        reply = ctypes.CFUNCTYPE(
            None,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_int32,
            ctypes.c_char_p,
            ctypes.c_char_p,
            ctypes.c_char_p,
            ctypes.c_void_p,
        )
        lib = self._lib = ctypes.CDLL(None)
        lib.DNSServiceRegister.restype = ctypes.c_int32
        lib.DNSServiceRegister.argtypes = [
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_char_p,
            ctypes.c_char_p,
            ctypes.c_char_p,
            ctypes.c_char_p,
            ctypes.c_uint16,
            ctypes.c_uint16,
            ctypes.c_void_p,
            reply,
            ctypes.c_void_p,
        ]
        for function in (lib.DNSServiceRefSockFD, lib.DNSServiceProcessResult, lib.DNSServiceRefDeallocate):
            function.argtypes = [ctypes.c_void_p]
        lib.DNSServiceRefSockFD.restype = ctypes.c_int
        lib.DNSServiceProcessResult.restype = ctypes.c_int32
        lib.DNSServiceRefDeallocate.restype = None
        self._answer: int | None = None
        self._reply = reply(self._replied)  # ctypes frees a callback with its last reference
        self._ref = ctypes.c_void_p()
        error = lib.DNSServiceRegister(
            ctypes.byref(self._ref),
            0,
            socket.if_nametoindex(INTERFACE),
            name.encode(),
            SERVICE.encode(),
            b"local",
            None,
            socket.htons(port),
            0,
            None,
            self._reply,
            None,
        )
        if error:
            raise OSError(f"Bonjour error {error}")

    def _replied(self, _ref: Any, _flags: int, error: int, *_names: Any) -> None:
        self._answer = error

    def answer(self) -> int | None:
        """What macOS said of it so far: 0 once it is advertised, an error, None: nothing yet."""
        if self._answer is None:
            word = select.poll()
            word.register(self._lib.DNSServiceRefSockFD(self._ref), select.POLLIN)
            if word.poll(0):
                self._lib.DNSServiceProcessResult(self._ref)
        return self._answer

    def close(self) -> None:
        ref, self._ref = self._ref, ctypes.c_void_p()
        if ref:
            self._lib.DNSServiceRefDeallocate(ref)


class DirectHandler(IPhoneHandler):
    """Files of a paired phone, nothing else: the rest goes over the network it is paired on."""

    def run_request(self) -> None:
        if self.command == "GET" and _FILES.fullmatch(urlparse(self.path).path):
            super().run_request()
        else:
            self.json(404, {"error": "Unknown operation"})


class DirectServer(IPhoneHTTPServer):
    # The peer-to-peer interface has link-local IPv6 addresses only.
    address_family = socket.AF_INET6
    everywhere = "::"
    handler = DirectHandler
    way = " way=direct"

    def __init__(self, main: IPhoneHTTPServer) -> None:
        super().__init__((self.everywhere, 0), main.service)
        self.turns = main.turns
        self.name = "Pudge " + secrets.token_hex(6)
        self.advert: Any = None
        self.gone = threading.Event()

    def server_bind(self) -> None:
        if sys.platform == "darwin":
            self.socket.setsockopt(socket.SOL_SOCKET, _SO_RECV_ANYIF, 1)
        super().server_bind()

    def verify_request(self, request: Any, client_address: Any) -> bool:
        return over_the_air(request)


class DirectLink:
    """The direct listener of one phone server: open while phones use it."""

    def __init__(self, main: IPhoneHTTPServer, tls: ssl.SSLContext) -> None:
        self._main = main
        self._tls = tls
        self._lock = threading.Lock()
        self._server: DirectServer | None = None
        self._closed: DirectServer | None = None
        self._used = 0.0

    def _log(self, message: str, *values: Any) -> None:
        logger = phone_logger(self._main.service)
        if logger is not None:
            logger.info("EVENT iphone.direct " + message, *values)

    def open(self) -> dict[str, Any]:
        """Where a phone finds it: the open one, or a new one under a new name."""
        with self._lock:
            if self._main.closing:
                raise OSError("The phone server is closing")
            self._used = time.monotonic()
            server = self._server
            if server is None:
                server = self._server = self._start()
            return {"name": server.name, "type": SERVICE, "port": server.server_port}

    def _start(self) -> DirectServer:
        server = DirectServer(self._main)
        try:
            server.socket = self._tls.wrap_socket(
                server.socket, server_side=True, do_handshake_on_connect=False
            )
            server.advert = Advert(server.name, server.server_port)
        except BaseException:
            server.server_close()
            raise
        threading.Thread(target=server.serve_forever, name="pudge-iphone-direct", daemon=True).start()
        threading.Thread(
            target=self._watch, args=(server,), name="pudge-iphone-direct-idle", daemon=True
        ).start()
        return server

    def _watch(self, server: DirectServer) -> None:
        """Ends the link once no phone has used it for a while, or macOS did not advertise it."""
        answer = None
        while not server.gone.wait(_LOOKS_SECONDS):
            with self._lock:
                if self._server is not server:
                    return
                if answer is None and (answer := server.advert.answer()) is not None:
                    self._log("open port=%s bonjour=%s", server.server_port, answer)
                if not server.wait_for_requests(timeout=0):
                    self._used = time.monotonic()
                if not answer and time.monotonic() - self._used < IDLE_SECONDS:
                    continue
                self._server = None
            self._end(server)

    def _end(self, server: DirectServer) -> None:
        self._closed = server
        server.gone.set()
        server.advert.close()
        server.shutdown()
        server.closing = True
        server.close_requests()
        server.server_close()
        self._log("closed port=%s", server.server_port)

    def close(self) -> None:
        with self._lock:
            server, self._server = self._server, None
        if server is not None:
            self._end(server)

    def close_requests(self, device: str | None = None) -> int:
        server = self._server
        return server.close_requests(device) if server is not None else 0

    def wait_for_requests(self, *, timeout: float) -> bool:
        """The requests of the listener closed last are over."""
        return self._closed is None or self._closed.wait_for_requests(timeout=timeout)
