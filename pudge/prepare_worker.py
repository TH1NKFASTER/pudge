"""The child process that prepares one episode's subtitles (``pudge --prepare-only``).

``run_prepare_worker`` starts it, follows its status file until it ends, and stops it when it
must not go on. What a stage, a stop or the result means for the queued job is the caller's
business (``WorkerWatcher``, implemented by subtitle_job.SubtitleJob).
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from .logging_utils import log_ignored
from .subtitles.jobs import read_job_report

WORKER_TIMEOUT_SECONDS = 20 * 60
OCR_MEMORY_LIMIT_MB = 4096.0

_REAL_POPEN = subprocess.Popen


@dataclass(frozen=True, slots=True)
class WorkerFiles:
    """Where the worker writes: its stage reports and what it prints."""

    status: Path
    stdout: Path
    stderr: Path

    def remove(self) -> None:
        for path in (self.status, self.stdout, self.stderr):
            path.unlink(missing_ok=True)


@dataclass(frozen=True, slots=True)
class WorkerEnd:
    """How a worker ended: what it printed, and why it was stopped when it was."""

    completed: subprocess.CompletedProcess[str]
    paused_for: str | None = None  # playback, energy saving, heat: it goes on later
    out_of_memory: bool = False


class WorkerWatcher(Protocol):
    def worker_stage(self, stage: str, details: dict[str, Any], *, running: bool) -> bool:
        """A new stage in the status file. False: the job belongs to another process now."""

    def worker_owned(self) -> bool:
        """The job is still this process's."""

    def worker_pause_reason(self) -> str | None:
        """Why background work must wait now."""

    def worker_lost(self) -> None:
        """The worker is about to be stopped: another process took the job over."""

    def worker_out_of_memory(self, rss_mb: float, limit_mb: float) -> None:
        """The worker is about to be stopped: it holds more memory than it may."""


def process_rss_mb(pid: int) -> float | None:
    """Return resident memory for one child process using the native ps tool."""
    try:
        completed = subprocess.run(
            ["ps", "-o", "rss=", "-p", str(int(pid))],
            text=True,
            capture_output=True,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.SubprocessError, TypeError, ValueError):
        return None
    if completed.returncode != 0:
        return None
    try:
        rss_kb = float((completed.stdout or "").strip().splitlines()[0])
    except (IndexError, TypeError, ValueError):
        return None
    return max(0.0, rss_kb / 1024.0)


def signal_worker(process: Any, sig: int, *, fallback: bool = True) -> None:
    """Signal a prepare worker together with what it started (ffmpeg, alass, its pool).

    The worker runs in its own process group (``start_new_session``), so the group
    id is its pid. Stand-ins without a real process get terminate()/kill().
    """
    pid = getattr(process, "pid", None)
    if isinstance(process, _REAL_POPEN) and isinstance(pid, int) and pid > 0 and pid != os.getpgrp():
        try:
            os.killpg(pid, sig)
            return
        except OSError:
            pass
    if not fallback:
        return
    if sig == signal.SIGKILL:
        process.kill()
    else:
        process.terminate()


def stop_worker(process: Any) -> None:
    """SIGTERM to the worker's group, SIGKILL after 5 s; then nothing of it is left."""
    signal_worker(process, signal.SIGTERM)
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        signal_worker(process, signal.SIGKILL)
        process.wait(timeout=5)
    else:
        # The worker stopped; a child of it that ignored SIGTERM must not run on.
        signal_worker(process, signal.SIGKILL, fallback=False)


class _Watch:
    """The loop around a running worker."""

    def __init__(
        self,
        process: Any,
        command: list[str],
        files: WorkerFiles,
        watcher: WorkerWatcher,
        memory_limit_mb: float | None,
    ) -> None:
        self.process = process
        self.command = command
        self.files = files
        self.watcher = watcher
        self.memory_limit_mb = memory_limit_mb
        self.last_stage = ""
        self.lost = False
        self.paused_for: str | None = None
        self.out_of_memory = False

    def _follow_stage(self, *, running: bool) -> None:
        report = read_job_report(self.files.status)
        if report is None:
            return
        stage = str(report.get("stage") or "")
        if not stage or stage == self.last_stage:
            return
        details = report.get("details")
        if not self.watcher.worker_stage(
            stage, details if isinstance(details, dict) else {}, running=running
        ):
            self.lost = True
        self.last_stage = stage

    def _over_memory(self) -> bool:
        rss_mb = process_rss_mb(self.process.pid)
        if self.memory_limit_mb is None or rss_mb is None or rss_mb <= self.memory_limit_mb:
            return False
        self.out_of_memory = True
        self.watcher.worker_out_of_memory(rss_mb, self.memory_limit_mb)
        return True

    def until_it_ends(self) -> None:
        process, watcher = self.process, self.watcher
        started = time.monotonic()
        next_memory_check, next_owner_check = started + 5.0, started + 15.0
        while process.poll() is None:
            self._follow_stage(running=True)
            now = time.monotonic()
            if self.memory_limit_mb is not None and now >= next_memory_check:
                next_memory_check = now + 5.0
                if self._over_memory():
                    stop_worker(process)
                    break
            if not self.lost and now >= next_owner_check:
                next_owner_check = now + 15.0
                self.lost = not watcher.worker_owned()
            if self.lost:
                # Another worker took the job over (its lease ran out, a
                # recovery): this run's result would be thrown away.
                watcher.worker_lost()
                stop_worker(process)
                break
            reason = watcher.worker_pause_reason()
            if reason is not None:
                self.paused_for = reason
                stop_worker(process)
                break
            if time.monotonic() >= started + WORKER_TIMEOUT_SECONDS:
                signal_worker(process, signal.SIGKILL)
                process.wait(timeout=5)
                raise subprocess.TimeoutExpired(self.command, WORKER_TIMEOUT_SECONDS)
            # Quick feedback while the worker starts, then one wake-up a second
            # (status file, foreground marker and power policy per tick).
            time.sleep(0.25 if time.monotonic() - started < 5 else 1.0)
        if process.poll() is None:
            process.wait(timeout=5)


def _leave_nothing_running(process: Any) -> None:
    """The 20-minute timeout raised before the output files were closed, and any other error
    (a locked database while saving the stage) left the child running with nobody waiting.
    The agent's SIGTERM at quit comes here as SystemExit: the worker's whole group gets
    SIGTERM (its cleanup runs), SIGKILL after 5 s."""
    if process is None or process.poll() is not None:
        return
    if isinstance(sys.exc_info()[1], (SystemExit, KeyboardInterrupt)):
        try:
            stop_worker(process)
        except subprocess.TimeoutExpired:
            pass
        return
    signal_worker(process, signal.SIGKILL)
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def _captured_text(process: Any) -> tuple[str, str]:
    """Real subprocesses write directly to files, avoiding PIPE backpressure. Some lightweight
    test/process adapters still return captured text from communicate(); keep that as a
    compatibility fallback only."""
    communicate = getattr(process, "communicate", None)
    if callable(communicate):
        try:
            communicated = communicate()
            if isinstance(communicated, tuple) and len(communicated) == 2:
                return str(communicated[0] or ""), str(communicated[1] or "")
        except Exception:
            log_ignored()
    return "", ""


def _written_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""


def run_prepare_worker(
    command: list[str],
    env: dict[str, str],
    files: WorkerFiles,
    watcher: WorkerWatcher,
    *,
    memory_limit_mb: float | None = None,
) -> WorkerEnd:
    """Run the worker to its end, or until ``watcher`` stops it.

    Raises ``subprocess.TimeoutExpired`` after 20 minutes and ``OSError`` when it does not start.
    """
    process: Any = None
    with files.stdout.open("w", encoding="utf-8") as stdout_handle:
        stderr_handle = None
        try:
            stderr_handle = files.stderr.open("w", encoding="utf-8")
            # Its own process group: a cancel stops ffmpeg, alass and the
            # candidate pool it started, not only the worker.
            process = subprocess.Popen(
                command,
                text=True,
                stdout=stdout_handle,
                stderr=stderr_handle,
                env=env,
                start_new_session=True,
            )
            watch = _Watch(process, command, files, watcher, memory_limit_mb)
            watch.until_it_ends()
        finally:
            _leave_nothing_running(process)
            if stderr_handle is not None:
                stderr_handle.close()
    captured_stdout, captured_stderr = _captured_text(process)
    completed = subprocess.CompletedProcess(
        command,
        process.returncode if process.returncode is not None else 1,
        _written_text(files.stdout) or captured_stdout,
        _written_text(files.stderr) or captured_stderr,
    )
    watch._follow_stage(running=False)
    return WorkerEnd(completed, paused_for=watch.paused_for, out_of_memory=watch.out_of_memory)
