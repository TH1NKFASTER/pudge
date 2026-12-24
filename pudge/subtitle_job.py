"""One queued episode whose subtitles are prepared: from the claimed row to its new state.

``AnimeManager.process_subtitle_jobs`` claims the due rows and gives each one to ``SubtitleJob``.
It goes through these steps (``_steps``), each of which may end the job:

* ``_not_now`` and ``_unreadable_container``: nothing to prepare, or not yet;
* ``_set_present_subtitles_aside``: a check for better subtitles (an "upgrade") or a rebuild
  keeps a copy of the present ones, which come back whenever the new ones are not taken;
* ``_name_the_episode``, ``_ask_for_candidates``, ``_ask_for_the_kept_bitmap``: what the worker
  is told;
* ``_run_worker``: the worker (prepare_worker.py) runs, is paused, or gives up;
* ``_take_result`` and the ``_result_*`` steps: what it printed becomes the state of the
  episode and of the job.

Every write names the claim (generation and owner token): a run whose job another process took
over changes nothing any more.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import subtitle_retry
from .debug_snapshot import (
    append_debug_trace,
    prune_subtitle_debug,
    subtitle_debug_paths,
    write_prepare_debug_result,
)
from .energy_diagnostics import EnergyDiagnosticsMonitor
from .i18n import err
from .language import IMAGE_SUBTITLE_EXTENSIONS, TEXT_SUBTITLE_EXTENSIONS
from .logging_utils import log_ignored, timed_step
from .manager_models import LibraryAnime, LibraryEpisode
from .process_priority import mark_background
from .prepare_worker import OCR_MEMORY_LIMIT_MB, WorkerEnd, WorkerFiles, run_prepare_worker
from .runtime import python_executable
from .subtitles.agreement import verdict_of as timing_verdict_of
from .subtitles.selection import upgrade_is_better
from .subtitles.verification import verification_failure
from .work_scheduler import WorkPriority

if TYPE_CHECKING:
    from .manager import AnimeManager


@dataclass(frozen=True, slots=True)
class JobOutcome:
    """What a job's run means for the queue."""

    ready: bool = False  # one more Ready episode
    stop: str = ""  # this pass ends here: the reason the jobs after it wait for


DONE = JobOutcome()
READY = JobOutcome(ready=True)


def wait_detail(reason: str) -> str:
    """What a job that waits for ``reason`` shows."""
    return {
        "energy_saving": err("jobs.pausedEnergySaving"),
        "thermal": err("jobs.pausedThermal"),
        "foreground": err("jobs.foregroundPlayback"),
    }.get(str(reason), err("jobs.backgroundDeferred"))


def media_arguments(anime: LibraryAnime) -> list[str]:
    """What ``pudge.cli`` is told about the AniList title of an episode (also for playback)."""
    arguments = [
        "--media-id",
        str(anime.media_id),
        "--media-title",
        anime.title,
        "--media-titles-json",
        json.dumps(anime.titles, ensure_ascii=False),
        "--media-synonyms-json",
        json.dumps(anime.synonyms, ensure_ascii=False),
    ]
    if anime.episodes is not None:
        arguments += ["--media-episodes", str(anime.episodes)]
    if anime.format:
        arguments += ["--media-format", anime.format]
    return arguments


@dataclass(slots=True)
class PreparedSubtitles:
    """What the worker printed about the subtitles it prepared."""

    subtitle: Path | None = None
    raw_unsynced: Path | None = None
    embedded_sid: int | None = None
    status: str = ""
    candidate_fingerprint: str = ""
    part_boundary: float | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def printed(cls, stdout: str) -> PreparedSubtitles:
        result = cls()
        for line in stdout.splitlines():
            name, separator, value = line.partition("=")
            if not separator:
                continue
            value = value.strip()
            if name == "PREPARED_PART_BOUNDARY":
                try:
                    result.part_boundary = float(value)
                except ValueError:
                    result.part_boundary = None
            elif name == "PREPARED_SUBTITLE":
                result.subtitle = Path(value) if value else None
            elif name == "PREPARED_RAW_SUBTITLE":
                result.raw_unsynced = Path(value) if value else None
            elif name == "PREPARED_EMBEDDED_SID":
                result.embedded_sid = int(value) if value else None
            elif name == "PREPARE_STATUS":
                result.status = value
            elif name == "SUBTITLE_CANDIDATE_FINGERPRINT":
                result.candidate_fingerprint = value
            elif name == "PREPARED_SUBTITLE_META":
                try:
                    meta = json.loads(value)
                except (TypeError, ValueError, json.JSONDecodeError):
                    meta = {}
                result.meta = meta if isinstance(meta, dict) else {}
        return result

    @property
    def is_image(self) -> bool:
        return self.subtitle is not None and self.subtitle.suffix.casefold() in IMAGE_SUBTITLE_EXTENSIONS

    @property
    def generated_by_ocr(self) -> bool:
        return bool(self.meta.get("generated_by_ocr"))

    @property
    def origin(self) -> str:
        """Where the prepared subtitles come from, as the episode row keeps it."""
        if self.generated_by_ocr:
            return "ocr"
        return str(self.meta.get("source") or ("embedded" if self.embedded_sid is not None else "external"))

    def name(self, default: str) -> str:
        return str(self.meta.get("name") or (self.subtitle.name if self.subtitle else default))

    @property
    def source_path(self) -> str:
        return str(self.meta.get("candidate_path") or self.subtitle or "")


@dataclass(slots=True)
class UpgradeRequest:
    """A check for better subtitles, or a rebuild, of an episode that has subtitles: the present
    selection is on record in the request and its file is copied aside."""

    values: dict[str, Any]
    backup: Path | None = None

    @property
    def previous_path(self) -> Path | None:
        value = str(self.values.get("previous_subtitle_path") or "").strip()
        return Path(value) if value else None

    @property
    def previous_sid(self) -> int | None:
        value = self.values.get("previous_embedded_sid")
        return int(value) if value is not None else None

    @property
    def previous_origin(self) -> str:
        return str(self.values.get("previous_origin") or "")

    @property
    def fresh_rebuild(self) -> bool:
        return bool(self.values.get("fresh_rebuild"))

    @property
    def rebuild_rule(self) -> bool:
        """Asked for by a rule of a new version, not by the person."""
        return bool(self.values.get("rebuild_rule"))

    @property
    def manual_retry(self) -> bool:
        return bool(self.values.get("manual_retry"))

    @property
    def automatic_check(self) -> bool:
        return not any(self.values.get(name) for name in ("fresh_rebuild", "forced", "manual_retry"))

    def restore_file(self) -> None:
        """The present subtitles as they were before the run."""
        path = self.previous_path
        if self.backup is not None and path is not None and self.backup.is_file():
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(self.backup, path)

    def drop_backup(self) -> None:
        if self.backup is not None:
            self.backup.unlink(missing_ok=True)


def _number(value: object) -> float | None:
    try:
        return float(value) if value is not None else None  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


class SubtitleJob:
    def __init__(self, manager: AnimeManager, row: Any, *, wait_for_slot: bool, preferred: bool) -> None:
        self.manager = manager
        self.wait_for_slot = wait_for_slot
        self.preferred = preferred
        self.video = Path(str(row["video_path"]))
        self.media_id = int(row["media_id"]) if row["media_id"] is not None else None
        self.episode = int(row["episode"]) if row["episode"] is not None else None
        self.attempts = int(row["attempts"] or 0)
        self.owner: dict[str, Any] = {
            "generation": int(row["generation"] or 0),
            "owner_token": str(row["owner_token"] or ""),
        }
        self.upgrade: UpgradeRequest | None = None
        self.anime: LibraryAnime | None = None
        self.command: list[str] = []
        self.manual_path: Path | None = None
        self.debug_force = False
        self.force_rebuild = False
        self.previous_fingerprint = ""
        self.prepared_bitmap: Path | None = None
        self.ocr_fallback: Path | None = None
        # The run (_run_worker).
        self.started_at = 0.0
        self.energy: EnergyDiagnosticsMonitor | None = None
        self.debug_trace = self.debug_result = Path()
        self.completed: subprocess.CompletedProcess[str] = subprocess.CompletedProcess([], 1, "", "")
        # Its result (_take_result), for the _result_* steps.
        self.prepared = PreparedSubtitles()
        self.detail = ""
        self.candidate_set_changed = False
        self.lookup_cut_short = False
        self.verification: dict[str, Any] | None = None
        self.verification_failures = ""

    # ------------------------------------------------------------------ the manager's own
    @property
    def db(self) -> Any:
        return self.manager.db

    @property
    def config(self) -> Any:
        return self.manager.config

    @property
    def logger(self) -> Any:
        return self.manager.logger

    @property
    def _upgrade_key(self) -> str:
        return self.manager._subtitle_upgrade_state_key(self.video)

    @property
    def _force_rebuild_key(self) -> str:
        return self.manager._subtitle_force_rebuild_state_key(self.video)

    @property
    def _debug_force_key(self) -> str:
        return self.manager._debug_force_subtitle_state_key(self.video)

    @property
    def _manual_key(self) -> str:
        return self.manager._manual_subtitle_state_key(self.video)

    @property
    def _fingerprint_key(self) -> str:
        return self.manager._subtitle_candidate_fingerprint_state_key(self.video)

    @property
    def _outcome_key(self) -> str:
        return self._fingerprint_key + ":outcome"

    @property
    def _failure_streak_key(self) -> str:
        return self.manager._subtitle_failure_streak_state_key(self.video)

    # ------------------------------------------------------------------ small helpers
    def _log(self, head: str, tail: str = "", *values: object) -> None:
        """``head`` with this job's title, episode and file, then ``tail`` with its ``values``."""
        self.logger.info(
            f"{head} media_id=%s episode=%s video=%s{' ' + tail if tail else ''}",
            self.media_id,
            self.episode,
            self.video.name,
            *values,
        )

    def _owned(self) -> bool:
        return self.db.subtitle_job_owned(self.video, self.owner["generation"], self.owner["owner_token"])

    def _log_taken_over(
        self, phase: str = "", *, head: str = "SKIP step=subtitle.prepare_stale_owner"
    ) -> None:
        self._log(
            head,
            "generation=%s owner=%s" + (f" phase={phase}" if phase else ""),
            self.owner["generation"],
            self.owner["owner_token"][:12],
        )

    def _set_state(self, key: str, value: str) -> bool:
        return self.db.set_state_if_subtitle_job_owned(key, value, video_path=self.video, **self.owner)

    def _delete_state(self, key: str) -> bool:
        return self.db.delete_state_if_subtitle_job_owned(key, video_path=self.video, **self.owner)

    def _postpone(self, detail: str, seconds: float) -> None:
        self.db.postpone_subtitle_job(self.video, detail, seconds, **self.owner)

    def _needs_action(self, detail: str, action: str) -> None:
        self.db.mark_subtitle_job_needs_action(self.video, detail, action, **self.owner)

    def _record(
        self,
        *,
        source: str,
        name: str,
        path: str,
        score: float | None,
        status: str,
        reason: str,
        details: dict,
    ) -> None:
        self.db.record_subtitle_history(
            video_path=self.video,
            media_id=self.media_id,
            episode=self.episode,
            source=source,
            candidate_name=name,
            candidate_path=path,
            score=score,
            status=status,
            reason=reason,
            details=details,
        )

    def _source_delay(self, minimum_seconds: float = 5 * 60.0) -> float:
        """How long until new subtitles of this episode are worth another look."""
        return subtitle_retry.source_retry_delay_seconds(
            poll_minutes=self.config.agent.subtitle_poll_minutes,
            media_status=(self.anime.media_status if self.anime is not None else None),
            minimum_seconds=minimum_seconds,
            days=self.manager._subtitle_age_days(self.video, self.anime, self.episode),
        )

    def _unidentified(self) -> bool:
        """No AniList title (an OVA of the person's own folder, an unmatched file), or no episode
        of a multi-episode title: retrying every half hour finds nothing new. A matched movie or
        one-episode special has no episode either."""
        anime = self.anime
        return self.media_id is None or (
            self.episode is None
            and anime is not None
            and int(anime.episodes or 0) > 1
            and str(anime.format or "").upper() != "MOVIE"
        )

    def _count_failure(self, signature: str) -> int:
        """Count this failure; return how many identical ones came in a row."""
        try:
            previous = json.loads(self.db.get_state(self._failure_streak_key, "") or "{}")
        except (TypeError, ValueError, json.JSONDecodeError):
            previous = {}
        if not isinstance(previous, dict) or previous.get("signature") != signature:
            previous = {}
        try:
            streak = max(0, int(previous.get("count") or 0)) + 1
        except (TypeError, ValueError):
            streak = 1
        self._set_state(self._failure_streak_key, json.dumps({"signature": signature, "count": streak}))
        return streak

    def _failure_backoff(self, streak: int) -> float:
        return subtitle_retry.failure_backoff_seconds(
            poll_minutes=self.config.agent.subtitle_poll_minutes, streak=streak
        )

    # ------------------------------------------------------------------ the run
    def run(self) -> JobOutcome:
        """The job's steps. One that raises (the disk full, the library's disk away, a bug) ends the
        job without a verdict. Raised to the queue, the jobs claimed with it stayed claimed for
        25 minutes, and this one was the first of them again."""
        try:
            return self._steps()
        except Exception as exc:  # noqa: BLE001 - one episode never holds back the others
            self.logger.exception(
                "FAIL step=subtitle.prepare_job media_id=%s episode=%s video=%s error=%r",
                self.media_id,
                self.episode,
                self.video.name,
                f"{type(exc).__name__}: {exc}"[:300],
            )
            self._no_verdict(exc)
            return DONE

    def _steps(self) -> JobOutcome:
        outcome = self._not_now() or self._unreadable_container() or self._set_present_subtitles_aside()
        if outcome is not None:
            return outcome
        self.command = [python_executable(), "-m", "pudge.cli", "--prepare-only", "--no-anilist-progress"]
        self._name_the_episode()
        if not self._ask_for_candidates():
            return DONE
        self._ask_for_the_kept_bitmap()
        self.command.append(str(self.video))
        return self._run_worker() or self._take_result()

    def _not_now(self) -> JobOutcome | None:
        """The jobs that end, or wait, before anything is prepared."""
        manager, db, video = self.manager, self.db, self.video
        if self.media_id is not None and not manager.japanese_subtitles_required(self.media_id):
            db.delete_subtitle_job(video, **self.owner)
            self._log("SKIP step=subtitle.prepare reason=japanese_subtitles_optional")
            return DONE
        if not self.wait_for_slot:
            block_reason = manager.work_scheduler.background_wait_reason()
            if block_reason is not None:
                db.reschedule_subtitle_job(video, wait_detail(block_reason), 60, **self.owner)
                self._log(f"RETRY step=subtitle.prepare reason={block_reason}", "delay_s=60")
                return JobOutcome(stop=block_reason)
        if not video.is_file() and manager._missing_video_was_watched(video, self.media_id, self.episode):
            # Cleanup deleted a watched episode: nothing will ever need its subtitles.
            db.delete_subtitle_job(video, **self.owner)
            self._log("SKIP step=subtitle.prepare reason=watched_video_gone")
            return DONE
        if not video.is_file():
            self._log("RETRY step=subtitle.prepare reason=video_missing", "delay_s=%s", 15 * 60)
            self._postpone(err("jobs.videoNotAvailableYet"), 15 * 60)
            return DONE
        incomplete_roots = manager.incomplete_download_paths()
        if any(video.resolve() == root or root in video.resolve().parents for root in incomplete_roots):
            self._postpone(err("jobs.torrentWriting"), 15 * 60)
            self._log("RETRY step=subtitle.prepare reason=download_incomplete", "delay_s=%s", 15 * 60)
            return DONE
        if manager.unfinished_library_video(video):
            # A removed candidate's empty file: no episode, nothing to retry for a day.
            db.delete_episode_record(video)
            self._log("SKIP step=subtitle.prepare reason=unfinished_video")
            return DONE
        return self._extra_file()

    def _extra_file(self) -> JobOutcome | None:
        """An NCOP, NCED or PV waits for the person's word, never for subtitles."""
        manager, video = self.manager, self.video
        if self.episode is None and manager._own_extra_file(video):
            # One of the person's own folder: it stays in the Library.
            self._needs_action(err("jobs.extraFileKept"), manager.EXTRA_FILE_KEPT)
            self.logger.info(
                "SKIP step=subtitle.prepare reason=own_extra_file media_id=%s video=%s",
                self.media_id,
                video.name,
            )
            return DONE
        kind = manager._downloaded_extra_file_kind(video, self.media_id, self.episode)
        if not kind:
            return None
        kept = bool(self.db.get_state(manager._extra_file_kept_state_key(video), ""))
        self._needs_action(
            err("jobs.extraFileKept") if kept else err("jobs.extraDownloadFile", kind=kind),
            manager.EXTRA_FILE_KEPT if kept else manager.EXTRA_FILE_REVIEW,
        )
        self.logger.info(
            "SKIP step=subtitle.prepare reason=extra_download_file kind=%s kept=%s media_id=%s video=%s",
            kind,
            kept,
            self.media_id,
            video.name,
        )
        return DONE

    def _unreadable_container(self) -> JobOutcome | None:
        """A video ffprobe cannot open: a broken download is replaced, any other waits an hour."""
        video = self.video
        if video.stat().st_size < 1024 * 1024:
            return None
        try:
            probe = subprocess.run(
                [
                    self.config.tools.ffprobe,
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "default=noprint_wrappers=1:nokey=1",
                    str(video),
                ],
                check=False,
                capture_output=True,
                text=True,
                timeout=15,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if probe.returncode == 0:
            return None
        probe_error = str(probe.stderr or "")
        if self.manager._repair_unreadable_orphaned_download(
            video,
            media_id=self.media_id,
            episode=self.episode,
            attempts=self.attempts,
            probe_error=probe_error,
        ):
            # The stale episode/job row was removed and a clean managed
            # download was started (or queued). Do not keep retrying
            # subtitle preparation against the quarantined payload.
            return DONE
        self._postpone(err("jobs.containerUnreadable"), 60 * 60)
        self._log(
            "RETRY step=subtitle.prepare reason=video_container_unreadable",
            "delay_s=%s error=%r",
            60 * 60,
            probe_error[-500:],
        )
        return DONE

    # ------------------------------------------------------------------ the present subtitles
    def _set_present_subtitles_aside(self) -> JobOutcome | None:
        raw = self.db.get_state(self._upgrade_key, "").strip()
        try:
            request = json.loads(raw) if raw else None
        except (TypeError, ValueError, json.JSONDecodeError):
            request = None
        if not isinstance(request, dict):
            restored = self.manager._recover_selected_text_subtitle_from_history(
                self.video, media_id=self.media_id, episode=self.episode, **self.owner
            )
            return READY if restored is not None else None
        self.upgrade = upgrade = UpgradeRequest(request)
        path = upgrade.previous_path
        if path is not None and path.is_file():
            backup_dir = self.config.paths.cache_dir / "subtitle-upgrade-backups"
            backup_dir.mkdir(parents=True, exist_ok=True)
            backup = backup_dir / (
                hashlib.sha1(str(self.video).encode("utf-8")).hexdigest() + path.suffix.casefold()
            )
            shutil.copy2(path, backup)
            upgrade.backup = backup
        return None

    def _keep_present_subtitles(self, reason: str, *, paused: bool = False, record: bool = True) -> bool:
        """End a check or rebuild with the subtitles the episode had. False: there is none to end,
        or the job is not this process's any more."""
        upgrade = self.upgrade
        if upgrade is None:
            return False
        upgrade.restore_file()
        if not self.db.set_subtitle_ready(
            self.video,
            upgrade.previous_path,
            upgrade.previous_sid,
            origin=upgrade.previous_origin,
            clear_state_keys=(
                (self._upgrade_key, self._force_rebuild_key)
                if upgrade.fresh_rebuild and not paused
                else (self._upgrade_key,)
            ),
            **self.owner,
        ):
            return False
        if upgrade.fresh_rebuild and paused:
            # Paused (playback, energy): the rebuild goes on later, at its own
            # priority. A rebuild rule's job keeps its reason (and the throttle
            # marker of a sync update) and stays below new downloads and the
            # checks the person asked for.
            rule = upgrade.rebuild_rule
            self.db.set_state(self._upgrade_key, json.dumps(upgrade.values, ensure_ascii=False))
            self.db.queue_subtitle_job(
                self.video,
                self.media_id,
                self.episode,
                delay_seconds=60,
                priority=subtitle_retry.request_priority(upgrade.values, 0 if rule else 260),
                error=str(upgrade.values.get("requeue_reason") or reason) if rule else reason,
            )
            upgrade.drop_backup()
            return True
        if record:
            self._record(
                source="",
                name="",
                path="",
                score=None,
                status="rejected",
                reason=reason,
                details={"upgrade_interrupted": True},
            )
        upgrade.drop_backup()
        return True

    def _rule_rebuild_runs_again(self, detail: str, signature: str) -> bool:
        """A rebuild rule's run that failed for a passing reason runs again later.

        Jimaku unreachable or rate limited, a lookup cut short by a Jimaku error,
        the 20-minute timeout, a worker that did not start: the old subtitles
        stay, and so do the request and the forced rebuild. Each identical
        failure doubles the wait; the ``FAILURE_STREAK_CAP``-th ends the
        rebuild like a definitive failure (False: the caller ends it).
        """
        upgrade = self.upgrade
        if upgrade is None or not upgrade.rebuild_rule:
            return False
        streak = self._count_failure(signature)
        if streak >= subtitle_retry.FAILURE_STREAK_CAP:
            self.logger.info(
                "SKIP step=subtitle.rebuild reason=retries_exhausted video=%s signature=%s streak=%s",
                self.video.name,
                signature,
                streak,
            )
            return False
        upgrade.restore_file()
        delay = self._failure_backoff(streak)
        self.db.reschedule_subtitle_job(
            self.video,
            str(upgrade.values.get("requeue_reason") or detail),
            delay,
            count_attempt=True,
            keep_priority=True,
            **self.owner,
        )
        upgrade.drop_backup()
        self.logger.info(
            "RETRY step=subtitle.rebuild reason=transient video=%s signature=%s streak=%s delay_s=%s detail=%r",
            self.video.name,
            signature,
            streak,
            int(delay),
            str(detail)[-300:],
        )
        return True

    # ------------------------------------------------------------------ what the worker is told
    def _name_the_episode(self) -> None:
        command = self.command
        if self.upgrade is not None:
            command.append("--force-search")
        self.anime = anime = self.db.get_anime(self.media_id) if self.media_id is not None else None
        if anime is not None:
            command += media_arguments(anime)
            if anime.media_status:
                command += ["--media-status", anime.media_status]
            # The manager already has an authoritative AniList ID. Avoid a
            # second GraphQL lookup here; Jimaku can search by ID directly.
            command.append("--skip-airing-lookup")
        if self.episode is None:
            return
        command += ["--episode-hint", str(self.episode)]
        row = self.db.episode_by_path(self.video)
        if row is not None and row.media_episode_end is not None and row.media_episode == self.episode:
            # Two episodes in one file: subtitles per episode, joined (audit 17А).
            command += ["--episode-end-hint", str(int(row.media_episode_end))]

    def _ask_for_candidates(self) -> bool:
        """Which subtitles the worker looks at: the chosen file, all of Jimaku's again, or only
        files it has not judged yet. False: the job is not this process's any more."""
        db, command, upgrade = self.db, self.command, self.upgrade
        manual_value = db.get_state(self._manual_key, "").strip()
        self.manual_path = Path(manual_value) if manual_value else None
        if self.manual_path is not None and self.manual_path.is_file():
            command += ["--sub", str(self.manual_path)]
        self.debug_force = db.get_state(self._debug_force_key, "").strip() == "1"
        self.force_rebuild = db.get_state(self._force_rebuild_key, "").strip() == "1"
        if not self.force_rebuild and self.manager._legacy_missing_selection_needs_force_rebuild(self.video):
            if not self._delete_state(self._fingerprint_key):
                return False
            if not self._set_state(self._force_rebuild_key, "1"):
                return False
            self.force_rebuild = True
            self._log(
                "REPAIR step=subtitle.force_rebuild_legacy", "reason=missing_previous_prepared_selection"
            )
        command += ["--previous-candidate-outcome", db.get_state(self._outcome_key, "unknown")]
        self.previous_fingerprint = db.get_state(self._fingerprint_key, "").strip()
        chosen_freely = self.manual_path is None and not self.debug_force and not self.force_rebuild
        if self.previous_fingerprint and chosen_freely and upgrade is None:
            command += ["--previous-candidate-fingerprint", self.previous_fingerprint]
        # An automatic check for better subtitles: the files it compared last time are not
        # aligned again (every Ready episode was, once a day, 10 to 70 s of CPU each).
        if (
            upgrade is not None
            and upgrade.automatic_check
            and chosen_freely
            and "--episode-end-hint" not in command
        ):
            evaluated = self.manager._evaluated_candidate_set(self.video)
            if evaluated:
                command += ["--evaluated-candidate-fingerprint", evaluated]
        if upgrade is not None and upgrade.backup is not None and upgrade.backup.suffix == ".srt":
            command += ["--compare-with", str(upgrade.backup)]
        if self.debug_force or self.force_rebuild:
            self._ask_once("--force-search")
            self._ask_once("--resync")
            if self.force_rebuild:
                self._log("REPAIR step=subtitle.force_rebuild", "reason=invalidated_selection")
        return True

    def _ask_once(self, option: str) -> None:
        if option not in self.command:
            self.command.append(option)

    def _ask_for_the_kept_bitmap(self) -> None:
        """An episode that plays OCR text, or waits with its image subtitles: what is asked for."""
        if self.manual_path is not None or self.debug_force or self.upgrade is not None:
            return
        item = self.db.episode_by_path(self.video)
        if self._plays_ocr_meanwhile(item):
            # OCR is retained as a playback fallback, but background retries
            # must search only for verified text. Otherwise the final OCR
            # cache would be accepted again on every poll and bounce the
            # episode back to Ready.
            self.ocr_fallback = item.subtitle_path
            self._ask_once("--force-search")
            self.command.append("--text-only")
            self._log("CACHE step=subtitle.ocr_fallback_text_retry", "path=%s", self.ocr_fallback)
            return
        self.prepared_bitmap = self.manager._prepared_bitmap_retry_path(item)
        if self.prepared_bitmap is not None:
            self.command += ["--prepared-bitmap-sub", str(self.prepared_bitmap)]
            self._log("CACHE step=subtitle.prepare_bitmap_source", "path=%s", self.prepared_bitmap)

    def _plays_ocr_meanwhile(self, item: LibraryEpisode | None) -> bool:
        return (
            item is not None
            and item.state in {"waiting_text_subtitles", "couldnt_sync"}
            and str(item.subtitle_origin or "").casefold() == "ocr"
            and item.subtitle_path is not None
            and item.subtitle_path.is_file()
            and not self.config.matching.ocr_counts_as_ready
        )

    # ------------------------------------------------------------------ the worker
    def _worker_env(self) -> dict[str, str]:
        env = dict(os.environ)
        env["PUDGE_CONFIG"] = str(self.config.config_path)
        # Distinguish launch-agent preparation from a user invoking
        # ``pudge --prepare-only`` manually. Manual preparation must
        # preempt this background worker just like normal playback.
        env["PUDGE_BACKGROUND_PREPARE"] = "1"
        if not self.wait_for_slot and not self.preferred:
            # Queue work nobody is waiting for runs at low CPU priority;
            # a manual retry or fresh-subtitle request keeps normal priority.
            mark_background(env)
        return env

    def _run_worker(self) -> JobOutcome | None:
        """Run the worker with one of the slots for heavy work. None: it ended, with a result."""
        attempt = f"g{self.owner['generation']}-{self.owner['owner_token'][:12] or 'owner'}"
        digest = hashlib.sha1(str(self.video).encode("utf-8")).hexdigest()
        files = WorkerFiles(
            *(
                self.config.paths.cache_dir / "subtitle-job-status" / f"{digest}-{attempt}{suffix}"
                for suffix in (".json", ".stdout", ".stderr")
            )
        )
        debug_dir = subtitle_debug_paths(self.config.paths.cache_dir, self.video)["root"]
        self.debug_trace = debug_dir / f"{digest}-{attempt}.jsonl"
        self.debug_result = debug_dir / f"{digest}-{attempt}.json"
        files.stdout.parent.mkdir(parents=True, exist_ok=True)
        files.remove()
        self.debug_trace.unlink(missing_ok=True)
        self.debug_result.unlink(missing_ok=True)
        env = self._worker_env()
        env["PUDGE_SUBTITLE_JOB_STATUS"] = str(files.status)
        env["PUDGE_SUBTITLE_JOB_TRACE"] = str(self.debug_trace)
        self.started_at = time.time()
        self.energy = EnergyDiagnosticsMonitor(interval_seconds=30.0, logger=None)
        append_debug_trace(
            self.debug_trace,
            {
                "kind": "manager_stage",
                "stage": "spawn",
                "updated_at": self.started_at,
                "details": {"media_id": self.media_id, "episode": self.episode, "video": str(self.video)},
            },
        )
        lease = self.manager.work_scheduler.acquire_heavy(
            "subtitle-prepare",
            blocking=self.wait_for_slot,
            foreground_sensitive=True,
            wait_for_foreground=self.wait_for_slot,
            priority=self._priority,
        )
        if lease is None:
            self.db.reschedule_subtitle_job(self.video, err("jobs.heavyWorkBusy"), 60, **self.owner)
            return JobOutcome(stop="heavy_busy")
        # Several jobs share one 25-minute claim and each child may run for
        # 20 minutes, so a later job's lease could expire and another worker
        # claim it before its turn here. Renew it right before the child
        # starts, or leave the job to its new owner.
        if not self.db.update_subtitle_job_stage(self.video, "discovering", **self.owner):
            lease.release()
            self._log_taken_over("start")
            return DONE
        watch_memory = self.prepared_bitmap is not None and self.config.matching.ocr_image_subtitles
        try:
            with timed_step(
                self.logger,
                "subtitle.prepare",
                media_id=self.media_id,
                episode=self.episode,
                video=self.video.name,
            ):
                end = run_prepare_worker(
                    self.command,
                    env,
                    files,
                    self,
                    memory_limit_mb=OCR_MEMORY_LIMIT_MB if watch_memory else None,
                )
                self.completed = end.completed
                return self._interrupted(end)
        except (OSError, subprocess.TimeoutExpired) as exc:
            self._no_verdict(exc)
            return DONE
        finally:
            lease.release()
            files.remove()

    @property
    def _priority(self) -> WorkPriority:
        """A job someone waits for ("fresh subtitles", a retry) runs at USER priority:
        only playback in the foreground stops it, not energy saving."""
        return WorkPriority.USER if self.wait_for_slot else WorkPriority.BACKGROUND

    def worker_stage(self, stage: str, details: dict[str, Any], *, running: bool) -> bool:
        owned = self.db.update_subtitle_job_stage(self.video, stage, progress=details, **self.owner)
        if running:
            try:
                sample = self.energy.sample() if self.energy is not None else {}
            except Exception:
                log_ignored()
                sample = {}
            append_debug_trace(
                self.debug_trace,
                {"kind": "energy", "stage": stage, "updated_at": time.time(), "sample": sample},
            )
        return owned

    def worker_owned(self) -> bool:
        return self._owned()

    def worker_pause_reason(self) -> str | None:
        return self.manager.work_scheduler.background_wait_reason(priority=self._priority)

    def worker_lost(self) -> None:
        self._log_taken_over(head="STOP step=subtitle.prepare reason=lost_ownership")

    def worker_out_of_memory(self, rss_mb: float, limit_mb: float) -> None:
        self.logger.warning(
            "STOP step=subtitle.prepare reason=ocr_memory_guard "
            "media_id=%s episode=%s video=%s rss_mb=%.1f limit_mb=%.1f",
            self.media_id,
            self.episode,
            self.video.name,
            rss_mb,
            limit_mb,
        )

    def _interrupted(self, end: WorkerEnd) -> JobOutcome | None:
        """A worker stopped for its memory, or because background work must wait now."""
        if end.out_of_memory:
            self.db.postpone_bitmap_ocr_job(self.video, err("jobs.bitmapOcrMemory"), 30 * 60, **self.owner)
            self._log("RETRY step=subtitle.prepare reason=ocr_memory_guard", "delay_s=%s", 30 * 60)
            return JobOutcome(stop="heavy_busy")
        reason = end.paused_for
        if reason is None:
            return None
        message = {
            "energy_saving": err("jobs.pausedEnergySaving"),
            "thermal": err("jobs.pausedThermal"),
            "foreground": err("jobs.foregroundPlayback"),
        }.get(reason, err("jobs.paused", reason=reason))
        if not self._keep_present_subtitles(message, paused=True):
            # Paused, not judged: the episode keeps its fallback (OCR,
            # raw unsynced, the bitmap source) and the job its count.
            self.db.reschedule_subtitle_job(self.video, message, 60, **self.owner)
        self._log(f"RETRY step=subtitle.prepare reason={reason}", "delay_s=60")
        return JobOutcome(stop=reason)

    def _no_verdict(self, exc: Exception) -> None:
        """A run that ended without a verdict (20-minute timeout, the worker failed to start, a
        step that raised).

        The episode keeps its playable fallback. Each identical failure in a row doubles
        the wait; after ``FAILURE_STREAK_CAP`` of them the job waits for the
        person (Action required) instead of burning another 20 minutes.
        """
        signature = (
            "timeout"
            if isinstance(exc, subprocess.TimeoutExpired)
            else subtitle_retry.failure_signature(f"{type(exc).__name__}: {exc}")
        )
        if self._rule_rebuild_runs_again(str(exc), signature) or self._keep_present_subtitles(str(exc)):
            return
        streak = self._count_failure(signature)
        delay = self._failure_backoff(streak)
        exhausted = streak >= subtitle_retry.FAILURE_STREAK_CAP
        self.db.reschedule_subtitle_job(
            self.video,
            str(exc),
            delay,
            count_attempt=True,
            action_code=subtitle_retry.RETRY_EXHAUSTED if exhausted else "",
            **self.owner,
        )
        self.logger.info(
            "RETRY step=subtitle.prepare reason=%s video=%s streak=%s delay_s=%s exhausted=%s detail=%r",
            signature,
            self.video.name,
            streak,
            0 if exhausted else int(delay),
            exhausted,
            str(exc)[-300:],
        )

    # ------------------------------------------------------------------ the result
    def _take_result(self) -> JobOutcome:
        if not self._owned():
            self._log_taken_over()
            return DONE
        self.prepared = prepared = PreparedSubtitles.printed(self.completed.stdout)
        if self.upgrade is not None and prepared.status == "waiting_unchanged_candidates":
            # The very files the current subtitles were chosen from: they stay (and so do the
            # episode's candidate states, which are about preparing it, not about this check).
            kept = self._keep_present_subtitles(err("jobs.noBetterCandidate"), record=False)
            self.logger.info(
                "SKIP step=subtitle.upgrade media_id=%s episode=%s video=%r "
                "reason=candidate_set_unchanged kept=%s",
                self.media_id,
                self.episode,
                str(self.video),
                kept,
            )
            return DONE
        self._use_the_final_file()
        if not self._publish_debug_files():
            self._log_taken_over("publish")
            return DONE
        if not self._remember_result():
            return DONE
        if self.upgrade is not None:
            # A failed speech verification of a check ends here too, with the subtitles the
            # episode had. As a verification of the episode it left it waiting with the check
            # still on record, and the restore pass queued it (and its STT run) on every tick.
            return self._result_of_upgrade(self.upgrade)
        if prepared.status == "waiting_verification":
            return self._result_not_verified()
        if prepared.status == "waiting_unchanged_candidates":
            return self._result_nothing_new()
        if prepared.status == "couldnt_sync":
            return self._result_not_synchronized()
        if prepared.status == "waiting_text_subtitles" or prepared.is_image:
            return self._result_no_text_yet()
        if self.completed.returncode == 0:
            return self._result_ready()
        return self._result_failed()

    def _use_the_final_file(self) -> None:
        """The metadata name the file actually written, whatever the PREPARED_SUBTITLE line says."""
        prepared = self.prepared
        value = str(prepared.meta.get("final_path") or "").strip()
        final = Path(value).expanduser() if value else None
        if final is None or not final.is_file():
            return
        if prepared.subtitle != final:
            self._log(
                "REPAIR step=subtitle.prepare_result_path",
                "old=%r new=%r source=meta_final_path",
                str(prepared.subtitle) if prepared.subtitle is not None else "",
                str(final),
            )
        prepared.subtitle = final

    def _publish_debug_files(self) -> bool:
        """Keep the run's trace and result where Copy debug finds them; False: taken over."""
        completed, cache_dir = self.completed, self.config.paths.cache_dir
        write_prepare_debug_result(
            self.debug_result,
            command=self.command,
            returncode=int(completed.returncode or 0),
            started_at=self.started_at,
            finished_at=time.time(),
            stdout=completed.stdout,
            stderr=completed.stderr,
            prepare_status=self.prepared.status,
            subtitle_meta=self.prepared.meta,
        )
        if not self._owned():
            return False
        latest = subtitle_debug_paths(cache_dir, self.video)
        try:
            if self.debug_trace.is_file():
                latest["trace"].parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(self.debug_trace, latest["trace"])
            if self.debug_result.is_file():
                shutil.copy2(self.debug_result, latest["result"])
        except OSError:
            pass
        try:
            prune_subtitle_debug(cache_dir)
        except Exception as exc:  # noqa: BLE001 - trace cleanup never blocks a prepare
            self.logger.warning("SKIP step=subtitle_debug.prune reason=%r", exc)
        return True

    def _remember_result(self) -> bool:
        """What every result leaves behind, whatever it means for the episode: the candidates it
        came from, how it ended, the run of failures. False: the job was taken over."""
        db, prepared, completed = self.db, self.prepared, self.completed
        if prepared.part_boundary is not None and prepared.status == "ready":
            db.set_part_boundary(self.video, prepared.part_boundary)
            self._log("RESULT step=subtitle.double_episode_boundary", "boundary=%.1f", prepared.part_boundary)
        self._delete_state(self._manual_key)
        if self.debug_force:
            self._delete_state(self._debug_force_key)
        self._log(
            "RESULT step=subtitle.prepare",
            "returncode=%s prepared=%s stdout_tail=%r stderr_tail=%r",
            completed.returncode,
            str(prepared.subtitle) if prepared.subtitle else "",
            completed.stdout.strip()[-3000:],
            completed.stderr.strip()[-3000:],
        )
        self.candidate_set_changed = bool(
            self.previous_fingerprint
            and prepared.candidate_fingerprint
            and prepared.candidate_fingerprint != self.previous_fingerprint
        )
        if prepared.candidate_fingerprint:
            if not self._set_state(self._fingerprint_key, prepared.candidate_fingerprint):
                self._log_taken_over("fingerprint")
                return False
        if self.candidate_set_changed:
            db.reset_subtitle_job_attempts(self.video, **self.owner)
            self._log(
                "RESET step=subtitle.retry_backoff",
                "reason=candidate_set_changed old=%s new=%s",
                self.previous_fingerprint[:12],
                prepared.candidate_fingerprint[:12],
            )
        self.detail = "\n".join(
            part for part in (completed.stdout.strip()[-5000:], completed.stderr.strip()[-1500:]) if part
        )
        # A fresh rebuild whose Jimaku lookup stopped on an error has only part of the
        # candidates: its result is no verdict on the episode (and ends no failure run).
        self.lookup_cut_short = bool(
            self.upgrade is not None
            and self.upgrade.fresh_rebuild
            and subtitle_retry.lookup_incomplete(self.detail)
        )
        if (
            not self.lookup_cut_short
            and (
                self.candidate_set_changed
                or prepared.status
                in {"ready", "couldnt_sync", "waiting_text_subtitles", "waiting_verification"}
            )
            and db.get_state(self._failure_streak_key, "")
        ):
            # Another verdict or other candidates: the run of identical failures ended.
            self._delete_state(self._failure_streak_key)
        self.verification = verification_failure(prepared.meta)
        if self.verification and self.verification["retryable"]:
            outcome = "verification"
        elif prepared.status in {
            "couldnt_sync",
            "waiting_subtitles",
            "waiting_unchanged_candidates",
            "waiting_verification",
        }:
            outcome = "terminal"
        else:
            outcome = "unknown"
        if not self._set_state(self._outcome_key, outcome):
            return False
        # Speech-verification failures in a row. The job's attempts also count every
        # earlier "no subtitles yet" retry of an airing episode, which made the first
        # STT failure of such an episode "Action required" at once.
        self.verification_failures = db.get_state(self._verification_failures_key, "").strip()
        if prepared.status != "waiting_verification" and self.verification_failures:
            self._delete_state(self._verification_failures_key)
        return True

    @property
    def _verification_failures_key(self) -> str:
        return self._fingerprint_key + ":verification_failures"

    def _result_not_verified(self) -> JobOutcome:
        """The speech check of the timing did not run through."""
        verification = self.verification
        reason = str((verification or {}).get("reason") or "stt_reference_unavailable")
        before = self.verification_failures
        failures = (int(before) if before.isdigit() else 0) + 1
        exhausted = failures >= 3
        if (verification and not verification["retryable"]) or exhausted:
            self._set_state(self._outcome_key, "terminal")
            # A retry the user starts from "Action required" gets three tries again.
            self._delete_state(self._verification_failures_key)
            self._needs_action(reason, "configure_speech_verification")
        else:
            # Count operational verification attempts too: deferral
            # without counting made a timeout retry forever.
            self._set_state(self._verification_failures_key, str(failures))
            self._postpone(reason, max(30.0, self.config.agent.subtitle_poll_minutes * 60.0))
        self.logger.info(
            "RETRY step=subtitle.verification video=%s reason=%s retryable=%s exhausted=%s",
            self.video.name,
            reason,
            (verification or {}).get("retryable", True),
            exhausted,
        )
        return DONE

    def _result_nothing_new(self) -> JobOutcome:
        """The same files as the last time: nothing was aligned."""
        # An unchanged provider candidate set is not a reason to demote
        # a still-usable prepared selection.  Previously defer_subtitle_job()
        # forced Ready -> Waiting, while the next reconcile pass restored
        # the same history SRT -> Ready, producing a visible Preparation /
        # Ready loop.  Explicit debug-force checks still keep their
        # observational retry semantics.
        if not self.debug_force:
            kept = self._still_usable_selection()
            if kept is not None:
                return kept
        delay = self._source_delay()
        if self._unidentified():
            # Nothing new for a file without a title or episode: once a day.
            delay = max(delay, 24 * 3600.0)
        self.db.defer_subtitle_job(self.video, err("jobs.candidatesUnchanged"), delay, **self.owner)
        self._log(
            "RETRY step=subtitle.prepare",
            "attempts=%s delay_s=%s reason=candidate_set_unchanged",
            self.attempts,
            delay,
        )
        return DONE

    def _still_usable_selection(self) -> JobOutcome | None:
        current = self.db.episode_by_path(self.video)
        external: Path | None = None
        if current is not None and current.subtitle_path is not None:
            try:
                if (
                    current.subtitle_path.suffix.casefold() in TEXT_SUBTITLE_EXTENSIONS
                    and current.subtitle_path.is_file()
                    and current.subtitle_path.stat().st_size > 0
                    and str(current.subtitle_origin or "").casefold() not in {"ocr", "bitmap", "raw_unsynced"}
                ):
                    external = current.subtitle_path.resolve()
            except OSError:
                external = None
        if (
            current is not None
            and current.state in {"ready", "watched", "waiting_subtitles"}
            and (external is not None or current.embedded_subtitle_id is not None)
        ):
            if not self.db.set_subtitle_ready(
                self.video,
                external,
                current.embedded_subtitle_id if external is None else None,
                origin=str(current.subtitle_origin or ""),
                **self.owner,
            ):
                self._log_taken_over("unchanged_preserve")
                return DONE
            self._log(
                "RESOLVE step=subtitle.unchanged_preserve",
                "source=current_selection external=%s embedded_sid=%s",
                bool(external),
                current.embedded_subtitle_id,
            )
            return READY
        restored = self.manager._recover_selected_text_subtitle_from_history(
            self.video, media_id=self.media_id, episode=self.episode, **self.owner
        )
        if restored is None:
            return None
        self._log("RESOLVE step=subtitle.unchanged_preserve", "source=history")
        return READY

    def _result_not_synchronized(self) -> JobOutcome:
        """Files were found, none could be placed on this video."""
        detail = err("jobs.syncFailed")
        delay = self._source_delay(6 * 3600.0)
        self.db.defer_subtitle_job(self.video, detail, delay, **self.owner)
        raw, meta = self.prepared.raw_unsynced, self.prepared.meta
        if raw is not None and raw.is_file():
            self.db.set_couldnt_sync_subtitle(
                self.video, raw, origin=str(meta.get("source") or "raw_unsynced"), **self.owner
            )
            self._record(
                source=str(meta.get("source") or "unknown"),
                name=str(meta.get("name") or raw.name),
                path=str(raw),
                score=float(meta["filename_score"]) if meta.get("filename_score") is not None else None,
                status="couldnt_sync",
                reason=detail,
                details=meta,
            )
        self._log(
            "RETRY step=subtitle.prepare", "delay_s=%s reason=couldnt_sync raw=%s", delay, str(raw or "")
        )
        return DONE

    def _result_of_upgrade(self, upgrade: UpgradeRequest) -> JobOutcome:
        """New subtitles against the present ones: the better ones stay."""
        prepared, meta, completed = self.prepared, self.prepared.meta, self.completed
        old_score = _number(upgrade.values.get("previous_score"))
        old_quality = upgrade.values.get("previous_quality")
        quality = meta.get("quality")
        if not isinstance(quality, dict):
            quality = None
        new_score = _number(quality.get("score") if quality is not None else meta.get("score"))
        better, reason = upgrade_is_better(
            old_quality if isinstance(old_quality, dict) else None,
            quality,
            minimum_gain=float(self.config.matching.subtitle_upgrade_min_score_gain),
        )
        # The quality numbers are about the runs that made the two files; where their
        # lines are decides when the video's own track tells (Shouwa Genroku S2 E8: its
        # first minutes 20-80 s late at 85 points kept a right file of 63 away for weeks).
        # What the user asked for is taken in any case, a rebuild rule's result is not.
        timing_verdict, timing_reason = timing_verdict_of(meta)
        if timing_verdict == "better" and quality and quality.get("accepted"):
            better, reason = True, timing_reason
        elif timing_verdict == "worse":
            better, reason = False, timing_reason
        prepared_text = (
            completed.returncode == 0
            and prepared.status == "ready"
            and not prepared.is_image
            and (prepared.subtitle is not None or prepared.embedded_sid is not None)
        )
        accepted = bool(
            prepared_text
            and not (timing_verdict == "worse" and upgrade.rebuild_rule)
            and (upgrade.fresh_rebuild or (new_score is not None and (better or upgrade.manual_retry)))
            # A fresh rebuild never takes a result from a lookup cut short.
            and not self.lookup_cut_short
        )
        if (
            completed.returncode == 0
            and prepared.status == "ready"
            and prepared.candidate_fingerprint
            and not subtitle_retry.lookup_incomplete(self.detail)
        ):
            self.manager._remember_evaluated_candidates(self.video, prepared.candidate_fingerprint)
        passing_failure = (
            not accepted
            and upgrade.fresh_rebuild
            and (self.lookup_cut_short or subtitle_retry.is_network_error(self.detail))
        )
        if (
            passing_failure
            and self._owned()
            and self._rule_rebuild_runs_again(
                self.detail, subtitle_retry.failure_signature(self.detail, prepared.status)
            )
        ):
            return DONE
        if accepted:
            return self._take_upgrade(upgrade, old_score, new_score, reason)
        return self._refuse_upgrade(upgrade, old_score, new_score, reason)

    def _take_upgrade(
        self, upgrade: UpgradeRequest, old_score: float | None, new_score: float | None, reason: str
    ) -> JobOutcome:
        prepared = self.prepared
        if not self.db.set_subtitle_ready(
            self.video,
            prepared.subtitle,
            prepared.embedded_sid,
            origin=prepared.origin,
            clear_state_keys=(self._force_rebuild_key, self._upgrade_key),
            **self.owner,
        ):
            self._log_taken_over("upgrade_commit")
            return DONE
        self._record(
            source=str(prepared.meta.get("source") or "unknown"),
            name=prepared.name("embedded"),
            path=prepared.source_path,
            score=new_score,
            status="selected" if upgrade.fresh_rebuild else "upgraded",
            reason=err("jobs.preparationCompleted") if upgrade.fresh_rebuild else reason,
            details=prepared.meta,
        )
        if upgrade.fresh_rebuild or new_score is None:
            self.manager.log(f"Subtitles ready: {self.video.name}")
        else:
            scores = (
                f"({old_score:.1f} → {new_score:.1f})"
                if old_score is not None
                else f"(score={new_score:.1f})"
            )
            self.manager.log(f"Subtitle upgrade ready: {self.video.name} {scores}")
        upgrade.drop_backup()
        return READY

    def _refuse_upgrade(
        self, upgrade: UpgradeRequest, old_score: float | None, new_score: float | None, reason: str
    ) -> JobOutcome:
        prepared, completed = self.prepared, self.completed
        upgrade.restore_file()
        if not self.db.set_subtitle_ready(
            self.video,
            upgrade.previous_path,
            upgrade.previous_sid,
            origin=upgrade.previous_origin,
            # A failed rebuild keeps the old subtitles and ends; the next
            # check must not be a forced rebuild again.
            clear_state_keys=(
                (self._upgrade_key, self._force_rebuild_key)
                if upgrade.fresh_rebuild
                else (self._upgrade_key,)
            ),
            **self.owner,
        ):
            self._log_taken_over("upgrade_restore")
            return DONE
        reason = reason or err("jobs.noBetterCandidate")
        if completed.returncode != 0:
            reason = completed.stderr.strip() or completed.stdout.strip()[-1000:] or reason
        self._record(
            source=str(prepared.meta.get("source") or ""),
            name=str(prepared.meta.get("name") or ""),
            path=prepared.source_path,
            score=new_score,
            status="rejected",
            reason=reason,
            details=prepared.meta,
        )
        self.logger.info(
            "SKIP step=subtitle.upgrade media_id=%s episode=%s video=%r old_score=%s new_score=%s reason=%r",
            self.media_id,
            self.episode,
            str(self.video),
            old_score,
            new_score,
            reason,
        )
        upgrade.drop_backup()
        return DONE

    def _result_no_text_yet(self) -> JobOutcome:
        """Only image subtitles so far. (Defence in depth: an old/malformed CLI result must never
        make a PGS/SUP path ready merely because the subprocess exited 0.)"""
        prepared = self.prepared
        delay = self._source_delay()
        if not self.config.matching.ocr_image_subtitles:
            self._needs_action(err("jobs.imageSubtitlesOcrOff"), "enable_subtitle_ocr")
        else:
            self._postpone(err("jobs.waitingTextSubtitles"), delay)
        # postpone_subtitle_job uses the generic waiting state; restore
        # the more precise fallback state afterwards. An already cached
        # OCR SRT is retained as playback fallback while text-only
        # discovery continues in the background.
        if not self._keep_ocr_fallback():
            self.db.set_waiting_text_subtitles(
                self.video, prepared.subtitle, prepared.embedded_sid, **self.owner
            )
        self._log(
            "RETRY step=subtitle.prepare",
            "attempts=%s delay_s=%s reason=waiting_text_subtitles",
            (0 if self.candidate_set_changed else self.attempts) + 1,
            delay,
        )
        return DONE

    def _keep_ocr_fallback(self) -> bool:
        if self.ocr_fallback is None or not self.ocr_fallback.is_file():
            return False
        self.manager._set_ocr_timing_uncertain(self.video, self.ocr_fallback, **self.owner)
        return True

    def _result_ready(self) -> JobOutcome:
        prepared = self.prepared
        before = self.db.episode_by_path(self.video)
        was_ready = before is not None and before.state in {"ready", "watched"}
        if prepared.generated_by_ocr and not self.config.matching.ocr_counts_as_ready:
            return self._ocr_is_not_ready()
        if prepared.subtitle is not None and not prepared.generated_by_ocr:
            self._move_out_of_the_cache()
        if not self.db.set_subtitle_ready(
            self.video,
            prepared.subtitle,
            prepared.embedded_sid,
            origin=prepared.origin,
            clear_state_keys=(self._force_rebuild_key, self._failure_streak_key),
            **self.owner,
        ):
            self._log_taken_over("ready_commit")
            return DONE
        meta = prepared.meta
        self._record(
            source=str(
                meta.get("source") or ("embedded" if prepared.embedded_sid is not None else "unknown")
            ),
            name=prepared.name("embedded"),
            path=prepared.source_path,
            score=float(meta["score"]) if meta.get("score") is not None else None,
            status="selected",
            reason=err("jobs.preparationCompleted"),
            details=meta,
        )
        self.manager.log(f"Subtitles ready: {self.video.name}")
        if not was_ready:
            self.manager._notify_ready_episode(video=self.video, media_id=self.media_id, episode=self.episode)
        return READY

    def _ocr_is_not_ready(self) -> JobOutcome:
        """OCR is useful as a playback fallback/cache but does not satisfy the user's Ready
        policy. Keep the SRT in the timing-uncertain group, retry text-only, and never notify
        Ready."""
        prepared, meta = self.prepared, self.prepared.meta
        self.manager._set_ocr_timing_uncertain(self.video, prepared.subtitle, **self.owner)
        delay = self._source_delay(6 * 3600.0)
        self._postpone(err("manager.ocrTimingNeedsReview"), delay)
        self.manager._set_ocr_timing_uncertain(self.video, prepared.subtitle, **self.owner)
        self._record(
            source="ocr",
            name=prepared.name("ocr"),
            path=prepared.source_path,
            score=float(meta["score"]) if meta.get("score") is not None else None,
            status="ocr_fallback",
            reason="OCR cached in the timing-uncertain group by Ready policy",
            details=meta,
        )
        self.logger.info(
            "RESULT step=subtitle.ocr_readiness media_id=%s episode=%s video=%r ready=false retry_s=%s",
            self.media_id,
            self.episode,
            str(self.video),
            int(delay),
        )
        return DONE

    def _move_out_of_the_cache(self) -> None:
        """The prepared file is kept outside the pipeline cache, which may be cleaned."""
        prepared = self.prepared
        cached = prepared.subtitle
        prepared.subtitle = self.manager._persist_prepared_text_subtitle(self.video, cached)
        if prepared.subtitle is None or prepared.subtitle == cached:
            return
        prepared.meta = {
            **prepared.meta,
            "cache_final_path": str(cached),
            "final_path": str(prepared.subtitle),
        }
        self.logger.info(
            "RESULT step=subtitle.persist_ready video=%s cache=%r durable=%r",
            self.video.name,
            str(cached),
            str(prepared.subtitle),
        )

    def _result_failed(self) -> JobOutcome:
        """No subtitles: nothing found yet, a service away, or a failure of our own."""
        # ffsubsync writes ordinary INFO lines to stderr. Using stderr
        # alone hid the actual deterministic validation failure printed
        # to stdout and reduced a 6h backoff to the normal 10m retry.
        detail = self.detail
        rate_limited = subtitle_retry.is_rate_limit(detail)
        network = subtitle_retry.is_network_error(detail)
        # A network error or a 429 says nothing about the subtitles: the episode
        # keeps what it can play (OCR, raw unsynced, the bitmap source).
        transient = rate_limited or network
        # A failed validation must never leave an older generated cache
        # path playable. This matters after validation rules become
        # stricter: a cache file can still exist while the current run
        # explicitly rejects it.
        if not transient and not self._keep_ocr_fallback():
            self.db.clear_subtitle_selection(self.video, **self.owner)
        attempts = (0 if self.candidate_set_changed else self.attempts) + (0 if rate_limited else 1)
        delay = subtitle_retry.retry_delay_seconds(
            poll_minutes=self.config.agent.subtitle_poll_minutes, attempts=attempts, detail=detail
        )
        streak, exhausted = 0, False
        if not transient:
            delay = max(delay, self._source_delay())
            signature = subtitle_retry.failure_signature(detail, self.prepared.status)
            streak = self._count_failure(signature)
            if signature != "not_found":
                # The same error again: wait twice as long each time.
                delay = max(delay, self._failure_backoff(streak))
                exhausted = streak >= subtitle_retry.FAILURE_STREAK_CAP
            if attempts >= 2 and self._unidentified():
                # A file without a title or episode: Jimaku has nothing new for it
                # every half hour, once a day is enough.
                delay = max(delay, 24 * 3600.0)
        self._log(
            "RETRY step=subtitle.prepare",
            "attempts=%s delay_s=%s network_backoff=%s rate_limited=%s streak=%s exhausted=%s reason=%r",
            attempts,
            delay,
            network,
            rate_limited,
            streak,
            exhausted,
            detail or "Subtitles not found yet",
        )
        lowered = detail.casefold()
        if any(
            marker in lowered for marker in ("permission denied", "operation not permitted", "access denied")
        ):
            self._needs_action(detail or err("jobs.folderAccessRequired"), "grant_folder_access")
        elif self._jimaku_key_missing(lowered) and attempts >= 1:
            self._needs_action(detail or err("jobs.jimakuKeyRequired"), "configure_jimaku")
        elif rate_limited:
            self.db.reschedule_subtitle_job(
                self.video, detail or err("jobs.jimakuRateLimited"), delay, keep_priority=False, **self.owner
            )
        elif network:
            self.db.reschedule_subtitle_job(
                self.video,
                detail or err("jobs.subtitlesNotFoundYet"),
                delay,
                count_attempt=True,
                **self.owner,
            )
        elif exhausted:
            self._needs_action(detail or err("jobs.subtitlesNotFoundYet"), subtitle_retry.RETRY_EXHAUSTED)
        else:
            self._postpone(detail or err("jobs.subtitlesNotFoundYet"), delay)
        self._keep_ocr_fallback()
        return DONE

    def _jimaku_key_missing(self, detail: str) -> bool:
        return not self.config.jimaku.api_key.strip() and any(
            marker in detail
            for marker in (
                "jimaku api key",
                "jimaku key",
                # Details written in Russian by older versions.
                "api-ключ jimaku",
                "jimaku не настроен",
            )
        )
