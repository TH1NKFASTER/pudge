"""Keeps macOS from napping Pudge while an iPhone or iPad uses it.

An app without a visible window is put to "App Nap" after a while. Its processor time is no
loss, but its connections become background traffic (``nettop``: ``tc_mgt BG``), which gives way
to everything else on the network: episodes went to the phone at 0.3-1 MB/s, and watching from
the Mac waited for it. While a phone talks to Pudge (and TAIL_SECONDS after its last request)
an ``NSProcessInfo`` activity says that somebody waits for it. While the bytes of a file go to a
phone, or it watches from the Mac, the Mac does not go to sleep by itself either (the display may).
"""

from __future__ import annotations

import sys
import threading
import time
from typing import Any

from .logging_utils import log_ignored

# NSActivityOptions: NSActivityUserInitiatedAllowingIdleSystemSleep, NSActivityUserInitiated.
_USER_INITIATED = 0x00EFFFFF
_USER_INITIATED_NO_SLEEP = 0x00FFFFFF


def _process_info() -> Any:
    if sys.platform != "darwin":
        return None
    try:
        from Foundation import NSProcessInfo
    except ImportError:
        return None
    return NSProcessInfo.processInfo()


class PhoneActivity:
    """The two activities, each begun by ``touch`` and ended once nothing touched it for a while."""

    TAIL_SECONDS = 30.0

    def __init__(self, *, logger: Any = None, process_info: Any = _process_info) -> None:
        self.logger = logger
        self._process_info = process_info
        self._lock = threading.Lock()
        # Keyed by "keeps the Mac awake": the system's token, and until when it is held.
        self._tokens: dict[bool, Any] = {}
        self._until: dict[bool, float] = {}

    def touch(self, *, awake: bool = False, seconds: float | None = None) -> None:
        """A phone asked for something, or (``awake``) bytes of a file go to it."""
        until = time.monotonic() + (self.TAIL_SECONDS if seconds is None else float(seconds))
        with self._lock:
            self._until[awake] = max(until, self._until.get(awake, 0.0))
            if awake in self._tokens:
                return
            token = self._begin(awake)
            if token is None:
                return
            self._tokens[awake] = token
            self._end_later(awake)

    def close(self) -> None:
        """The phones' server stops: nothing is held any longer."""
        with self._lock:
            self._until.clear()
            for awake in list(self._tokens):
                self._end(awake)

    def _begin(self, awake: bool) -> Any:
        try:
            info = self._process_info()
            if info is None:
                return None
            token = info.beginActivityWithOptions_reason_(
                _USER_INITIATED_NO_SLEEP if awake else _USER_INITIATED, "An iPhone or iPad uses Pudge"
            )
        except Exception:  # noqa: BLE001 - the phone is served anyway, only slower
            log_ignored()
            return None
        self._log("begin", awake)
        return token

    def _end(self, awake: bool) -> None:
        token = self._tokens.pop(awake)
        try:
            self._process_info().endActivity_(token)
        except Exception:  # noqa: BLE001 - ended with the process at the latest
            log_ignored()
        self._log("end", awake)

    def _end_later(self, awake: bool) -> None:
        timer = threading.Timer(
            max(0.05, self._until[awake] - time.monotonic()), self._expire, args=(awake, self._tokens[awake])
        )
        timer.name, timer.daemon = "pudge-phone-activity", True
        timer.start()

    def _expire(self, awake: bool, token: Any) -> None:
        with self._lock:
            if self._tokens.get(awake) is not token:
                return  # closed meanwhile (and perhaps begun again)
            if time.monotonic() < self._until.get(awake, 0.0):
                self._end_later(awake)
            else:
                self._end(awake)

    def _log(self, step: str, awake: bool) -> None:
        if awake and self.logger is not None:
            self.logger.info("EVENT iphone.keeps_mac_awake %s", step)
