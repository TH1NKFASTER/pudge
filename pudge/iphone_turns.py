"""Episodes a phone asks for before their turn, answered one after another.

The queue behind the running download is handed to iOS in one go when Pudge leaves the front, and
iOS asks for all of it at about the same time. Answered at once, a season would be prepared by a
dozen ffmpeg runs next to each other and every episode would come at a dozenth of the speed.
"""

from __future__ import annotations

import bisect
import itertools
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager


class Turns:
    """One at a time per ``key``, the smallest ``place`` of those waiting first."""

    def __init__(self, step: float = 0.5) -> None:
        self._step = step
        self._condition = threading.Condition()
        self._arrivals = itertools.count()
        self._waiting: dict[str, list[tuple[int, int]]] = {}
        self._since: dict[str, float] = {}
        self._taken: set[str] = set()

    @contextmanager
    def turn(
        self, key: str, place: int, wanted: Callable[[], bool], *, gather: float = 0.0
    ) -> Iterator[bool]:
        """Its turn lasts for the ``with`` block. False: ``wanted`` no more before it came.

        ``gather``: how long a new line forms before anyone but place 0 is let in (iOS asks for a
        queue within seconds, in any order: the fourth episode was there first and went first)."""
        mine = self._wait(key, place, wanted, gather)
        try:
            yield mine
        finally:
            if mine:
                with self._condition:
                    self._taken.discard(key)
                    self._condition.notify_all()

    def _wait(self, key: str, place: int, wanted: Callable[[], bool], gather: float) -> bool:
        with self._condition:
            ticket = (place, next(self._arrivals))
            line = self._waiting.setdefault(key, [])
            since = self._since.setdefault(key, time.monotonic())
            bisect.insort(line, ticket)
        try:
            while True:
                with self._condition:
                    formed = place <= 0 or time.monotonic() - since >= gather
                    if formed and key not in self._taken and line[0] == ticket:
                        self._taken.add(key)
                        return True
                    self._condition.wait(self._step)
                if not wanted():
                    return False
        finally:
            with self._condition:
                line.remove(ticket)
                if not line:
                    del self._waiting[key], self._since[key]
                self._condition.notify_all()
