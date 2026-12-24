from __future__ import annotations

import logging
import os
import re
import sys
import threading
import time
from contextlib import contextmanager
from logging.handlers import RotatingFileHandler, WatchedFileHandler
from pathlib import Path
from types import FrameType
from typing import Callable, Iterator

from .branding import APP_SLUG, DEBUG_LOG_DIR, DEFAULT_RUNTIME_LOG_PATH, LOG_DIR
from .private_files import create_private_file, private_directory, secure_file
from .url_credentials import redact_secrets, redact_url_credentials


DEFAULT_LOG_PATH = DEFAULT_RUNTIME_LOG_PATH
_LOGGER_NAME = "pudge"


# Exported debug bundles are kept for a week, so one saved to send later is
# still there. Pudge's own working files in the folder (the unpacked staging
# folder of a manga OCR export, partial files) go after two hours.
DEBUG_LOG_RETENTION_SECONDS = 7 * 24 * 60 * 60
DEBUG_TEMP_RETENTION_SECONDS = 2 * 60 * 60
_DEBUG_TEMP_SUFFIXES = (".tmp", ".part", ".partial")


def _debug_temp_file(path: Path) -> bool:
    name = path.name.casefold()
    return path.is_dir() or name.startswith(".") or name.endswith(_DEBUG_TEMP_SUFFIXES)


def cleanup_debug_logs(
    *,
    now: float | None = None,
    max_age_seconds: float = DEBUG_LOG_RETENTION_SECONDS,
    temp_max_age_seconds: float = DEBUG_TEMP_RETENTION_SECONDS,
) -> int:
    """Delete exported debug bundles older than a week and Pudge's temporary debug files older than 2 h."""
    root = DEBUG_LOG_DIR.expanduser()
    if not root.exists():
        return 0
    current = float(time.time() if now is None else now)
    removed = 0
    # Delete children only; keep the stable directory for Cmd+Shift+L exports.
    for path in list(root.iterdir()):
        try:
            mtime = path.stat().st_mtime
            temporary = _debug_temp_file(path)
        except OSError:
            continue
        limit = temp_max_age_seconds if temporary else max_age_seconds
        if mtime > current - max(0.0, float(limit)):
            continue
        try:
            if path.is_dir():
                import shutil

                shutil.rmtree(path)
            else:
                path.unlink()
            removed += 1
        except OSError:
            continue
    return removed


# The agent's stdout/stderr files are launchd's StandardOutPath/StandardErrorPath
# (see install.sh): nothing rotated them, and a broken runtime wrote an error
# every 5 minutes for good. The window keeps their last lines when it starts.
AGENT_LOG_MAX_BYTES = 1024 * 1024
AGENT_LOG_KEEP_BYTES = 256 * 1024


def agent_log_paths() -> tuple[Path, Path]:
    return (LOG_DIR / f"{APP_SLUG}-agent.log", LOG_DIR / f"{APP_SLUG}-agent-error.log")


def trim_agent_logs(
    *, max_bytes: int = AGENT_LOG_MAX_BYTES, keep_bytes: int = AGENT_LOG_KEEP_BYTES
) -> list[Path]:
    """Cut each agent log larger than ``max_bytes`` to its last ``keep_bytes`` (whole lines)."""
    trimmed: list[Path] = []
    for path in agent_log_paths():
        path = path.expanduser()
        try:
            size = path.stat().st_size
        except OSError:
            continue
        if size <= max_bytes:
            continue
        temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        try:
            with path.open("rb") as handle:
                handle.seek(max(0, size - max(0, int(keep_bytes))))
                tail = handle.read()
            newline = tail.find(b"\n")
            if 0 <= newline < len(tail) - 1:
                tail = tail[newline + 1 :]
            temporary.write_bytes(tail)
            secure_file(temporary)
            os.replace(temporary, path)
        except OSError:
            continue
        finally:
            temporary.unlink(missing_ok=True)
        trimmed.append(path)
    return trimmed


def debug_log_dir(*, cleanup: bool = True) -> Path:
    # Debug bundles hold logs and state: Pudge's log folder is this user's only.
    root = DEBUG_LOG_DIR.expanduser()
    private_directory(root.parent)
    private_directory(root)
    if cleanup:
        cleanup_debug_logs()
    return root


def _selected_log_path(log_path: Path | None = None) -> Path:
    if log_path is not None:
        return log_path.expanduser()
    override = os.getenv("PUDGE_RUNTIME_LOG_PATH", "").strip()
    return Path(override).expanduser() if override else DEFAULT_LOG_PATH.expanduser()


_ROTATION_OWNER = False


class _PrivateLogFile:
    """The log file is created 0600 (also each new file after a rotation)."""

    baseFilename: str

    def _open(self):  # type: ignore[no-untyped-def]
        try:
            create_private_file(Path(self.baseFilename))
        except OSError:
            pass
        return super()._open()  # type: ignore[misc]


class _PrivateRotatingFileHandler(_PrivateLogFile, RotatingFileHandler):
    pass


class _PrivateWatchedFileHandler(_PrivateLogFile, WatchedFileHandler):
    pass


class _RedactingFormatter(logging.Formatter):
    """The runtime log never holds the password of a ``scheme://user:pass@`` address.

    An error text can carry a proxy or tracker URL (an httpx exception, an
    older error message); Copy diagnostics and debug bundles copy these lines.
    """

    def format(self, record: logging.LogRecord) -> str:
        return redact_url_credentials(super().format(record))


def set_log_rotation_owner(owner: bool = True) -> None:
    """Only the window process rotates the shared log (call before logging starts).

    Several processes rotating one file can rename it under each other and lose
    lines. The CLI and the agent append and reopen the file after the window
    rotated it.
    """
    global _ROTATION_OWNER
    _ROTATION_OWNER = bool(owner)


def configure_logging(log_path: Path | None = None, *, level: int = logging.INFO) -> logging.Logger:
    """Configure one runtime log shared by the app, CLI and agent (the app rotates it)."""
    path = _selected_log_path(log_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger(_LOGGER_NAME)
    logger.setLevel(level)
    logger.propagate = False

    # FileHandler keeps the absolute path as given (symlinks not resolved): both sides are
    # resolved, or a log folder reached through a symlink got one more handler (and one
    # more open file) on every call, and every line was written once per call so far.
    resolved = str(path.resolve())
    for handler in logger.handlers:
        if (
            isinstance(handler, logging.FileHandler)
            and os.path.realpath(getattr(handler, "baseFilename", "")) == resolved
        ):
            return logger

    handler: logging.FileHandler
    if _ROTATION_OWNER:
        handler = _PrivateRotatingFileHandler(
            path,
            maxBytes=5 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
    else:
        handler = _PrivateWatchedFileHandler(path, encoding="utf-8")
    handler.setLevel(level)
    handler.setFormatter(
        _RedactingFormatter(
            "%(asctime)s.%(msecs)03d | %(levelname)-7s | %(threadName)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    )
    logger.addHandler(handler)
    return logger


# Errors nobody logged: place, kind and error -> when it was logged and how often it happened since.
REPEATED_ERROR_SECONDS = 3600.0
_repeated: dict[tuple[str, int, str, str], tuple[float, int]] = {}
_repeated_lock = threading.Lock()
_reporting = threading.local()
_PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__)) + os.sep


def _place(filename: str, line: int) -> str:
    """``manager.py:120`` or ``subtitles/stt.py:40`` for a file of this package."""
    name = filename.removeprefix(_PACKAGE_DIR) if filename.startswith(_PACKAGE_DIR) else Path(filename).name
    return f"{name}:{line}"


def _repeats_so_far(key: tuple[str, int, str, str]) -> int | None:
    """How often this error came since its last line; None while that line is recent."""
    now = time.monotonic()
    with _repeated_lock:
        logged, repeats = _repeated.get(key, (0.0, -1))
        if repeats >= 0 and now - logged < REPEATED_ERROR_SECONDS:
            _repeated[key] = (logged, repeats + 1)
            return None
        if len(_repeated) > 2000:
            _repeated.clear()
        _repeated[key] = (now, 0)
        return max(0, repeats)


def _log_current_error(kind: str, frame: FrameType, what: str = "") -> None:
    if getattr(_reporting, "on", False):
        return
    _reporting.on = True
    try:
        error = sys.exc_info()[1]
        if error is None:
            return
        code = frame.f_code
        repeats = _repeats_so_far((code.co_filename, frame.f_lineno, what, type(error).__name__))
        if repeats is None:
            return
        # The deepest line of Pudge's own code: where it went wrong, not only who caught it.
        origin, step = "-", error.__traceback__
        while step is not None:
            if step.tb_frame.f_code.co_filename.startswith(_PACKAGE_DIR):
                origin = _place(step.tb_frame.f_code.co_filename, step.tb_lineno)
            step = step.tb_next
        logging.getLogger(_LOGGER_NAME).info(
            "%s %s from=%s repeats=%s error=%s: %.300s",
            kind,
            what or f"at={_place(code.co_filename, frame.f_lineno)} in={code.co_name}",
            origin,
            repeats,
            type(error).__name__,
            redact_secrets(" ".join(str(error).split())),
        )
    except Exception:  # noqa: BLE001 - the caller goes on whatever happens here
        pass
    finally:
        _reporting.on = False


def log_ignored() -> None:
    """One line about the exception the calling ``except Exception`` handler goes on without.

    Hundreds of such handlers (an optional step, a value with a default) left nothing in the log,
    so a step that always failed looked like one that had nothing to do. The same error at the
    same place is logged once an hour, with how often it happened. Never raises, and says nothing
    in a process without the runtime log.
    """
    _log_current_error("IGNORED", sys._getframe(1))


def log_failed_call(name: str) -> None:
    """The same for a call whose error goes back to who asked for it (a page, the phone): the
    page may show it or not, the log had no word of it."""
    _log_current_error("FAIL", sys._getframe(1), f"call={name}")


def log_refused_call(name: str, result: object) -> None:
    """The same for a call that answers ``{"ok": False, "error": …}`` instead of raising."""
    if not isinstance(result, dict) or result.get("ok") is not False:
        return
    try:
        reason = " ".join(str(result.get("error") or result.get("message") or "").split())
        if not reason:
            return
        # "Try again in 12 s" is one reason, whatever the number.
        repeats = _repeats_so_far(("", 0, name, re.sub(r"\d+", "#", reason)[:120]))
        if repeats is not None:
            logging.getLogger(_LOGGER_NAME).info(
                "REFUSED call=%s repeats=%s error=%.300s", name, repeats, redact_secrets(reason)
            )
    except Exception:  # noqa: BLE001 - the answer goes back whatever happens here
        pass


class ForwardedLog(logging.Handler):
    """The ``pudge`` logger of a process that writes no log itself: its lines go to ``send``."""

    def __init__(self, send: Callable[[str], None]) -> None:
        super().__init__(logging.INFO)
        self._send = send

    def emit(self, record: logging.LogRecord) -> None:
        try:
            text = record.getMessage()
            error = record.exc_info[1] if record.exc_info else None
            if error is not None:  # logger.exception(): the traceback stays here, the error goes along
                reason = " ".join(str(error).split())[:300]
                text += f" error={type(error).__name__}: {redact_secrets(reason)}"
            self._send(redact_url_credentials(text))
        except Exception:  # noqa: BLE001 - a log line never ends what it reports
            pass


def _fields_text(fields: dict[str, object]) -> str:
    return " ".join(f"{key}={value}" for key, value in fields.items() if value is not None)


@contextmanager
def timed_step(
    logger: logging.Logger | logging.LoggerAdapter,
    step: str,
    *,
    level: int = logging.INFO,
    **fields: object,
) -> Iterator[None]:
    """Write START/DONE/FAIL records with wall-clock duration in milliseconds.

    ``level`` applies to START/DONE (DEBUG for frequent polls); FAIL is always an error.
    """
    from .memory_diagnostics import memory_step

    suffix = _fields_text(fields)
    emit = getattr(logger, str(logging.getLevelName(level)).lower(), logger.info)
    start = time.perf_counter()
    emit("START step=%s%s", step, f" {suffix}" if suffix else "")
    try:
        # A step that leaves RSS > 50 MB higher also logs "EVENT memory_step".
        with memory_step(logger, step):
            yield
    except Exception:
        elapsed = (time.perf_counter() - start) * 1000
        logger.exception("FAIL step=%s duration_ms=%.1f%s", step, elapsed, f" {suffix}" if suffix else "")
        raise
    else:
        elapsed = (time.perf_counter() - start) * 1000
        emit("DONE step=%s duration_ms=%.1f%s", step, elapsed, f" {suffix}" if suffix else "")


def tail_log(log_path: Path | None = None, *, limit: int = 300) -> list[str]:
    path = _selected_log_path(log_path)
    if not path.is_file():
        return []
    # Runtime logs are capped at 5 MiB, so reading once is bounded and keeps this simple.
    return path.read_text(encoding="utf-8", errors="replace").splitlines()[-max(1, limit) :]


class StageTimer:
    """Log elapsed time between named pipeline checkpoints."""

    def __init__(self, logger: logging.Logger | logging.LoggerAdapter, **fields: object) -> None:
        self.logger = logger
        self.fields = fields
        self.started = time.perf_counter()
        self.previous = self.started

    def mark(self, step: str, **fields: object) -> float:
        now = time.perf_counter()
        elapsed = (now - self.previous) * 1000
        total = (now - self.started) * 1000
        payload = {**self.fields, **fields}
        suffix = _fields_text(payload)
        self.logger.info(
            "TIMING step=%s duration_ms=%.1f total_ms=%.1f%s",
            step,
            elapsed,
            total,
            f" {suffix}" if suffix else "",
        )
        self.previous = now
        return elapsed
