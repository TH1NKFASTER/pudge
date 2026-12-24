"""Cmd+Tab to Pudge brings the video back when it was the last of Pudge's windows in front.

Pudge's mpv runs as an accessory of Pudge: no Dock icon and no Cmd+Tab entry of its own, so
there is one Pudge in the Dock. Cmd+Tab to Pudge used to show Pudge's window only, and the
video could be reached only with the mouse. Now, when the video was the last of Pudge's
windows in front, switching to Pudge from another app with the keyboard (Cmd+Tab) brings
the video back. A click on a Pudge window, a Dock click (it reopens Pudge's window), a swipe
to another Space, switching straight from the video to Pudge, and Pudge bringing its own
window forward all still show Pudge's window. Closing the video works as before.

The same watcher notes how the screen changes during the seconds after the video closes
(Spaces, the app in front, where Pudge's window is). Right after the video closes, the app in
front stays in front: when the episode ran to its end while the person was in a browser,
macOS made Pudge active over it, and after a video closed in mpv Steam came forward over
Pudge. An app nobody switched to (no key, no click) is sent back once.
"""

from __future__ import annotations

import subprocess
import sys
import time
from typing import Any, Callable

from .logging_utils import log_ignored

# A keyboard event this recent made the activation: Cmd+Tab (Pudge is switched to when the
# Command key goes up).
KEYBOARD_SECONDS = 0.8
# A mouse press this recent made the activation: a click on a window or on the Dock icon.
CLICK_SECONDS = 0.8
# Pudge brought itself (or its window) forward: no hand-over to the video meanwhile.
DELIBERATE_SECONDS = 1.5
# How long the screen changes after the video closes are logged.
TRACE_SECONDS = 8.0
# Right after the video closes, the app in front stays in front: an app nobody switched to
# within this time is sent back. The video closed while a browser was in front: macOS made
# Pudge active (and moved to its Space); closed in mpv: Steam came forward over Pudge.
RETURN_SECONDS = 2.0
# A key or button pressed this soon after the close still belongs to the gesture that closed
# the video, not to a switch to another app.
CLOSE_GESTURE_SECONDS = 0.3
# An app nobody switched to is sent back at most this many times (Steam came forward three
# times within 0.6 s): never a tug of war.
RETURN_TIMES = 3
PLAYER_NAMES = frozenset({"mpv"})


class PlayerFocus:
    """Decides, for each app activation, whether Pudge hands the activation to its video."""

    def __init__(
        self,
        *,
        own_pid: int,
        root_pid: int,
        bring: Callable[[int], bool],
        input_ages: Callable[[], tuple[float, float]],
        is_descendant: Callable[[int, int], bool],
        log: Callable[[str], None],
        clock: Callable[[], float] = time.monotonic,
        press_age: Callable[[], float] | None = None,
        dock_app: Callable[[], bool] = lambda: True,
        gesture_age: Callable[[], float] = lambda: float("inf"),
    ) -> None:
        self.own_pid = int(own_pid)
        self.root_pid = int(root_pid)
        self._bring = bring
        self._input_ages = input_ages
        self._is_descendant = is_descendant
        self._log = log
        self._clock = clock
        # Seconds since the last key or button press (not a key or Cmd let go: the release
        # after q or Cmd+Q comes once the video has closed).
        self._press_age = press_age if press_age is not None else lambda: min(input_ages())
        # Seconds since the last scroll or swipe: they count only after the close (a scroll in
        # the browser as the episode ended, momentum included, is not a switch).
        self._gesture_age = gesture_age
        # This process is the Pudge in the Dock (the main process is not while the window
        # process runs): only that one keeps the app in front after the video closes.
        self._dock_app = dock_app
        self.front_pid = 0
        self.player_pid = 0
        # The video was the last of Pudge's windows in front.
        self.player_last = False
        self.deliberate_until = 0.0
        self.trace_until = 0.0
        # The app in front when the video closed (Pudge for a video closed in mpv), and
        # until when an app nobody switched to is sent back for it.
        self.return_pid = 0
        self.return_until = 0.0
        self.closed_at = 0.0
        self.returns = 0
        # The video was in front when it closed (a key or click right after the close is the
        # closing gesture's); when the player last stopped being the app in front.
        self.closed_in_player = False
        self.player_left_at = -1e9
        self._players: dict[int, bool] = {}
        # Called with a newly seen player's pid (install() watches it for its exit: macOS's
        # "app terminated" notification is not reliable for a command-line mpv).
        self.on_new_player: Callable[[int], None] | None = None

    def is_player(self, pid: int, name: str) -> bool:
        """Pudge's own mpv: an app called mpv started by Pudge (not one the person opened)."""
        if str(name or "").casefold() not in PLAYER_NAMES or int(pid) <= 1:
            return False
        known = self._players.get(int(pid))
        if known is None:
            try:
                known = bool(self._is_descendant(int(pid), self.root_pid))
            except Exception:  # noqa: BLE001 - unknown ancestry: not Pudge's
                log_ignored()
                known = False
            self._players[int(pid)] = known
        return known

    def deliberate(self) -> None:
        """Pudge brings its own window forward (a reopen, a second launch): the window stays."""
        self.deliberate_until = self._clock() + DELIBERATE_SECONDS
        self.player_last = False

    def activated(self, pid: int, name: str = "") -> bool:
        """An app became the active one; True when Pudge handed the activation to its video."""
        pid = int(pid)
        previous, self.front_pid = self.front_pid, pid
        if previous and previous == self.player_pid and pid != previous:
            self.player_left_at = self._clock()
        if self._keep_front(pid, name):
            return True
        if self.is_player(pid, name):
            if pid != self.player_pid and self.on_new_player is not None:
                self.on_new_player(pid)
            self.player_pid, self.player_last = pid, True
            return False
        if pid != self.own_pid:
            return False  # another app: the last of Pudge's windows in front stays what it was
        wanted = bool(self.player_last and self.player_pid and previous != self.player_pid)
        self.player_last = False
        if not wanted or self._clock() < self.deliberate_until:
            return False
        try:
            keyboard_age, click_age = self._input_ages()
        except Exception:  # noqa: BLE001 - no input timing: leave the window in front
            log_ignored()
            return False
        if click_age < CLICK_SECONDS or keyboard_age >= KEYBOARD_SECONDS:
            return False  # a click, a Dock click or a swipe: Pudge's window was meant
        if not self._bring(self.player_pid):
            return False
        self._log(f"EVENT player_focus.video_back mpv_pid={self.player_pid} from_pid={previous}")
        return True

    def _keep_front(self, pid: int, name: str) -> bool:
        """Right after the video closed, an app nobody switched to came forward: the app in
        front when the video closed comes back (a few times at most)."""
        target = self.return_pid
        if not target:
            return False
        now = self._clock()
        if now >= self.return_until or self.returns >= RETURN_TIMES:
            self.return_pid = 0
            return False
        if self.is_player(pid, name):
            self.return_pid = 0  # the next episode's video (autoplay): it is what is meant now
            return False
        if pid == target:
            return False  # what was meant came forward: keep watching for the rest of the time
        if now < self.deliberate_until:
            self.return_pid = 0
            return False  # Pudge brought its own window forward
        try:
            pressed = float(self._press_age())
            moved = float(self._gesture_age())
            dock_app = bool(self._dock_app())
        except Exception:  # noqa: BLE001 - no input timing: leave the screen as it is
            log_ignored()
            pressed, moved, dock_app = 0.0, 0.0, False
        # Closed in the video: a press just after the close is the closing gesture's. Closed
        # behind another app: there was none, and a key or click shortly before the close
        # (Cmd+Tab to Pudge as the episode ended) is the person switching.
        allowance = CLOSE_GESTURE_SECONDS if self.closed_in_player else -KEYBOARD_SECONDS
        since_close = now - self.closed_at
        gesture_allowance = CLOSE_GESTURE_SECONDS if self.closed_in_player else 0.0
        if not dock_app or pressed < since_close - allowance or moved < since_close - gesture_allowance:
            self.return_pid = 0
            return False  # a key or a click after the close: the person switched
        self.returns += 1
        if not self._bring(target):
            self.return_pid = 0
            return False
        self._log(f"EVENT player_focus.focus_back app_pid={target} from_pid={pid} time={self.returns}")
        return True

    def terminated(self, pid: int) -> bool:
        """An app quit; True (and the after-video trace starts) when it was Pudge's video."""
        pid = int(pid)
        was_player = self._players.pop(pid, False)
        if pid != self.player_pid and not was_player:
            return False
        front = self.front_pid
        other_app = bool(front and front not in {self.own_pid, pid} and not self._players.get(front))
        # The video's window closes before its process exits: an app that came forward over
        # it within that second (Steam) is not the app the person was in.
        if other_app and self._clock() - self.player_left_at <= 1.0:
            other_app = False
        self.closed_in_player = not other_app
        self.closed_at = self._clock()
        self.return_pid = front if other_app else self.own_pid
        self.return_until = self.closed_at + RETURN_SECONDS
        self.returns = 0
        if pid == self.player_pid:
            self.player_pid = 0
            self.player_last = False
        self.trace_until = self._clock() + TRACE_SECONDS
        return True

    def tracing(self) -> bool:
        return self._clock() < self.trace_until


def _ppid(pid: int) -> int:
    try:
        out = subprocess.run(
            ["ps", "-o", "ppid=", "-p", str(int(pid))], capture_output=True, text=True, timeout=1.0
        ).stdout
        return int(out.strip() or 0)
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0


def is_descendant(pid: int, root: int, *, ppid: Callable[[int], int] = _ppid, depth: int = 6) -> bool:
    """Whether ``root`` started ``pid`` (directly or through a launcher)."""
    current = int(pid)
    for _ in range(max(1, depth)):
        current = ppid(current)
        if current <= 1:
            return False
        if current == int(root):
            return True
    return False


def _input_ages() -> tuple[float, float]:
    """Seconds since the last keyboard event and since the last mouse press (whole session)."""
    import Quartz  # type: ignore[import-not-found]

    state = Quartz.kCGEventSourceStateCombinedSessionState
    since = Quartz.CGEventSourceSecondsSinceLastEventType
    keyboard = min(
        since(state, Quartz.kCGEventFlagsChanged),
        since(state, Quartz.kCGEventKeyDown),
        since(state, Quartz.kCGEventKeyUp),
    )
    click = min(
        since(state, Quartz.kCGEventLeftMouseDown),
        since(state, Quartz.kCGEventRightMouseDown),
        since(state, Quartz.kCGEventOtherMouseDown),
    )
    return float(keyboard), float(click)


def _press_age() -> float:
    """Seconds since the last key or mouse button pressed (whole session; releases left out)."""
    import Quartz  # type: ignore[import-not-found]

    state = Quartz.kCGEventSourceStateCombinedSessionState
    since = Quartz.CGEventSourceSecondsSinceLastEventType
    return float(
        min(
            since(state, Quartz.kCGEventKeyDown),
            since(state, Quartz.kCGEventLeftMouseDown),
            since(state, Quartz.kCGEventRightMouseDown),
            since(state, Quartz.kCGEventOtherMouseDown),
        )
    )


def _gesture_age() -> float:
    """Seconds since the last scroll or swipe: a trackpad swipe to another Space or full-screen
    app presses nothing. Scroll (22) and the begin/end of a swipe (30, 31); not 29, which any
    touch of the trackpad sends."""
    import Quartz  # type: ignore[import-not-found]

    state = Quartz.kCGEventSourceStateCombinedSessionState
    since = Quartz.CGEventSourceSecondsSinceLastEventType
    return float(min(since(state, kind) for kind in (22, 30, 31)))


def _bring(pid: int) -> bool:
    """Bring app ``pid`` forward; this app (Pudge after the video closed) asks for itself."""
    import os

    from .window_focus import bring_process_to_front

    if int(pid) != os.getpid():
        return bring_process_to_front(pid)
    from AppKit import (  # type: ignore[import-not-found]
        NSApp,
        NSApplicationActivateAllWindows,
        NSRunningApplication,
        NSWorkspace,
    )

    front = NSWorkspace.sharedWorkspace().frontmostApplication()
    me = NSRunningApplication.currentApplication()
    handover = getattr(me, "activateFromApplication_options_", None)
    others = front is not None and int(front.processIdentifier()) != int(pid)
    if others and callable(handover) and handover(front, NSApplicationActivateAllWindows):
        return True
    if NSApp.respondsToSelector_("activate"):
        NSApp.activate()
    else:
        NSApp.activateIgnoringOtherApps_(True)
    return True


def _watch_exit(pid: int, on_exit: Callable[[int], None]) -> None:
    """Call ``on_exit(pid)`` (on a daemon thread) once process ``pid`` ends (kqueue)."""
    import select
    import threading

    def wait() -> None:
        try:
            queue = select.kqueue()
            event = select.kevent(
                pid, filter=select.KQ_FILTER_PROC, flags=select.KQ_EV_ADD, fflags=select.KQ_NOTE_EXIT
            )
            queue.control([event], 1, None)
        except (OSError, ValueError, AttributeError):
            pass  # already gone (or no kqueue): report it now
        on_exit(pid)

    threading.Thread(target=wait, name="pudge-player-exit", daemon=True).start()


class _Holder:
    """Process-wide state kept off module-level containers: the hourly memory report sizes
    every module-level dict, and walking PyObjC functions and observers broke it."""

    functions: Any = None
    focus: Any = None
    observer: Any = None


_STATE = _Holder()


def describe_spaces(window_number: int | None) -> str:
    """The active Space and the window's Space(s) (macOS private CGS calls; diagnostics only)."""
    try:
        if _STATE.functions is None:
            import objc  # type: ignore[import-not-found]
            from Foundation import NSBundle  # type: ignore[import-not-found]

            fns: dict[str, Any] = {}
            for path in (
                "/System/Library/Frameworks/CoreGraphics.framework",
                "/System/Library/PrivateFrameworks/SkyLight.framework",
            ):
                bundle = NSBundle.bundleWithPath_(path)
                if bundle is not None:
                    objc.loadBundleFunctions(
                        bundle,
                        fns,
                        [
                            ("CGSMainConnectionID", b"i"),
                            ("CGSGetActiveSpace", b"Qi"),
                            ("CGSCopySpacesForWindows", b"@ii@"),
                        ],
                    )
            _STATE.functions = fns
        fns = _STATE.functions
        connection = fns["CGSMainConnectionID"]()
        active = int(fns["CGSGetActiveSpace"](connection))
        spaces: list[int] = []
        if window_number:
            spaces = [
                int(value)
                for value in (fns["CGSCopySpacesForWindows"](connection, 7, [int(window_number)]) or [])
            ]
        return f"active_space={active} window_spaces={','.join(map(str, spaces)) or '-'}"
    except Exception as exc:  # noqa: BLE001 - diagnostics only
        return f"spaces=error:{type(exc).__name__}"


def note_deliberate_activation() -> None:
    """Pudge brings its own window forward now (no-op until ``install`` ran)."""
    focus = _STATE.focus
    if focus is not None:
        focus.deliberate()


def install(
    *, root_pid: int, log: Callable[[str], None], describe_window: Callable[[], str] | None = None
) -> PlayerFocus | None:
    """Watch app activations in this process (macOS; once per process)."""
    import os

    if sys.platform != "darwin" or os.environ.get("PUDGE_NO_DOCK_CHANGES"):
        return None  # PUDGE_NO_DOCK_CHANGES: the test suite never watches the person's apps
    if _STATE.focus is not None:
        return _STATE.focus
    try:
        from AppKit import (  # type: ignore[import-not-found]
            NSApp,
            NSWorkspace,
            NSWorkspaceActiveSpaceDidChangeNotification,
            NSWorkspaceApplicationKey,
            NSWorkspaceDidActivateApplicationNotification,
            NSWorkspaceDidTerminateApplicationNotification,
        )
        from Foundation import NSObject  # type: ignore[import-not-found]

        focus = PlayerFocus(
            own_pid=os.getpid(),
            root_pid=int(root_pid),
            bring=_bring,
            input_ages=_input_ages,
            is_descendant=is_descendant,
            log=log,
            press_age=_press_age,
            dock_app=lambda: int(NSApp.activationPolicy()) == 0,
            gesture_age=_gesture_age,
        )

        def app_of(note: Any) -> tuple[int, str]:
            app = note.userInfo().objectForKey_(NSWorkspaceApplicationKey)
            if app is None:
                return 0, ""
            url = app.executableURL()
            name = str(url.lastPathComponent()) if url is not None else str(app.localizedName() or "")
            return int(app.processIdentifier()), name

        def trace(event: str, detail: str = "") -> None:
            if describe_window is None and int(NSApp.activationPolicy()) != 0:
                return  # the main process while the window process is the Pudge in the Dock
            try:
                front = NSWorkspace.sharedWorkspace().frontmostApplication()
                front_text = f"{front.localizedName()}:{int(front.processIdentifier())}" if front else "-"
                window = describe_window() if describe_window is not None else "no_window"
                log(
                    f"EVENT player_focus.after_video event={event} {detail} front={front_text} "
                    f"active={bool(NSApp.isActive())} policy={int(NSApp.activationPolicy())} {window}".strip()
                )
            except Exception as exc:  # noqa: BLE001 - diagnostics only
                log(f"FAIL step=player_focus.trace error={exc!r}")

        class PudgePlayerFocusObserver(NSObject):
            def appActivated_(self, note: Any) -> None:
                try:
                    pid, name = app_of(note)
                    if focus.tracing():
                        trace("activated", f"app={name}:{pid}")
                    focus.activated(pid, name)
                except Exception as exc:  # noqa: BLE001 - never break Cocoa's notifications
                    log(f"FAIL step=player_focus.activated error={exc!r}")

            def appTerminated_(self, note: Any) -> None:
                try:
                    pid, _name = app_of(note)
                    if pid > 0 and focus.terminated(pid):
                        after_video(pid, "terminated_note")
                except Exception as exc:  # noqa: BLE001
                    log(f"FAIL step=player_focus.terminated error={exc!r}")

            def spaceChanged_(self, note: Any) -> None:
                if focus.tracing():
                    trace("space_changed")

        traced: set[int] = set()

        def after_video(pid: int, how: str) -> None:
            """The video closed: note the screen now and while macOS moves between Spaces."""
            if pid in traced:
                return
            traced.add(pid)
            focus.terminated(pid)
            trace("video_closed", f"mpv_pid={pid} via={how}")
            from PyObjCTools import AppHelper  # type: ignore[import-not-found]

            for delay in (0.5, 1.5, 3.0, 6.0):
                AppHelper.callLater(delay, trace, f"after_{delay:g}s")

        def player_exited(pid: int) -> None:
            from PyObjCTools import AppHelper  # type: ignore[import-not-found]

            AppHelper.callAfter(after_video, pid, "kqueue")

        focus.on_new_player = lambda pid: _watch_exit(pid, player_exited)
        observer = PudgePlayerFocusObserver.alloc().init()
        center = NSWorkspace.sharedWorkspace().notificationCenter()
        center.addObserver_selector_name_object_(
            observer, "appActivated:", NSWorkspaceDidActivateApplicationNotification, None
        )
        center.addObserver_selector_name_object_(
            observer, "appTerminated:", NSWorkspaceDidTerminateApplicationNotification, None
        )
        center.addObserver_selector_name_object_(
            observer, "spaceChanged:", NSWorkspaceActiveSpaceDidChangeNotification, None
        )
        _STATE.focus, _STATE.observer = focus, observer
        return focus
    except Exception as exc:  # noqa: BLE001 - cosmetics: Pudge works without it
        log(f"FAIL step=player_focus.install error={exc!r}")
        return None


def describe_native_window(native: Any) -> str:
    """Where a Cocoa window is, for the after-video trace."""
    if native is None:
        return "window=none"
    try:
        occlusion = int(native.occlusionState())
        return (
            f"window_on_active_space={bool(native.isOnActiveSpace())} visible={bool(native.isVisible())} "
            f"key={bool(native.isKeyWindow())} occluded={not bool(occlusion & 2)} "
            f"miniaturized={bool(native.isMiniaturized())} behavior={int(native.collectionBehavior())} "
            f"level={int(native.level())} {describe_spaces(int(native.windowNumber()))}"
        )
    except Exception as exc:  # noqa: BLE001
        return f"window=error:{exc!r}"
