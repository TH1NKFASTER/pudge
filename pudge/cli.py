from __future__ import annotations

from contextlib import closing
from dataclasses import replace

import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
from importlib.resources import files
from pathlib import Path
from typing import Any

from .anilist_tracking import (
    TrackingPayload,
    clear_pending_progress,
    create_tracking_file,
    load_mapping,
    mapping_key,
    parse_anilist_id,
    queue_pending_progress,
    read_tracking_file,
    save_mapping,
    send_queued_first,
    status_after_watch,
    update_tracking_media,
)
from .config import (
    DEFAULT_CONFIG_PATH,
    AppConfig,
    load_config,
    mpv_line_shortcut_env,
    write_default_config,
)
from .branding import APP_CLI, APP_NAME
from .database import Database, LATEST_SCHEMA_VERSION
from .consumption import ConsumptionLedger
from .filename import fold_search_title, normalize_title, parse_anime_filename
from .episode_numbering import (
    aliases_from_offset,
    episode_aliases_for_hint,
    has_external_rules,
    media_episode_from_release as shared_media_episode_from_release,
    resolve_episode_numbering,
)
from .language import IMAGE_SUBTITLE_EXTENSIONS, TEXT_SUBTITLE_EXTENSIONS, is_japanese_subtitle
from .llm import OllamaClient
from .local_search import find_local_subtitles
from .logging_utils import StageTimer, configure_logging, debug_log_dir, log_ignored, timed_step
from .media import MediaProbeError, TEXT_CODECS, find_embedded_japanese_subtitles
from .models import AniListAnime, EmbeddedSubtitle, JimakuEntry, SubtitleCandidate, VideoIdentity
from .ocr import OCRConversionError, OCRUnavailableError, image_subtitle_to_srt
from .foreground import clear_foreground, keep_foreground, mark_foreground
from .i18n import catalog_path, err, message, t, tn
from .pipeline_cache import (
    final_pipeline_cache_available,
    invalidate_final_pipeline_result,
    load_final_pipeline_result,
    save_final_pipeline_result,
)
from .player import MPV_MISSING_EXIT_CODE, MpvNotFoundError, build_mpv_command, run_mpv
from .runtime import python_executable
from .providers.anilist import AniListClient, AniListError
from .providers.jimaku import (
    JimakuClient,
    JimakuError,
    JimakuKeyRejected,
    JimakuRateLimited,
    find_7zip,
    find_bsdtar,
    materialize_jimaku_files,
)
from .subtitle_formats import clean_srt_for_playback, convert_to_plain_srt, parse_srt
from .subtitles.discovery import deduplicate_candidates
from .subtitles.jobs import SubtitleJobReporter
from .subtitles.models import SubtitleJobStage
from .subtitles.validation import quality_from_result


# The subtitle-alignment stack (pudge.syncing, timeline alignment) is only
# needed when a subtitle is prepared, not by the playback wrapper or the
# translation helpers mpv starts per episode (~8 MB per process).
def optimize_candidates(*args, **kwargs):
    from .subtitles.pipeline import optimize_candidates as run

    return run(*args, **kwargs)


def optimize_subtitle(*args, **kwargs):
    from .subtitles.pipeline import optimize_subtitle as run

    return run(*args, **kwargs)


def subtitle_quality_accepted(*args, **kwargs):
    from .subtitles.pipeline import subtitle_quality_accepted as run

    return run(*args, **kwargs)


from .subtitles.source_repairs import apply_known_source_repair


VIDEO_EXTENSIONS = {
    ".mkv",
    ".mp4",
    ".m4v",
    ".avi",
    ".mov",
    ".webm",
    ".ts",
    ".m2ts",
    ".mts",
    ".wmv",
    ".flv",
    ".ogv",
    ".mpeg",
    ".mpg",
    ".mpv",
    ".3gp",
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=APP_CLI,
        description="Starts mpv and automatically picks Japanese subtitles.",
    )
    parser.add_argument("videos", nargs="*", type=Path, help="One or more video files")
    parser.add_argument("--sub", type=Path, help="Use this subtitle file")
    parser.add_argument("--offline", action="store_true", help="Do not use AniList and Jimaku")
    parser.add_argument("--no-sync", action="store_true", help="Do not fix the timing")
    parser.add_argument("--resync", action="store_true", help="Ignore the retiming cache")
    parser.add_argument(
        "--force-search",
        action="store_true",
        help="Search external subtitles even when embedded Japanese ones exist",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Print the final mpv command without running it"
    )
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument(
        "--no-anilist-progress",
        action="store_true",
        help="Do not update AniList progress for this run",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=Path(os.environ.get("PUDGE_CONFIG", str(DEFAULT_CONFIG_PATH))),
    )
    parser.add_argument("--init-config", action="store_true", help="Create a config and exit")
    parser.add_argument("--doctor", action="store_true", help="Check dependencies and settings")
    parser.add_argument("--app", action="store_true", help=f"Open the {APP_NAME} app")
    parser.add_argument("--agent-once", action="store_true", help="Run the background agent once")
    parser.add_argument("--prepare-only", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--fast-play", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--embedded-sid", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--prepared-bitmap-sub", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--text-only", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--media-id", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--media-title", default="", help=argparse.SUPPRESS)
    parser.add_argument("--media-titles-json", default="[]", help=argparse.SUPPRESS)
    parser.add_argument("--media-synonyms-json", default="[]", help=argparse.SUPPRESS)
    parser.add_argument("--media-episodes", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--media-format", default="", help=argparse.SUPPRESS)
    parser.add_argument("--media-status", default="", help=argparse.SUPPRESS)
    parser.add_argument("--episode-hint", type=int, help=argparse.SUPPRESS)
    # Two episodes in one file (audit 17А): the last episode and where it starts.
    parser.add_argument("--episode-end-hint", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--part-boundary", type=float, help=argparse.SUPPRESS)
    parser.add_argument("--part", type=int, default=0, help=argparse.SUPPRESS)
    parser.add_argument("--skip-airing-lookup", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--previous-candidate-outcome", default="unknown", help=argparse.SUPPRESS)
    parser.add_argument("--previous-candidate-fingerprint", default="", help=argparse.SUPPRESS)
    # An upgrade check: the candidate set the current subtitles were already chosen from.
    parser.add_argument("--evaluated-candidate-fingerprint", default="", help=argparse.SUPPRESS)
    # The prepared subtitles in use: the new ones are read against them on the video's own track.
    parser.add_argument("--compare-with", type=Path, default=None, help=argparse.SUPPRESS)
    parser.add_argument(
        "--anilist-correct",
        metavar="ID_OR_URL",
        help="Pin an AniList ID to the anime of the given video",
    )
    parser.add_argument("--anilist-action", choices=["update", "correct"], help=argparse.SUPPRESS)
    parser.add_argument("--tracking-file", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--anilist-id", help=argparse.SUPPRESS)
    parser.add_argument("--manual", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--playback-save", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--export-episode-debug", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--playback-video", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--playback-position", type=float, default=0.0, help=argparse.SUPPRESS)
    parser.add_argument("--playback-duration", type=float, default=0.0, help=argparse.SUPPRESS)
    parser.add_argument("--playback-active-seconds", type=float, default=0.0, help=argparse.SUPPRESS)
    parser.add_argument("--start-at", type=float, default=0.0, help=argparse.SUPPRESS)
    parser.add_argument("--fullscreen", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--subtitle-translate", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--subtitle-prewarm-file", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--subtitle-prewarm-ipc", default="", help=argparse.SUPPRESS)
    parser.add_argument("--subtitle-prewarm-from", type=float, default=0.0, help=argparse.SUPPRESS)
    parser.add_argument("--subtitle-study-text", default="", help=argparse.SUPPRESS)
    parser.add_argument("--subtitle-study-context", default="", help=argparse.SUPPRESS)
    parser.add_argument("--subtitle-study-file", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--subtitle-study-time", type=float, help=argparse.SUPPRESS)
    parser.add_argument("--subtitle-study-secondary", default="", help=argparse.SUPPRESS)
    parser.add_argument("--subtitle-study-media-id", type=int, help=argparse.SUPPRESS)
    return parser


def _string_list(value: str) -> list[str]:
    try:
        payload = json.loads(value)
    except (TypeError, ValueError, json.JSONDecodeError):
        return []
    if not isinstance(payload, list):
        return []
    return [str(item).strip() for item in payload if str(item).strip()]


def _anime_hint_from_args(args: argparse.Namespace) -> AniListAnime | None:
    if args.media_id is None:
        return None
    title = str(args.media_title or "").strip() or str(args.media_id)
    titles = _string_list(args.media_titles_json)
    if title not in titles:
        titles.insert(0, title)
    return AniListAnime(
        id=int(args.media_id),
        titles=titles,
        synonyms=_string_list(args.media_synonyms_json),
        season_year=None,
        episodes=args.media_episodes,
        format=str(args.media_format or "").strip() or None,
        score=1000.0,
        status=str(getattr(args, "media_status", "") or "").strip().upper() or None,
    )


def _print_identity(identity: VideoIdentity) -> None:
    episode = f" episode={identity.episode}" if identity.episode is not None else ""
    season = f" season={identity.season}" if identity.season is not None else ""
    print(f"Anime: {identity.title!r}{season}{episode}")


def _drop_machine_translated(
    candidates: list[SubtitleCandidate], logger: object, video_name: str
) -> list[SubtitleCandidate]:
    """Keep machine-translated subtitles only when nothing else is left.

    A machine translation times well, so timing alone would pick it over the
    episode's real Japanese lines (Dorohedoro E11, "AI Translated From English").
    """
    from .subtitle_formats import subtitle_name_is_machine_translated

    machine = [c for c in candidates if subtitle_name_is_machine_translated(c.name or c.path.name)]
    if not machine or len(machine) == len(candidates):
        return candidates
    ids = {id(c) for c in machine}
    kept = [c for c in candidates if id(c) not in ids]
    logger.info(
        "RESULT step=subtitle.drop_machine_translated video=%s dropped=%s kept=%s names=%r",
        video_name,
        len(machine),
        len(kept),
        [c.name for c in machine][:3],
    )
    return kept


def _choose_with_optional_llm(
    candidates: list[SubtitleCandidate],
    identity: VideoIdentity,
    llm: OllamaClient | None,
    ambiguity_margin: float,
    *,
    allow_llm: bool = True,
) -> SubtitleCandidate | None:
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]
    margin = candidates[0].score - candidates[1].score
    if allow_llm and llm is not None and margin < ambiguity_margin:
        index = llm.select_subtitle(identity, candidates)
        if index is not None:
            return candidates[index]
    return candidates[0]


def _confident_raw_unsynced_candidate(
    candidates: list[SubtitleCandidate],
    *,
    expected_episode: int | None,
    manually_selected: bool,
    minimum_score: float,
    alignment_result: dict[str, object] | None = None,
    video: Path | None = None,
    cache_dir: Path | None = None,
    ffprobe_path: str | None = None,
) -> SubtitleCandidate | None:
    """Return a text candidate safe to expose *raw* after sync failure.

    This does not claim the timing is good.  It only claims we are confident
    enough about the subtitle identity that offering it for manual mpv timing is
    preferable to hiding it completely. Among several such candidates the one
    whose raw timing looks closest wins (``_rank_raw_fallback_candidates``).
    """
    disqualified_paths: set[str] = set()
    exact_identity_paths: set[str] = set()
    if isinstance(alignment_result, dict):
        for key in ("quality_fallback_attempts", "guard_rejected_candidates"):
            attempts = alignment_result.get(key)
            if not isinstance(attempts, list):
                continue
            for attempt in attempts:
                if not isinstance(attempt, dict):
                    continue
                raw_path = str(attempt.get("path") or "").strip()
                if not raw_path:
                    continue
                resolved = str(Path(raw_path).expanduser().resolve())
                if bool(attempt.get("raw_fallback_disqualified")):
                    disqualified_paths.add(resolved)
                elif bool(attempt.get("raw_fallback_needs_exact_identity")):
                    # No trustworthy time map (TV-cut subtitles for a BD video): shown raw,
                    # "not aligned", only when the subtitle is this exact episode.
                    exact_identity_paths.add(resolved)

    qualifying: list[SubtitleCandidate] = []
    for candidate in candidates:
        if candidate.path.suffix.casefold() not in TEXT_SUBTITLE_EXTENSIONS:
            continue
        if not candidate.path.is_file():
            continue
        if manually_selected:
            return candidate
        if str(candidate.path.expanduser().resolve()) in disqualified_paths:
            continue
        if not candidate.verified_japanese:
            continue
        if expected_episode is None or candidate.episode != int(expected_episode):
            continue
        if float(candidate.score) < float(minimum_score):
            continue
        if str(candidate.details.get("episode_match") or "") in {
            "mismatch",
            "range_mismatch",
        }:
            continue
        if str(candidate.path.expanduser().resolve()) in exact_identity_paths and not (
            str(candidate.details.get("episode_match") or "") == "exact"
            and candidate.details.get("entry_anilist_match") is not False
        ):
            continue
        qualifying.append(candidate)
    if len(qualifying) < 2:
        return qualifying[0] if qualifying else None
    return _rank_raw_fallback_candidates(
        qualifying,
        alignment_result=alignment_result,
        video=video,
        cache_dir=cache_dir,
        ffprobe_path=ffprobe_path,
    )[0]


# A raw candidate whose rough timing is this far off is shown only when every other is too.
_RAW_FALLBACK_FAR_OFF_SECONDS = 5.0
_RELEASE_GROUP_RE = re.compile(r"^\s*\[([^\]]+)\]")


def _raw_timing_evidence(
    candidate: SubtitleCandidate,
    *,
    alignment_result: dict[str, object] | None,
    video: Path | None,
    cache_dir: Path | None,
    duration: float | None,
) -> dict[str, float | bool | None]:
    """Rough evidence of where a raw (unaligned) candidate's timing sits.

    - ``offset``: the strongest constant offset of its raw lines against the video's
      embedded timing track (``estimate_constant_subtitle_offsets``);
    - ``activity``: how well its raw lines cover the timing track's speech;
    - ``overshoot``: seconds its last line runs past the end of the video;
    - ``score``: the alignment score of the attempt already made with it;
    - ``group``: its release group is the video's.
    """
    from .syncing import compare_timing_activity, estimate_constant_subtitle_offsets

    evidence: dict[str, float | bool | None] = {
        "offset": None,
        "activity": None,
        "overshoot": None,
        "score": None,
        "group": False,
    }
    result = alignment_result if isinstance(alignment_result, dict) else {}
    resolved = str(candidate.path.expanduser().resolve())
    for key in ("quality_fallback_attempts", "guard_rejected_candidates", "candidate_results"):
        rows = result.get(key)
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict):
                continue
            same = (row.get("path") and str(Path(str(row["path"])).expanduser().resolve()) == resolved) or (
                not row.get("path") and row.get("name") == candidate.name
            )
            if same and row.get("alignment_score") is not None:
                try:
                    evidence["score"] = max(float(row["alignment_score"]), float(evidence["score"] or 0.0))
                except (TypeError, ValueError):
                    pass
    raw = candidate.path
    try:
        if raw.suffix.casefold() != ".srt" and cache_dir is not None:
            raw, _conversion = convert_to_plain_srt(raw, cache_dir, force=False, verbose=False)
        cues = parse_srt(raw) if raw.suffix.casefold() == ".srt" else []
    except Exception:  # best-effort evidence only
        log_ignored()
        cues = []
    if cues and duration:
        evidence["overshoot"] = max(0.0, max(float(end) for _start, end, _text in cues) - float(duration))
    reference_value = str(result.get("timing_reference") or "").strip()
    reference = Path(reference_value) if reference_value else None
    if cues and reference is not None and reference.is_file():
        try:
            estimates = estimate_constant_subtitle_offsets(raw, reference, maximum_results=1)
            if estimates and estimates[0].get("available"):
                evidence["offset"] = float(estimates[0]["offset_seconds"])
            activity = compare_timing_activity(raw, reference)
            if activity.get("available"):
                evidence["activity"] = float(activity.get("weighted") or 0.0)
        except Exception:  # best-effort evidence only
            log_ignored()
    if video is not None:
        video_group = _RELEASE_GROUP_RE.match(video.name)
        candidate_group = _RELEASE_GROUP_RE.match(candidate.name)
        evidence["group"] = bool(
            video_group
            and candidate_group
            and video_group.group(1).casefold() == candidate_group.group(1).casefold()
        )
    return evidence


def _rank_raw_fallback_candidates(
    candidates: list[SubtitleCandidate],
    *,
    alignment_result: dict[str, object] | None = None,
    video: Path | None = None,
    cache_dir: Path | None = None,
    ffprobe_path: str | None = None,
) -> list[SubtitleCandidate]:
    """Order raw fallbacks by their rough timing, closest first; ties keep the given order.

    BLUE REFLECTION RAY E07: two exact-episode TV-cut files, both with rejected maps; the
    first one listed was ~214 s off, the other ~0.4 s. A candidate the evidence shows more
    than 5 s off (constant offset to the embedded timing track, or running more than 5 s
    past the end of the video) never wins over one that is not; then come the timing
    track's coverage, the smaller offset and overshoot, the attempt's score and the
    release group. Without any evidence the order stays as it was.
    """
    duration: float | None = None
    if video is not None and ffprobe_path:
        try:
            from .syncing import _probe_duration

            duration = _probe_duration(video, ffprobe_path)
        except Exception:  # best-effort evidence only
            log_ignored()
            duration = None
    evidence = [
        _raw_timing_evidence(
            candidate, alignment_result=alignment_result, video=video, cache_dir=cache_dir, duration=duration
        )
        for candidate in candidates
    ]

    def key(index: int) -> tuple[object, ...]:
        row = evidence[index]
        offset = row["offset"]
        overshoot = row["overshoot"]
        far = bool(
            (offset is not None and abs(float(offset)) > _RAW_FALLBACK_FAR_OFF_SECONDS)
            or (overshoot is not None and float(overshoot) > _RAW_FALLBACK_FAR_OFF_SECONDS)
        )
        return (
            far,
            -round(float(row["activity"]), 2) if row["activity"] is not None else 0.0,
            round(abs(float(offset)), 1) if offset is not None else 0.0,
            round(float(overshoot), 1) if overshoot is not None else 0.0,
            -float(row["score"]) if row["score"] is not None else 0.0,
            not bool(row["group"]),
            index,
        )

    return [candidates[index] for index in sorted(range(len(candidates)), key=key)]


def _webvtt_candidates_as_srt(
    candidates: list[SubtitleCandidate], cache_dir: Path
) -> list[SubtitleCandidate]:
    """WebVTT candidates on their converted SRT (name, score and details kept).

    The sync engines take .srt/.ass/.ssa: a .vtt file was refused by every one of them
    ("alass_unsupported_format") and converted only after that, when it was already
    rejected. One that cannot be converted stays as it is."""
    result: list[SubtitleCandidate] = []
    for candidate in candidates:
        if candidate.path.suffix.casefold() == ".vtt":
            try:
                converted, _conversion = convert_to_plain_srt(candidate.path, cache_dir, force=False)
            except OSError:
                converted = candidate.path
            if converted != candidate.path:
                candidate = replace(candidate, path=converted)
        result.append(candidate)
    return result


def _deduplicate_subtitle_candidates(
    candidates: list[SubtitleCandidate],
    cache_dir: Path,
    *,
    ffmpeg_path: str,
) -> tuple[list[SubtitleCandidate], int]:
    # Compatibility wrapper for callers/tests from the pre-package pipeline.
    return deduplicate_candidates(candidates, cache_dir, ffmpeg_path=ffmpeg_path)


def _subtitle_candidate_set_fingerprint(candidates: list[SubtitleCandidate]) -> str:
    """Stable, cheap identity for the currently discoverable subtitle set."""
    rows: list[dict[str, object]] = []
    for candidate in candidates:
        details = candidate.details if isinstance(candidate.details, dict) else {}
        path = Path(candidate.path)
        content_hash = ""
        size = 0
        try:
            size = int(path.stat().st_size)
            if path.suffix.casefold() in TEXT_SUBTITLE_EXTENSIONS and size <= 10 * 1024 * 1024:
                content_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            pass
        rows.append(
            {
                "source": str(candidate.source or ""),
                "name": str(candidate.name or ""),
                "episode": candidate.episode,
                "url": str(details.get("url") or ""),
                "suffix": path.suffix.casefold(),
                "size": size,
                "content": content_hash,
            }
        )
    payload = json.dumps(
        sorted(rows, key=lambda row: json.dumps(row, sort_keys=True, ensure_ascii=False)),
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _choose_anilist(
    candidates: list[AniListAnime],
    identity: VideoIdentity,
    llm: OllamaClient | None,
    ambiguity_margin: float,
) -> AniListAnime | None:
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]
    margin = candidates[0].score - candidates[1].score
    if llm is not None and margin < ambiguity_margin:
        index = llm.select_anilist(identity, candidates)
        if index is not None:
            return candidates[index]
    return candidates[0]


def _resolve_anilist(
    identity: VideoIdentity,
    config: AppConfig,
    llm: OllamaClient | None,
    verbose: bool,
    *,
    access_token: str = "",
) -> AniListAnime | None:
    if not config.anilist.enabled:
        return None
    client = AniListClient(config.anilist.endpoint, access_token=access_token)
    try:
        candidates = client.search(identity)
        if verbose:
            for item in candidates[:8]:
                print(f"  AniList {item.score:6.1f} id={item.id} titles={item.titles}")
        return _choose_anilist(candidates, identity, llm, config.llm.ambiguity_margin)
    except AniListError as exc:
        print(exc)
        return None
    finally:
        client.close()


def _episode_airing_at(
    anime: AniListAnime | None,
    identity: VideoIdentity,
    config: AppConfig,
    verbose: bool,
) -> int | None:
    if anime is None or identity.episode is None or not config.anilist.enabled:
        return None
    cache_dir = config.paths.cache_dir / "anilist-airing"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path = cache_dir / f"{anime.id}-{identity.episode}.json"
    now = time.time()
    try:
        payload = json.loads(cache_path.read_text(encoding="utf-8"))
        airing_at = int(payload.get("airing_at") or 0)
        fetched_at = float(payload.get("fetched_at") or 0)
        if airing_at > 0:
            return airing_at
        if now - fetched_at < 6 * 3600:
            return None
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        pass

    client = AniListClient(config.anilist.endpoint, access_token=config.anilist.access_token)
    try:
        airing_at = client.episode_airing_at(anime.id, identity.episode)
    except AniListError as exc:
        if verbose:
            print(f"AniList: episode air date unavailable: {exc}")
        return None
    finally:
        client.close()

    try:
        cache_path.write_text(
            json.dumps({"airing_at": airing_at or 0, "fetched_at": now}),
            encoding="utf-8",
        )
    except OSError:
        pass
    if verbose and airing_at:
        print(
            f"AniList: episode {identity.episode} aired "
            f"{time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime(airing_at))}"
        )
    return airing_at


def _library_anilist_hint(video: Path, config: AppConfig) -> AniListAnime | None:
    """Reuse the authoritative AniList identity already stored by the app.

    The standalone CLI historically re-guessed a title from the release filename.
    That is especially unsafe for absolute-numbered split cours (e.g. BLEACH
    S17E43 parsing as "Bleach 2004") even though the Library DB already knows
    the exact media id.  Prefer that local identity and avoid unnecessary AniList
    search traffic.
    """
    try:
        db = Database(config.library.database_path, initialize=False)
        episode = db.episode_by_path(video.expanduser().resolve())
        if episode is None or episode.media_id is None:
            return None
        anime = db.get_anime(int(episode.media_id))
        if anime is None:
            return None
        titles = list(
            dict.fromkeys(
                [str(anime.title or "").strip(), *[str(v).strip() for v in anime.titles if str(v).strip()]]
            )
        )
        titles = [value for value in titles if value]
        return AniListAnime(
            id=int(anime.media_id),
            titles=titles or [str(anime.media_id)],
            synonyms=[str(v).strip() for v in anime.synonyms if str(v).strip()],
            season_year=anime.season_year,
            episodes=anime.episodes,
            format=anime.format,
            score=1000.0,
        )
    except Exception:
        log_ignored()
        return None


def _resolve_tracking_anilist(
    video: Path,
    identity: VideoIdentity,
    config: AppConfig,
    llm: OllamaClient | None,
    verbose: bool,
) -> tuple[AniListAnime | None, str]:
    key = mapping_key(video, identity)
    library_hint = _library_anilist_hint(video, config)
    if library_hint is not None:
        if verbose:
            print(f"AniList: match from Library id={library_hint.id}, titles={library_hint.titles}")
        save_mapping(
            config.paths.cache_dir,
            key,
            library_hint,
            ttl_hours=config.anilist.mapping_cache_hours,
        )
        return library_hint, key
    cached = load_mapping(config.paths.cache_dir, key)
    if cached is not None:
        if verbose:
            print(f"AniList: match from cache id={cached.id}, titles={cached.titles}")
        return cached, key

    anime = _resolve_anilist(
        identity,
        config,
        llm,
        verbose,
        access_token=config.anilist.access_token,
    )
    if anime is not None:
        save_mapping(
            config.paths.cache_dir,
            key,
            anime,
            ttl_hours=config.anilist.mapping_cache_hours,
        )
    return anime, key


def _remembered_subtitle_delay_for_launch(
    config: AppConfig, video: Path, subtitle: Path | None, subtitle_id: int | None
) -> float | None:
    """The mpv sub-delay stored for this video and subtitle (never blocks playback)."""
    if subtitle is None and subtitle_id is None:
        return None
    try:
        database_path = config.library.database_path.expanduser()
        if not database_path.is_file():
            return None
        from .playback_save import _library_subtitle_source
        from .subtitle_delay import remembered_subtitle_delay

        db = Database(database_path, initialize=False)
        resolved = video.expanduser().resolve()
        episode = db.episode_by_path(resolved)
        # A delay set on the iPhone/iPad belongs to the library subtitle this one is made from.
        source = (
            _library_subtitle_source(
                episode,
                str(subtitle) if subtitle is not None else None,
                subtitle_id,
                config.paths.cache_dir,
            )
            if episode is not None
            else ""
        )
        return remembered_subtitle_delay(
            db,
            resolved,
            subtitle=subtitle,
            embedded_sid=None if subtitle is not None else subtitle_id,
            source=source,
        )
    except Exception as exc:  # noqa: BLE001 - optional convenience
        configure_logging().warning("FAIL step=mpv.sub_delay video=%s error=%r", video.name, str(exc)[:200])
        return None


def _episode_release_identity(config: AppConfig, row: object) -> str:
    """The release (video group + subtitle family) of a library row, "" when unknown."""
    from .pipeline_cache import final_pipeline_manifest
    from .subtitle_delay import release_identity

    video = Path(getattr(row, "video_path"))
    manifest = final_pipeline_manifest(video, config)
    if not manifest:
        return ""
    row_subtitle = getattr(row, "subtitle_path", None)
    row_sid = getattr(row, "embedded_subtitle_id", None)
    stored_subtitle = str(manifest.get("subtitle") or "").strip()
    if row_subtitle is not None:
        # The manifest must describe the subtitle the row has now.
        try:
            if not stored_subtitle or Path(stored_subtitle).resolve() != Path(row_subtitle).resolve():
                return ""
        except OSError:
            return ""
    elif row_sid is None or stored_subtitle or str(manifest.get("subtitle_id")) != str(row_sid):
        return ""
    try:
        from .release_parser import parse_release_name

        group = parse_release_name(video.name).group
    except Exception:  # noqa: BLE001 - the name family is used instead
        log_ignored()
        group = ""
    return release_identity(
        video.name,
        release_group=group,
        subtitle_source=str(manifest.get("source") or ""),
        raw_subtitle_name=Path(str(manifest.get("raw_source") or "")).name,
        embedded_sid=row_sid if row_subtitle is None else None,
    )


def _carried_subtitle_delay_for_launch(
    config: AppConfig, video: Path, subtitle: Path | None, subtitle_id: int | None
) -> float | None:
    """A delay the viewer set on other episodes of the same release, for an episode without
    one (stored as "carried" for this video; never blocks playback)."""
    if subtitle is None and subtitle_id is None:
        return None
    try:
        database_path = config.library.database_path.expanduser()
        if not database_path.is_file():
            return None
        from .playback_save import _library_subtitle_source
        from .subtitle_delay import carried_delay_suggestion, remember_carried_delay

        db = Database(database_path, initialize=False)
        resolved = video.expanduser().resolve()
        episode = db.episode_by_path(resolved)
        if episode is None or episode.media_id is None:
            return None
        source = _library_subtitle_source(
            episode, str(subtitle) if subtitle is not None else None, subtitle_id, config.paths.cache_dir
        )
        if not source:
            return None  # mpv plays something else than the library's subtitle
        releases: dict[str, str] = {}

        def release_of(row: object) -> str:
            key = str(getattr(row, "video_path"))
            if key not in releases:
                try:
                    releases[key] = _episode_release_identity(config, row)
                except (OSError, ValueError):
                    releases[key] = ""
            return releases[key]

        suggestion = carried_delay_suggestion(
            db, episode, db.episodes(int(episode.media_id)), release_of=release_of
        )
        if suggestion is None:
            return None
        seconds, episodes, release = suggestion
        stored = remember_carried_delay(
            db,
            resolved,
            seconds,
            subtitle=subtitle,
            embedded_sid=None if subtitle is not None else subtitle_id,
            source=source,
            episodes=episodes,
            release=release,
        )
        return seconds if stored else None
    except Exception as exc:  # noqa: BLE001 - optional convenience
        configure_logging().warning(
            "FAIL step=mpv.sub_delay_carry video=%s error=%r", video.name, str(exc)[:200]
        )
        return None


def _run_playback_save(args: argparse.Namespace, config: AppConfig) -> int:
    if args.playback_video is None:
        return 2
    video = args.playback_video.expanduser().resolve()
    try:
        database = Database(config.library.database_path, initialize=False)
        # Record the bounded active interval before mutating resume progress so
        # the ledger can retain the previous media-clock locator. Ledger
        # failures must never block ordinary resume-position persistence.
        try:
            ConsumptionLedger(database).record_anime_playback(
                video,
                position=args.playback_position,
                duration=args.playback_duration,
                active_seconds=args.playback_active_seconds,
            )
        except Exception as exc:
            print(f"Consumption ledger warning: {exc}", file=sys.stderr)
        try:
            from .watch_coverage import record_mpv_heartbeat

            record_mpv_heartbeat(
                database,
                database.episode_by_path(video),
                position=args.playback_position,
                duration=args.playback_duration,
                active_seconds=args.playback_active_seconds,
            )
        except Exception as exc:  # noqa: BLE001 - never blocks saving the place
            print(f"Watch coverage warning: {exc}", file=sys.stderr)
        database.record_playback(
            video,
            args.playback_position,
            args.playback_duration,
            args.playback_active_seconds,
        )
    except Exception as exc:
        print(f"Playback save warning: {exc}", file=sys.stderr)
        return 1
    return 0


def _log_anilist_progress(media_id: int, episode: int, outcome: str, **details: object) -> None:
    """One runtime-log line per AniList progress update from the mpv tracker."""
    try:
        logger = configure_logging()
        extra = "".join(f" {key}={value!r}" for key, value in details.items())
        logger.info(
            "RESULT step=anilist.progress_update media_id=%s episode=%s outcome=%s%s",
            media_id,
            episode,
            outcome,
            extra,
        )
    except Exception:  # noqa: BLE001 - logging never blocks counting
        pass


def _count_watch_locally(
    config: AppConfig,
    payload: TrackingPayload,
    target_episode: int,
    *,
    part_one: bool,
    double: bool,
    part_key: str,
    list_status: str,
) -> None:
    """Apply a counted watch to the library: progress, watched state, cleanup."""
    if part_one:
        # Episode one of a two-episode file: progress only; the file stays
        # until episode two is watched.
        try:
            database = Database(config.library.database_path, initialize=False)
            database.raise_anime_progress(payload.media_id, payload.episode)
            if list_status:
                database.set_anime_status(payload.media_id, list_status)
            evidence = database.playback_evidence(Path(payload.video))
            database.set_state(part_key, f"{float(evidence.get('active_seconds') or 0.0):.1f}")
        except Exception as part_exc:  # noqa: BLE001 - AniList is already updated or queued
            print(f"AniList part progress warning: {part_exc}", file=sys.stderr)
        return
    try:
        from .watch_coverage import clear as clear_coverage

        coverage_path = _coverage_path(config, Path(payload.video))
        if coverage_path:
            clear_coverage(Database(config.library.database_path, initialize=False), coverage_path)
    except Exception:  # noqa: BLE001 - never blocks counting
        log_ignored()
    try:
        cleanup_db = Database(config.library.database_path, initialize=False)
        scheduled = cleanup_db.schedule_cleanup(
            Path(payload.video),
            config.agent.delete_after_watched_hours,
            list_status=list_status,
            media_id=payload.media_id,
            episode=target_episode,
        )
        if double:
            cleanup_db.delete_state(part_key)
        if not scheduled:
            print(
                "AniList cleanup queue warning: local episode row was not found",
                file=sys.stderr,
            )
    except Exception as cleanup_exc:
        print(f"AniList cleanup queue warning: {cleanup_exc}", file=sys.stderr)


def _coverage_path(config: AppConfig, video: Path) -> str:
    """The library row's path of the video (the key of its watched parts), "" when unknown."""
    try:
        database = Database(config.library.database_path, initialize=False)
        for candidate in (video.expanduser(), video.expanduser().resolve()):
            episode = database.episode_by_path(candidate)
            if episode is not None:
                return str(episode.video_path)
    except Exception:  # noqa: BLE001 - the credit of this device alone still applies
        log_ignored()
    return ""


def _watch_coverage(config: AppConfig, video_path: str) -> float:
    try:
        from .watch_coverage import coverage

        return coverage(Database(config.library.database_path, initialize=False), video_path)
    except Exception:  # noqa: BLE001
        log_ignored()
        return 0.0


def _note_end_reached(config: AppConfig, video_path: str, duration: float) -> None:
    try:
        from .watch_coverage import record

        record(
            Database(config.library.database_path, initialize=False),
            video_path,
            duration=duration,
            end_reached=True,
        )
    except Exception:  # noqa: BLE001
        log_ignored()


def _run_anilist_action(args: argparse.Namespace, config: AppConfig) -> int:
    if args.tracking_file is None:
        print("Error: tracking file is not set", file=sys.stderr)
        return 2
    try:
        payload = read_tracking_file(args.tracking_file.expanduser())
    except (OSError, KeyError, TypeError, ValueError) as exc:
        print(f"Error reading the tracking file: {exc}", file=sys.stderr)
        return 2

    lang = config.ui.language
    if not config.anilist.access_token:
        print("OSD:" + t("osd.anilistTokenMissing", lang=lang))
        return 1

    client = AniListClient(config.anilist.endpoint, access_token=config.anilist.access_token)
    try:
        if args.anilist_action == "correct":
            if not args.anilist_id:
                print("OSD:" + t("osd.anilistIdRequired", lang=lang))
                return 2
            media_id = parse_anilist_id(args.anilist_id)
            anime = client.get_anime(media_id)
            save_mapping(
                config.paths.cache_dir,
                payload.mapping_key,
                anime,
                corrected=True,
                ttl_hours=config.anilist.mapping_cache_hours,
            )
            updated_payload = update_tracking_media(args.tracking_file, anime)
            title = anime.titles[0] if anime.titles else str(media_id)
            print(f"ANILIST_ID:{media_id}")
            print("OSD:" + t("osd.anilistCorrected", lang=lang, title=title, id=media_id))
            if updated_payload.episode > (anime.episodes or updated_payload.episode):
                print("OSD:" + t("osd.episodeExceedsAnilistCount", lang=lang))
            return 0

        episode_end = getattr(payload, "episode_end", None)
        part_boundary = getattr(payload, "part_boundary", None)
        double = episode_end is not None and episode_end == payload.episode + 1
        part_one = double and int(getattr(args, "part", 0) or 0) == 1
        target_episode = episode_end if double and not part_one else payload.episode
        part_key = f"double_episode_part_one:{Path(payload.video).expanduser()}"
        if not args.manual and config.playback.enabled:
            evidence = Database(config.library.database_path, initialize=False).playback_evidence(
                Path(payload.video)
            )
            duration = float(evidence.get("duration") or 0.0)
            active = float(evidence.get("active_seconds") or 0.0)
            # Parts watched on another device (the iPad) count too: the union of what was
            # seen anywhere, overlaps once (watch_coverage).
            coverage_path = _coverage_path(config, Path(payload.video))
            if coverage_path:
                active = max(active, _watch_coverage(config, coverage_path))
            required = max(180.0, duration * 0.65) if duration > 0 else 300.0
            if double and duration > 0:
                boundary = part_boundary if part_boundary and 0 < part_boundary < duration else duration / 2
                if part_one:
                    required = max(180.0, boundary * 0.65)
                else:
                    # The second episode needs 65 % of its own half on top of
                    # what was already counted for the first one (audit 17А).
                    database = Database(config.library.database_path, initialize=False)
                    counted = database.get_state(part_key, "")
                    anime_row = database.get_anime(payload.media_id)
                    second_half = max(180.0, (duration - boundary) * 0.65)
                    if counted:
                        required = float(counted) + second_half
                    elif anime_row is not None and int(anime_row.progress or 0) >= payload.episode:
                        required = second_half
            if active + 0.5 < required:
                if coverage_path and not part_one:
                    # The end was reached here: parts sent later by the iPad (offline until
                    # now) count the episode once the union is enough (iphone_media).
                    _note_end_reached(config, coverage_path, duration)
                print("ANILIST_DEFERRED:1")
                print(
                    "OSD:"
                    + t(
                        "osd.anilistNotCounted",
                        lang=lang,
                        active=f"{active / 60:.1f}",
                        required=f"{required / 60:.1f}",
                    )
                )
                return 3

        # Queued before AniList is asked: if the request fails, or mpv closes
        # and kills this helper, the next list refresh still counts the episode.
        pending_db: Database | None = None
        asked_at = time.time()
        try:
            pending_db = Database(config.library.database_path, initialize=False)
            queue_pending_progress(
                pending_db,
                media_id=payload.media_id,
                episode=target_episode,
                total_episodes=payload.total_episodes,
                video=payload.video,
                part_one=part_one,
            )
        except Exception as pending_exc:  # noqa: BLE001 - the update itself still runs
            pending_db = None
            print(f"AniList pending queue warning: {pending_exc}", file=sys.stderr)
        try:
            if pending_db is not None:
                send_queued_first(
                    pending_db, client, config, configure_logging(), payload.media_id, until=asked_at
                )
            result = client.update_progress(
                payload.media_id,
                target_episode,
                payload.total_episodes,
                add_if_missing=config.anilist.add_if_missing,
                update_when_rewatching=config.anilist.update_when_rewatching,
                completed_to_rewatching_on_episode_one=(
                    config.anilist.completed_to_rewatching_on_episode_one
                ),
                complete_current_final=config.anilist.complete_current_final,
                complete_rewatching_final=config.anilist.complete_rewatching_final,
            )
        except AniListError as exc:
            _log_anilist_progress(payload.media_id, target_episode, "queued", error=str(exc))
            if pending_db is None:
                raise
            # Watched is true now, whatever AniList answers: Home moves on, the
            # file is scheduled for deletion, and every list refresh lays the
            # queued episode over AniList's progress until AniList has it.
            _count_watch_locally(
                config,
                payload,
                target_episode,
                part_one=part_one,
                double=double,
                part_key=part_key,
                list_status=status_after_watch(
                    pending_db.get_anime(payload.media_id), target_episode, payload.total_episodes, config
                ),
            )
            print("OSD:" + t("osd.anilistQueued", lang=lang, error=message(str(exc), lang)))
            print(str(exc), file=sys.stderr)
            return 0
        if pending_db is not None:
            try:
                clear_pending_progress(pending_db, payload.media_id, target_episode)
            except Exception as pending_exc:  # noqa: BLE001
                print(f"AniList pending queue warning: {pending_exc}", file=sys.stderr)
        reason = str(result.get("reason") or "")
        _log_anilist_progress(
            payload.media_id,
            target_episode,
            reason or ("updated" if result.get("updated") else "unchanged"),
            progress=result.get("progress"),
        )
        if bool(result.get("updated")) or reason == "already_at_or_above":
            _count_watch_locally(
                config,
                payload,
                target_episode,
                part_one=part_one,
                double=double,
                part_key=part_key,
                list_status=str(result.get("status") or ""),
            )

        if result.get("updated") and double:
            print("OSD:" + t("status.episodeCounted", lang=lang, episode=target_episode))
        elif result.get("updated"):
            print("OSD:" + t("osd.entryCounted", lang=lang))
        elif reason == "already_at_or_above":
            print("OSD:" + t("osd.anilistProgressAlready", lang=lang, progress=str(result.get("progress"))))
        elif reason == "not_on_list":
            print("OSD:" + t("osd.anilistNotOnList", lang=lang))
        elif reason == "rewatching_disabled":
            print("OSD:" + t("osd.anilistRewatchDisabled", lang=lang))
        elif reason == "status_not_modifiable":
            print("OSD:" + t("osd.anilistStatusUnchanged", lang=lang, status=result.get("status") or "-"))
        else:
            print("OSD:" + t("osd.anilistNoUpdateNeeded", lang=lang))
        return 0
    except (AniListError, ValueError) as exc:
        print("OSD:" + t("osd.anilistError", lang=lang, error=message(str(exc), lang)))
        print(str(exc), file=sys.stderr)
        return 1
    finally:
        client.close()


def _correct_anilist_mapping(
    video: Path,
    value: str,
    config: AppConfig,
) -> int:
    if not config.anilist.access_token:
        print(t("cli.anilistCorrectNeedsToken"), file=sys.stderr)
        return 1
    video = video.expanduser().resolve()
    identity = parse_anime_filename(video.name)
    key = mapping_key(video, identity)
    client = AniListClient(config.anilist.endpoint, access_token=config.anilist.access_token)
    try:
        anime = client.get_anime(parse_anilist_id(value))
        save_mapping(
            config.paths.cache_dir,
            key,
            anime,
            corrected=True,
            ttl_hours=config.anilist.mapping_cache_hours,
        )
    except (AniListError, ValueError) as exc:
        print(t("error.generic", error=message(str(exc))), file=sys.stderr)
        return 1
    finally:
        client.close()
    title = anime.titles[0] if anime.titles else str(anime.id)
    print(t("cli.anilistMappingSaved", title=title, id=anime.id))
    return 0


def _tracking_episode_from_hint(
    anime: AniListAnime, episode_hint: int, config: AppConfig, logger
) -> tuple[AniListAnime, int] | None:
    """Resolve a GUI/release episode hint to AniList-entry-local progress.

    Library filenames may intentionally retain release absolute numbering (for
    example BLEACH episode 43 for cour-local episode 3). AniList progress must
    never receive that absolute number.
    """
    episode_hint = int(episode_hint)
    total = int(anime.episodes or 0)
    if episode_hint < 1:
        return None
    if not total or episode_hint <= total:
        return anime, episode_hint

    relative = shared_media_episode_from_release(
        anime,
        episode_hint,
        config,
        logger,
        allow_network=False,
    )
    if relative is not None:
        logger.info(
            "RESULT step=anilist.tracking_episode media_id=%s absolute=%s relative=%s source=cache",
            anime.id,
            episode_hint,
            relative,
        )
        return anime, relative

    client = AniListClient(config.anilist.endpoint, access_token=config.anilist.access_token)
    try:
        resolved = client.resolve_absolute_episode(anime, episode_hint)
    except (AniListError, OSError, ValueError) as exc:
        logger.info(
            "SKIP step=anilist.tracking_episode media_id=%s absolute=%s reason=%r",
            anime.id,
            episode_hint,
            exc,
        )
        return None
    finally:
        client.close()
    if resolved is None:
        return None
    target, relative, _chain = resolved
    if target.episodes is not None and not (1 <= int(relative) <= int(target.episodes)):
        return None
    logger.info(
        "RESULT step=anilist.tracking_episode media_id=%s target_media_id=%s absolute=%s relative=%s source=anilist",
        anime.id,
        target.id,
        episode_hint,
        relative,
    )
    return target, int(relative)


def _anilist_episode(identity: VideoIdentity, anime: AniListAnime) -> int | None:
    if identity.episode is not None and identity.episode > 0:
        if anime.episodes is not None and identity.episode > anime.episodes:
            return None
        return identity.episode
    # Movies and one-entry Specials/OVAs often have no episode number in the
    # filename. AniList still expects progress=1 for them. Previously only the
    # MOVIE format received a tracker, so one-entry SPECIAL titles such as
    # "Boku no Hero Academia: I am a hero too" silently launched without the
    # Ctrl+A/automatic progress environment.
    if anime.episodes == 1 or (anime.format or "").upper() == "MOVIE":
        return 1
    return None


def _jimaku_entry_anilist_conflicts(
    entry: JimakuEntry,
    anime: AniListAnime | None,
) -> bool:
    # Both IDs are authoritative. A different linked AniList work/season must
    # never become a timing/quality fallback for the requested anime.
    if anime is None or entry.anilist_id is None:
        return False
    try:
        return int(entry.anilist_id) != int(anime.id)
    except (TypeError, ValueError):
        return False


def _cached_relation_graph_episode_offset(
    anime: AniListAnime,
    config: AppConfig,
) -> int | None:
    try:
        db = Database(config.library.database_path, initialize=False)
        result = resolve_episode_numbering(
            anime,
            1,
            config,
            None,
            db=db,
            allow_network=False,
        )
    except Exception:
        log_ignored()
        return None
    return int(result.offset) if result.offset else None


def _season_zero_series_numbers(video: Path, requested_episode: int | None) -> tuple[int, ...]:
    """The series' own numbers a season-0 file name carries besides its S00 number.

    "Baccano - S00E01 - Episode 14 - OVA 1": the special is S00E01 for TVDB, while
    Jimaku's entry of the specials numbers its files 14, 15, 16 as the DVDs did. Only
    file numbers a Jimaku lookup may also try; the timing check still decides.
    """
    if requested_episode is None:
        return ()
    from .release_parser import parse_release_name

    parsed = parse_release_name(video.name)
    if parsed.season != 0:
        return ()
    numbers: list[int] = []
    for raw in parsed.raw_episodes or ():
        try:
            number = int(str(raw))
        except ValueError:
            continue
        if number > 0 and number != int(requested_episode) and number not in numbers:
            numbers.append(number)
    # The parser's episode list depends on the anitopy build (the Mac's returned only the S00
    # number): an explicit "Episode 14" in the name counts as well.
    import re

    for match in re.finditer(r"(?i)\bEpisode[ ._-]*(\d{1,4})\b", video.stem):
        number = int(match.group(1))
        if number > 0 and number != int(requested_episode) and number not in numbers:
            numbers.append(number)
    return tuple(numbers)


def _jimaku_episode_aliases(
    anime: AniListAnime | None,
    requested_episode: int | None,
    config: AppConfig,
    logger,
) -> tuple[int, ...]:
    if anime is None or requested_episode is None or requested_episode < 1:
        return ()
    if has_external_rules(anime, config):
        # Exact piecewise rules first; the single graph offset below would
        # apply episode 1's offset to every episode. A season-local number the
        # rules keep as it is ("Black Clover 2nd Season" is TVDB season 2) asks
        # the relation chain for its absolute form, also online: Jimaku numbers
        # that season on from the first one's 170 episodes (episode 8 is 178).
        return episode_aliases_for_hint(anime, int(requested_episode), config, logger, allow_network=True)
    graph_offset = _cached_relation_graph_episode_offset(anime, config)
    if graph_offset is not None:
        aliases = aliases_from_offset(anime, int(requested_episode), graph_offset)
        if aliases:
            logger.info(
                "RESULT step=jimaku.episode_aliases media_id=%s episode=%s aliases=%s "
                "offset=%s source=episode_numbering",
                anime.id,
                requested_episode,
                aliases,
                graph_offset,
            )
        return aliases
    return episode_aliases_for_hint(
        anime,
        int(requested_episode),
        config,
        logger,
        allow_network=True,
    )


def _authoritative_online_identity(
    identity: VideoIdentity,
    episode_hint: int | None,
    anime: AniListAnime | None,
) -> VideoIdentity:
    """Use the manager's season-local episode for online subtitle discovery."""
    if anime is None or episode_hint is None or int(episode_hint) < 1:
        return identity
    episode = int(episode_hint)
    return identity if identity.episode == episode else replace(identity, episode=episode)


def _find_online_subtitles(
    video: Path,
    identity: VideoIdentity,
    config: AppConfig,
    llm: OllamaClient | None,
    verbose: bool,
    anime_hint: AniListAnime | None = None,
    *,
    skip_airing_lookup: bool = False,
) -> list[SubtitleCandidate]:
    if not config.jimaku.api_key:
        print(t("cli.jimakuKeyMissing"))
        return []

    logger = configure_logging()
    anime = anime_hint or _resolve_anilist(identity, config, llm, verbose)
    is_movie = bool(anime is not None and (anime.format or "").upper() == "MOVIE")
    # Movie release names often contain values such as ``Movie 1`` or a year.
    # They are part of the title, not a Jimaku episode filter.  Query the full
    # entry and rank it as an episode-less work even if the filename parser
    # produced a spurious episode number.
    requested_episode = None if is_movie else identity.episode
    episode_aliases = _jimaku_episode_aliases(
        anime,
        requested_episode,
        config,
        logger,
    )
    special_numbers = _season_zero_series_numbers(video, requested_episode)
    if special_numbers:
        logger.info(
            "RESULT step=jimaku.episode_aliases episode=%s aliases=%s source=season_zero_name video=%s",
            requested_episode,
            special_numbers,
            video.name,
        )
        episode_aliases = tuple(dict.fromkeys((*episode_aliases, *special_numbers)))
    jimaku_identity = (
        replace(identity, episode=None) if is_movie and identity.episode is not None else identity
    )
    airing_identity = identity
    if (
        anime is not None
        and requested_episode is not None
        and anime.episodes is not None
        and requested_episode > anime.episodes
    ):
        relative_alias = next(
            (value for value in episode_aliases if 1 <= value <= int(anime.episodes or 0)),
            None,
        )
        if relative_alias is not None:
            airing_identity = replace(identity, episode=int(relative_alias))
    expected_airing_at = (
        None
        if skip_airing_lookup or is_movie
        else _episode_airing_at(anime, airing_identity, config, verbose)
    )
    logger.info(
        "START step=jimaku.lookup video=%s title=%r episode=%s requested_episode=%s "
        "media_format=%s anilist_id=%s expected_airing_at=%s",
        video.name,
        identity.title,
        identity.episode,
        requested_episode,
        anime.format if anime else None,
        anime.id if anime else None,
        expected_airing_at,
    )

    jimaku = JimakuClient(
        config.jimaku.base_url,
        config.jimaku.api_key,
        cache_dir=config.paths.cache_dir,
        # One title's searches answer every episode prepared in the next hours; an
        # empty answer is asked again before the next 30-minute subtitle check. While
        # a title airs, a new (not yet linked) entry must be found within the hour.
        search_cache_ttl_seconds=(
            6 * 3600
            if anime is not None and str(anime.status or "").upper() in {"FINISHED", "CANCELLED"}
            else 3600
        ),
        empty_search_cache_ttl_seconds=25 * 60,
    )
    candidates: list[SubtitleCandidate] = []
    try:
        entries_by_id = jimaku.search_entries(anilist_id=anime.id) if anime else []
        exact_id_entries = [
            entry for entry in entries_by_id if anime is not None and entry.anilist_id == anime.id
        ]

        def identity_exact_entry(entry: JimakuEntry) -> bool:
            wanted = normalize_title(identity.title)
            if not wanted:
                return False
            return any(
                normalize_title(name) == wanted
                for name in (entry.name, entry.english_name or "", entry.japanese_name or "")
                if normalize_title(name)
            )

        explicit_season_exact_id = bool(
            identity.season is not None
            and anime is not None
            and any(entry.anilist_id == anime.id for entry in exact_id_entries)
        )
        id_matches_identity = (
            any(identity_exact_entry(entry) for entry in exact_id_entries) or explicit_season_exact_id
        )
        if explicit_season_exact_id and exact_id_entries:
            logger.info(
                "ACCEPT step=jimaku.entry_identity video=%s reason=explicit_season_exact_anilist "
                "season=%s anilist_id=%s entries=%s",
                video.name,
                identity.season,
                anime.id if anime else None,
                [(entry.id, entry.anilist_id, entry.name) for entry in exact_id_entries],
            )
        # A one-episode work only. ONA/OVA/TV_SHORT seasons with several
        # episodes (Tensei Shitara Ken Deshita 2nd Season is a 12-episode ONA)
        # are ordinary numbered series: their prequel's Jimaku entry must not
        # pass as a "single special" and supply S01E02 for S02E02.
        single_work = bool(
            anime is not None
            and (
                anime.episodes == 1
                or (
                    anime.episodes is None
                    and requested_episode in {None, 1}
                    and (anime.format or "").upper() in {"OVA", "ONA", "SPECIAL", "TV_SHORT"}
                )
            )
        )

        def identity_title_overrides_anilist_conflict(entry: JimakuEntry) -> bool:
            # An exact local title may legitimately point at a separately linked
            # movie/special whose parent AniList ID was inherited by the download.
            # For an ordinary numbered TV episode, however, explicit AniList IDs
            # are the season boundary: a generic franchise title such as Re:Zero
            # must not let S01E12 satisfy S04E12/absolute episode 78.
            return bool(
                identity_exact_entry(entry) and (requested_episode is None or is_movie or single_work)
            )

        files_by_entry: dict[int, list] = {}

        def episode_files(entry: JimakuEntry) -> list:
            if entry.id not in files_by_entry:
                try:
                    files_by_entry[entry.id] = (
                        jimaku.files_for_episode(
                            entry.id,
                            requested_episode,
                            alternative_episodes=episode_aliases,
                        )
                        if episode_aliases
                        else jimaku.files_for_episode(entry.id, requested_episode)
                    )
                except (JimakuKeyRejected, JimakuRateLimited):
                    raise
                except JimakuError as exc:
                    # One entry's file list failing (an entry deleted or merged on Jimaku
                    # while the search is still cached: 404) no longer ends the lookup:
                    # the other entries are still tried.
                    logger.warning(
                        "SKIP step=jimaku.entry_files video=%s entry_id=%s error=%r",
                        video.name,
                        entry.id,
                        str(exc)[:300],
                    )
                    files_by_entry[entry.id] = []
            return files_by_entry[entry.id]

        entries_by_name = []
        # Newly created one-episode specials are often present on Jimaku before
        # their AniList ID is attached to the entry. Always perform a title lookup
        # for these works even when an ID lookup returned another/stale entry.
        name_search = bool(
            not exact_id_entries
            or (single_work and not is_movie)
            or (not is_movie and not id_matches_identity)
        )
        if (
            name_search
            and exact_id_entries
            and not (single_work and not is_movie)
            and requested_episode is not None
            and any(episode_files(entry) for entry in exact_id_entries)
        ):
            # The AniList-ID entry has files for this episode: searching every title,
            # synonym and spelling (a sequel's dozen requests per episode) is for
            # entries without that link, such as the real one behind empty mirrors.
            name_search = False
            logger.info(
                "SKIP step=jimaku.name_search video=%s reason=exact_anilist_id_has_episode entries=%s",
                video.name,
                len(exact_id_entries),
            )
        elif name_search:
            search_names = [identity.title]
            if anime is not None:
                search_names.extend(anime.titles)
                search_names.extend(anime.synonyms)
            # Jimaku entries may use the ASCII spelling while AniList keeps accents.
            # Query both forms, e.g. Caraméliser and Carameliser.
            search_names.extend(fold_search_title(name) for name in list(search_names))
            for search_name in dict.fromkeys(name.strip() for name in search_names if name.strip()):
                entries_by_name.extend(jimaku.search_entries(query=search_name))
        if not name_search and not files_by_entry:
            logger.info(
                "SKIP step=jimaku.name_search video=%s reason=exact_anilist_id entries=%s",
                video.name,
                len(exact_id_entries),
            )
        deduplicated = {entry.id: entry for entry in [*entries_by_id, *entries_by_name]}
        identity_exact_entries = [entry for entry in deduplicated.values() if identity_exact_entry(entry)]
        if (
            any(identity_title_overrides_anilist_conflict(entry) for entry in identity_exact_entries)
            and exact_id_entries
            and not id_matches_identity
        ):
            # The authoritative local identity can be more specific than stale or
            # incorrectly inherited download metadata (for example a sequel movie
            # resolving to its parent TV entry). An exact Jimaku title result wins
            # over the conflicting ID result, without any per-anime hardcode.
            conflicting_ids = {entry.id for entry in exact_id_entries}
            deduplicated = {
                entry_id: entry for entry_id, entry in deduplicated.items() if entry_id not in conflicting_ids
            }
            logger.info(
                "OVERRIDE step=jimaku.entries video=%s reason=exact_identity_title_over_conflicting_anilist "
                "requested_anilist_id=%s removed_entries=%s exact_entries=%s",
                video.name,
                anime.id if anime else None,
                sorted(conflicting_ids),
                [(entry.id, entry.anilist_id, entry.name) for entry in identity_exact_entries],
            )
        ranked_entries = jimaku.rank_entries(
            list(deduplicated.values()), identity, anime.id if anime else None
        )
        authoritative_names = [identity.title]
        if anime is not None:
            authoritative_names.extend(anime.titles)
            authoritative_names.extend(anime.synonyms)
        normalized_authoritative_names = {
            normalize_title(name) for name in authoritative_names if normalize_title(name)
        }

        def authoritative_title_entry(entry: JimakuEntry) -> bool:
            return any(
                normalize_title(name) in normalized_authoritative_names
                for name in (entry.name, entry.english_name or "", entry.japanese_name or "")
                if normalize_title(name)
            )

        pinned_entries = [
            entry
            for entry in ranked_entries
            if (anime is not None and entry.anilist_id is not None and int(entry.anilist_id) == int(anime.id))
            or authoritative_title_entry(entry)
        ]
        entries = list({entry.id: entry for entry in [*pinned_entries, *ranked_entries]}.values())
        entry_limit = max(4, len(pinned_entries))
        logger.info(
            "RESULT step=jimaku.entries video=%s by_id=%s by_name=%s deduplicated=%s ranked=%s pinned=%s limit=%s "
            "id_entries=%s name_entries=%s",
            video.name,
            len(entries_by_id),
            len(entries_by_name),
            len(deduplicated),
            len(entries),
            [(entry.id, entry.anilist_id, entry.name) for entry in pinned_entries],
            entry_limit,
            [(entry.id, entry.anilist_id, entry.name) for entry in entries_by_id],
            [(entry.id, entry.anilist_id, entry.name) for entry in entries_by_name],
        )
        if not entries:
            logger.info("REJECT step=jimaku.lookup video=%s reason=no_entries", video.name)
            print(t("cli.jimakuNoAnime"))
            return []

        seen_urls: set[str] = set()
        limit = max(0, config.matching.max_jimaku_candidates)
        for entry in entries[:entry_limit]:
            logger.info(
                "CANDIDATE step=jimaku.entry video=%s entry_id=%s anilist_id=%s name=%r",
                video.name,
                entry.id,
                entry.anilist_id,
                entry.name,
            )
            if _jimaku_entry_anilist_conflicts(
                entry, anime
            ) and not identity_title_overrides_anilist_conflict(entry):
                logger.info(
                    "REJECT step=jimaku.entry video=%s entry_id=%s reason=explicit_anilist_mismatch "
                    "entry_anilist_id=%s requested_anilist_id=%s name=%r",
                    video.name,
                    entry.id,
                    entry.anilist_id,
                    anime.id if anime else None,
                    entry.name,
                )
                continue
            if verbose:
                print(f"  Jimaku entry candidate: {entry.name} (id={entry.id})")
            entry_files = episode_files(entry)
            files = jimaku.rank_files(
                entry_files,
                jimaku_identity,
                video,
                prefer_srt=config.matching.prefer_srt,
                expected_airing_at=expected_airing_at,
                alternative_episodes=episode_aliases,
                own_titles=(
                    tuple(anime.titles or ())
                    if anime is not None
                    and entry.anilist_id is not None
                    and int(entry.anilist_id) == int(anime.id)
                    else ()
                ),
            )
            if verbose:
                for item in files[:20]:
                    print(f"    Jimaku {item.score:6.1f} {item.name}")

            for item in files:
                logger.info(
                    "CANDIDATE step=jimaku.file video=%s entry_id=%s score=%.1f min_score=%.1f parsed_episode=%s episode_match=%s title_similarity=%s overlap=%s format_bonus=%s airing_sanity=%s name=%r",
                    video.name,
                    entry.id,
                    item.score,
                    config.matching.jimaku_min_score,
                    item.details.get("parsed_episode"),
                    item.details.get("episode_match"),
                    item.details.get("title_similarity"),
                    item.details.get("release_token_overlap"),
                    item.details.get("format_bonus"),
                    item.details.get("airing_sanity"),
                    item.name,
                )
                if str(item.details.get("airing_sanity", "")).startswith("before_airing") and verbose:
                    print(f"    Jimaku penalty: {item.name} was uploaded before the episode aired on AniList")
                hard_reject_reason = str(item.details.get("hard_reject_reason") or "").strip()
                if hard_reject_reason:
                    logger.info(
                        "REJECT step=jimaku.file video=%s entry_id=%s reason=%s score=%.1f name=%r",
                        video.name,
                        entry.id,
                        hard_reject_reason,
                        item.score,
                        item.name,
                    )
                    continue
                exact_anilist_entry = bool(
                    anime is not None and entry.anilist_id is not None and entry.anilist_id == anime.id
                )
                reference_names = [identity.title]
                if anime is not None:
                    reference_names.extend(anime.titles)
                    reference_names.extend(anime.synonyms)
                entry_names = [entry.name, entry.english_name or "", entry.japanese_name or ""]
                identity_exact_title_entry = any(
                    normalize_title(identity.title) == normalize_title(right)
                    for right in entry_names
                    if normalize_title(identity.title) and normalize_title(right)
                )
                exact_title_entry = any(
                    normalize_title(left) == normalize_title(right)
                    for left in reference_names
                    for right in entry_names
                    if normalize_title(left) and normalize_title(right)
                )
                exact_single_work = bool(single_work and exact_title_entry)
                exact_episodeless_title_entry = bool(requested_episode is None and identity_exact_title_entry)
                exact_work_entry = bool(
                    exact_anilist_entry or exact_single_work or exact_episodeless_title_entry
                )
                if (
                    single_work and exact_work_entry and requested_episode in {None, 1}
                ) or exact_episodeless_title_entry:
                    item.details["episode_match"] = "exact"
                exact_anilist_episode = bool(
                    exact_work_entry and item.details.get("episode_match") in {"exact", "absolute", "range"}
                )
                exact_anilist_movie = bool(exact_anilist_entry and is_movie)
                # An exact AniList-linked one-episode special is strong enough
                # even when the subtitle filename is generic and therefore has no
                # parseable episode/title.  Previously this override required an
                # exact textual title too, which rejected valid Jimaku entries such
                # as "I am a hero too" despite a correct AniList link.
                exact_single_special = bool(single_work and exact_work_entry and not is_movie)
                logger.info(
                    "DECISION step=jimaku.match video=%s entry_id=%s exact_anilist=%s "
                    "exact_title=%s identity_exact_title=%s single_work=%s exact_work=%s "
                    "single_special=%s requested_episode=%s parsed_episode=%s episode_match=%s score=%.1f",
                    video.name,
                    entry.id,
                    exact_anilist_entry,
                    exact_title_entry,
                    identity_exact_title_entry,
                    single_work,
                    exact_work_entry,
                    exact_single_special,
                    requested_episode,
                    item.details.get("parsed_episode"),
                    item.details.get("episode_match"),
                    item.score,
                )
                if (
                    item.score < config.matching.jimaku_min_score
                    and not exact_anilist_episode
                    and not exact_anilist_movie
                    and not exact_single_special
                ):
                    logger.info(
                        "REJECT step=jimaku.file video=%s entry_id=%s reason=score_below_threshold score=%.1f min_score=%.1f name=%r",
                        video.name,
                        entry.id,
                        item.score,
                        config.matching.jimaku_min_score,
                        item.name,
                    )
                    continue
                if item.score < config.matching.jimaku_min_score and exact_anilist_episode:
                    logger.info(
                        "OVERRIDE step=jimaku.file video=%s entry_id=%s reason=exact_anilist_episode score=%.1f min_score=%.1f name=%r",
                        video.name,
                        entry.id,
                        item.score,
                        config.matching.jimaku_min_score,
                        item.name,
                    )
                if item.score < config.matching.jimaku_min_score and exact_anilist_movie:
                    original_score = item.score
                    # An exact AniList movie entry is stronger evidence than the
                    # often unrelated release filename.  Promote it only enough
                    # to enter the normal timing/semantic validation pipeline.
                    item.score = config.matching.jimaku_min_score + 10.0
                    item.details["movie_exact_entry_override"] = True
                    item.details["original_score"] = original_score
                    logger.info(
                        "OVERRIDE step=jimaku.file video=%s entry_id=%s reason=exact_anilist_movie "
                        "score=%.1f promoted_score=%.1f min_score=%.1f name=%r",
                        video.name,
                        entry.id,
                        original_score,
                        item.score,
                        config.matching.jimaku_min_score,
                        item.name,
                    )
                if item.score < config.matching.jimaku_min_score and exact_single_special:
                    original_score = item.score
                    item.score = config.matching.jimaku_min_score + 10.0
                    item.details["single_special_exact_title_override"] = True
                    item.details["original_score"] = original_score
                    logger.info(
                        "OVERRIDE step=jimaku.file video=%s entry_id=%s reason=exact_single_special_title "
                        "score=%.1f promoted_score=%.1f min_score=%.1f name=%r",
                        video.name,
                        entry.id,
                        original_score,
                        item.score,
                        config.matching.jimaku_min_score,
                        item.name,
                    )
                if item.url in seen_urls:
                    logger.info(
                        "REJECT step=jimaku.file video=%s entry_id=%s reason=duplicate_url name=%r",
                        video.name,
                        entry.id,
                        item.name,
                    )
                    continue
                seen_urls.add(item.url)
                try:
                    with timed_step(
                        logger,
                        "jimaku.materialize",
                        video=video.name,
                        entry_id=entry.id,
                        name=repr(item.name),
                    ):
                        materialized = materialize_jimaku_files(
                            jimaku,
                            item,
                            jimaku_identity,
                            video,
                            config.paths.cache_dir,
                            prefer_srt=config.matching.prefer_srt,
                            allowed_episodes=episode_aliases,
                        )
                except (JimakuKeyRejected, JimakuRateLimited):
                    raise
                except JimakuError as exc:
                    # One file that cannot be downloaded (removed, a timeout) must not
                    # cost the other files and the local subtitles found before.
                    logger.info(
                        "REJECT step=jimaku.file video=%s entry_id=%s reason=download_failed name=%r error=%r",
                        video.name,
                        entry.id,
                        item.name,
                        str(exc),
                    )
                    print(str(exc))
                    continue
                if not materialized:
                    logger.info(
                        "REJECT step=jimaku.file video=%s entry_id=%s reason=no_japanese_or_extract_failed name=%r",
                        video.name,
                        entry.id,
                        item.name,
                    )
                for candidate in materialized:
                    candidate.details.update(
                        {
                            "entry_id": entry.id,
                            "entry_name": entry.name,
                            "entry_anilist_id": entry.anilist_id,
                            "requested_anilist_id": anime.id if anime else None,
                            "entry_anilist_match": exact_work_entry,
                            "entry_exact_title_match": exact_title_entry,
                            "entry_identity_exact_title_match": identity_exact_title_entry,
                            "single_special_exact_title_match": exact_single_work,
                            "single_special_exact_entry": exact_single_special,
                            "exact_anilist_movie_entry": exact_anilist_movie,
                            "media_format": anime.format if anime else None,
                            "requested_episode": requested_episode,
                            "movie_exact_entry_override": bool(
                                item.details.get("movie_exact_entry_override")
                            ),
                        }
                    )
                    candidates.append(candidate)
                    logger.info(
                        "ACCEPT step=jimaku.candidate video=%s entry_id=%s score=%.1f episode=%s name=%r path=%r",
                        video.name,
                        entry.id,
                        candidate.score,
                        candidate.episode,
                        candidate.name,
                        str(candidate.path),
                    )
                    if not config.matching.evaluate_all_jimaku:
                        print(f"Jimaku entry: {entry.name} (id={entry.id})")
                        return [candidate]
                    if limit and len(candidates) >= limit:
                        break
                if limit and len(candidates) >= limit:
                    break
            if limit and len(candidates) >= limit:
                break

        candidates.sort(key=lambda item: item.score, reverse=True)
        if not candidates:
            logger.info("REJECT step=jimaku.lookup video=%s reason=no_accepted_candidates", video.name)
            print(t("cli.jimakuNoConfidentFile"))
        else:
            logger.info(
                "RESULT step=jimaku.lookup video=%s accepted=%s best_score=%.1f best_name=%r",
                video.name,
                len(candidates),
                candidates[0].score,
                candidates[0].name,
            )
        return candidates
    except JimakuKeyRejected as exc:
        # Jimaku refuses the key itself (an ended shared key, a revoked or mistyped personal
        # one): nothing can come from Jimaku now. Local and embedded subtitles still count;
        # the window explains it and offers to set a personal key.
        logger.warning(
            "SKIP step=jimaku.lookup video=%s reason=key_rejected status=%s", video.name, exc.status_code
        )
        print(t("cli.jimakuKeyRejected"))
        return []
    except JimakuError as exc:
        # Jimaku is unreachable or rate limited: keep what was found so far (local and
        # embedded subtitles are searched separately). The message stays in the output
        # so the job's retry sees the network error or the 429.
        logger.warning(
            "SKIP step=jimaku.lookup video=%s reason=jimaku_error kept=%s error=%r",
            video.name,
            len(candidates),
            str(exc),
        )
        print(str(exc))
        candidates.sort(key=lambda item: item.score, reverse=True)
        return candidates
    finally:
        jimaku.close()


def _validate_explicit_subtitle(path: Path) -> Path:
    path = path.expanduser().resolve()
    if not path.is_file():
        raise RuntimeError(err("cli.subtitleFileNotFound", path=path))
    suffix = path.suffix.casefold()
    if suffix in TEXT_SUBTITLE_EXTENSIONS and not is_japanese_subtitle(path):
        print(t("cli.explicitSubtitleNotJapanese"))
    elif suffix not in TEXT_SUBTITLE_EXTENSIONS | IMAGE_SUBTITLE_EXTENSIONS:
        print(t("cli.unusualSubtitleFormat"))
    return path


def _print_sync_result(path: Path, result: dict[str, object]) -> None:
    reason = str(result.get("reason", "unknown"))
    engine = result.get("engine")
    score = result.get("alignment_score")
    suffix = f", engine={engine}" if engine else ""
    if score is not None:
        suffix += f", score={score}"
    if reason == "cached":
        print(t("cli.syncCached", path=path, details=suffix))
    elif reason == "applied":
        offset = result.get("offset_seconds")
        scale = result.get("framerate_scale_factor")
        timing_parts = []
        if offset is not None:
            timing_parts.append(f"offset={offset}s")
        if scale is not None:
            timing_parts.append(f"scale={scale}")
        timing = (", ".join(timing_parts) + ", ") if timing_parts else ""
        print(t("cli.syncApplied", details=f"{timing}{suffix.lstrip(', ')}"))
        diagnostics = result.get("segment_diagnostics")
        if (
            isinstance(diagnostics, dict)
            and diagnostics.get("available")
            and diagnostics.get("reliable", True)
        ):
            offsets = []
            for item in diagnostics.get("segments", []):
                if isinstance(item, dict) and item.get("successful") and not item.get("boundary_hit"):
                    offsets.append(f"{item.get('label')}={item.get('offset_seconds')}s")
            if offsets:
                print(t("cli.syncLocalCheck", offsets=", ".join(offsets)))
        elif isinstance(diagnostics, dict) and diagnostics.get("available"):
            print(
                t(
                    "cli.syncLocalCheckIgnored",
                    reason=diagnostics.get("quality_reason", t("cli.ambiguousCorrelation")),
                )
            )
    elif reason == "quality_offset_exceeded":
        print(
            t(
                "cli.syncOffsetRejected",
                offset=str(result.get("offset_seconds")),
                limit=str(result.get("quality_max_offset_seconds")),
            )
        )
    elif reason == "ffsubsync_missing":
        print(t("cli.syncFfsubsyncMissing"))
    elif reason == "alass_missing":
        print(t("cli.alassMissing"))
    elif reason == "unsupported_format":
        print(t("cli.syncUnsupportedFormat"))
    elif reason == "disabled":
        print(t("cli.syncDisabled"))
    else:
        detail = f": {result.get('error')}" if result.get("error") else ""
        print(t("cli.syncNotDone", reason=reason, detail=detail))

    runs = result.get("final_timing_runs")
    if isinstance(runs, list) and runs:
        print("Final timing runs: " + json.dumps(runs, ensure_ascii=False))
    embedded_failure = result.get("embedded_reference_failure_reason")
    if embedded_failure:
        detail = result.get("embedded_reference_failure_error")
        suffix = f": {detail}" if detail else ""
        print(t("cli.englishReferenceAlassFailed", reason=embedded_failure, detail=suffix))

    validation = result.get("timing_reference_validation")
    if isinstance(validation, dict):
        state = "accepted" if validation.get("accepted") else "rejected"
        print(
            "LLM check of the English reference: "
            f"{state}, similarity={validation.get('similarity', '-')}, "
            f"matched {validation.get('matched_samples', '-')}/"
            f"{validation.get('total_samples', '-')} groups, "
            f"reason={validation.get('reason', '-')}"
        )
    if result.get("selection_reason") == "embedded_timing_reference":
        print(
            t(
                "cli.alignedToEmbeddedTrack",
                language=result.get("timing_reference_language") or "-",
                title=result.get("timing_reference_title") or "-",
            )
        )
    elif result.get("selection_reason") == "pgs_onset_reference":
        before = result.get("onset_before")
        after = result.get("onset_after")
        print(
            t(
                "cli.supAlignedToEmbeddedTrack",
                language=result.get("timing_reference_language") or "-",
                title=result.get("timing_reference_title") or "-",
            )
        )
        if isinstance(before, dict) and isinstance(after, dict):
            print(
                "Cue start match: "
                f"{before.get('coverage', '-')}→{after.get('coverage', '-')}, "
                f"matched {after.get('matched', '-')}/"
                f"{min(int(after.get('candidate_count', 0)), int(after.get('reference_count', 0)))}"
            )
        baseline_activity = result.get("baseline_reference_activity")
        reference_activity = result.get("reference_activity")
        if isinstance(baseline_activity, dict) and isinstance(reference_activity, dict):
            print(
                "Reference comparison: "
                f"start {baseline_activity.get('start', '-')}→{reference_activity.get('start', '-')}, "
                f"middle {baseline_activity.get('middle', '-')}→{reference_activity.get('middle', '-')}, "
                f"end {baseline_activity.get('end', '-')}→{reference_activity.get('end', '-')}"
            )


def _print_jimaku_entry(candidate: SubtitleCandidate) -> None:
    details = candidate.details
    print(f"Jimaku entry: {details.get('entry_name', '-')} (id={details.get('entry_id', '-')})")


def _print_rejected(candidates: list[SubtitleCandidate], result: dict[str, object]) -> None:
    """Why no file was taken; for a single one its own reason."""
    if len(candidates) > 1:
        reason = str(result.get("candidate_quality_reason", err("sync.lowConfidence")))
        print(t("cli.qualityRejected", reason=message(reason)))
        return
    rows = [
        row
        for key in ("guard_rejected_candidates", "quality_fallback_attempts")
        for row in (result.get(key) or [])  # type: ignore[attr-defined]
    ]
    reason = next((str(row["reason"]) for row in rows if row.get("reason")), "")
    reason = reason or str(result.get("reason") or err("sync.lowConfidence"))
    print(t("cli.candidateRejected", name=candidates[0].name, reason=message(reason)))


def _align_text(
    video: Path,
    candidates: list[SubtitleCandidate],
    args: argparse.Namespace,
    config: AppConfig,
    llm: OllamaClient | None,
    *,
    verbose: bool,
) -> tuple[SubtitleCandidate | None, Path | None, dict[str, object]]:
    """The one way text subtitles get their timing: one file or ten, found or chosen by hand."""
    return optimize_candidates(
        video,
        candidates,
        config.paths.cache_dir,
        config.sync,
        ffmpeg_path=config.tools.ffmpeg,
        ffprobe_path=config.tools.ffprobe,
        alass_path=config.tools.alass,
        force=args.resync,
        verbose=verbose,
        prefer_srt=config.matching.prefer_srt,
        srt_tolerance_ratio=config.matching.srt_alignment_tolerance_ratio,
        srt_tolerance_absolute=config.matching.srt_alignment_tolerance_absolute,
        llm=llm,
        validate_embedded_reference_with_llm=config.llm.validate_embedded_reference,
    )


def _align_image(
    video: Path, subtitle: Path, args: argparse.Namespace, config: AppConfig, llm: OllamaClient | None
) -> tuple[Path, dict[str, object]]:
    """An image subtitle (PGS): only the video's own text track can time it."""
    return optimize_subtitle(
        video,
        subtitle,
        config.paths.cache_dir,
        config.sync,
        ffmpeg_path=config.tools.ffmpeg,
        ffprobe_path=config.tools.ffprobe,
        alass_path=config.tools.alass,
        force=args.resync,
        verbose=args.verbose,
        llm=llm,
        validate_embedded_reference_with_llm=config.llm.validate_embedded_reference,
    )


def _is_image(subtitle: Path) -> bool:
    return subtitle.suffix.casefold() in IMAGE_SUBTITLE_EXTENSIONS | {".pgs"}


def _double_episode_span_from_args(args: argparse.Namespace) -> tuple[int, int] | None:
    first = getattr(args, "episode_hint", None)
    last = getattr(args, "episode_end_hint", None)
    if first is None or last is None or int(last) != int(first) + 1 or int(first) < 1:
        return None
    return int(first), int(last)


def _anime_title_names(anime: AniListAnime | None) -> tuple[str, ...]:
    """Every AniList name of the title (romaji, English, native, synonyms) for local search."""
    if anime is None:
        return ()
    values = [*(getattr(anime, "titles", None) or []), *(getattr(anime, "synonyms", None) or [])]
    return tuple(dict.fromkeys(str(value).strip() for value in values if str(value or "").strip()))


def _double_episode_candidates(
    video: Path,
    identity: VideoIdentity,
    episode: int,
    args: argparse.Namespace,
    config: AppConfig,
    llm: OllamaClient | None,
    anime: AniListAnime | None,
) -> list[SubtitleCandidate]:
    """Text subtitles for one episode of a two-episode file (local files named for it, Jimaku)."""
    episode_identity = replace(identity, episode=int(episode))
    local = [
        candidate
        for candidate in find_local_subtitles(
            video=video,
            identity=episode_identity,
            subtitle_dirs=config.paths.subtitle_dirs,
            cache_dir=config.paths.cache_dir,
            max_files=config.paths.max_scanned_files,
            prefer_srt=config.matching.prefer_srt,
            verbose=args.verbose,
            min_score=config.matching.local_min_score,
            titles=_anime_title_names(anime),
        )
        if candidate.score >= config.matching.local_min_score
        and parse_anime_filename(candidate.path.name).episode == int(episode)
    ]
    online: list[SubtitleCandidate] = []
    if not args.offline:
        online = _find_online_subtitles(
            video,
            episode_identity,
            config,
            llm,
            args.verbose,
            anime_hint=anime,
            skip_airing_lookup=args.skip_airing_lookup,
        )
    candidates, _duplicates = _deduplicate_subtitle_candidates(
        [*local, *online],
        config.paths.cache_dir,
        ffmpeg_path=config.tools.ffmpeg,
    )
    return _webvtt_candidates_as_srt(
        [
            candidate
            for candidate in candidates
            if candidate.path.suffix.casefold() in TEXT_SUBTITLE_EXTENSIONS
        ],
        config.paths.cache_dir,
    )


def _keep_original_subtitles(video: Path, candidates, config: AppConfig, logger) -> None:
    """Copy the text subtitle files found for ``video`` unchanged, best first (for mpv)."""
    from .subtitles.originals import originals_root, save_originals

    ranked = sorted(candidates, key=lambda candidate: -float(candidate.score or 0.0))
    try:
        kept = save_originals(
            originals_root(config.library.database_path),
            video,
            [candidate.path for candidate in ranked],
        )
    except OSError as exc:
        logger.info("SKIP step=subtitle.originals video=%s error=%r", video.name, str(exc))
        return
    if kept:
        logger.info("RESULT step=subtitle.originals video=%s files=%s", video.name, len(kept))


def _original_subtitles_for_playback(video: Path, subtitle: Path | None, config: AppConfig) -> list[Path]:
    from .subtitles.originals import list_originals, originals_root

    try:
        played = subtitle.expanduser().resolve() if subtitle is not None else None
        return [
            path
            for path in list_originals(originals_root(config.library.database_path), video)
            if path.resolve() != played
        ]
    except OSError:
        return []


def _prepare_double_episode_subtitles(
    video: Path,
    identity: VideoIdentity,
    span: tuple[int, int],
    args: argparse.Namespace,
    config: AppConfig,
    llm: OllamaClient | None,
    anime: AniListAnime | None,
    logger,
):
    """Align each episode of a two-episode file on its own half and join them (audit 17А).

    Returns ``(subtitle, alignment, boundary)`` or an ``int`` exit code when
    the candidate set is unchanged since the last failed attempt.
    """
    from .double_episode import cut_audio_part, prepare_double_episode, work_dir_for
    from .syncing import _probe_duration

    first, second = span
    print(t("cli.doubleEpisodeSearching", first=first, second=second))
    first_candidates = _double_episode_candidates(video, identity, first, args, config, llm, anime)
    second_candidates = _double_episode_candidates(video, identity, second, args, config, llm, anime)
    fingerprint = _subtitle_candidate_set_fingerprint([*first_candidates, *second_candidates])
    print(f"SUBTITLE_CANDIDATE_FINGERPRINT={fingerprint}")
    print(f"SUBTITLE_CANDIDATE_COUNT={len(first_candidates) + len(second_candidates)}")
    from .subtitles.verification import unchanged_candidates_can_skip

    previous = str(getattr(args, "previous_candidate_fingerprint", "") or "").strip()
    if (
        args.prepare_only
        and unchanged_candidates_can_skip(
            previous, fingerprint, getattr(args, "previous_candidate_outcome", "unknown")
        )
        and not args.force_search
        and not args.resync
    ):
        print(t("cli.candidatesUnchanged"))
        print("PREPARE_STATUS=waiting_unchanged_candidates")
        return 4
    # As for one episode: a machine translation times well and is kept only when it is all
    # there is (the candidate set above stays the discoverable one).
    first_candidates = _drop_machine_translated(first_candidates, logger, video.name)
    second_candidates = _drop_machine_translated(second_candidates, logger, video.name)
    logger.info(
        "START step=double_episode.prepare video=%s episodes=%s-%s first_candidates=%s second_candidates=%s",
        video.name,
        first,
        second,
        len(first_candidates),
        len(second_candidates),
    )
    if not config.sync.enabled or args.no_sync:
        return None, {"reason": "double_episode_needs_sync"}, None

    def align(part: Path, candidates: list[SubtitleCandidate]):
        return _align_text(part, candidates, args, config, llm, verbose=args.verbose)

    def to_srt(path: Path) -> Path | None:
        converted, _result = convert_to_plain_srt(
            path,
            config.paths.cache_dir,
            ffmpeg_path=config.tools.ffmpeg,
            force=False,
            verbose=args.verbose,
        )
        return converted if converted.suffix.casefold() == ".srt" else None

    try:
        result = prepare_double_episode(
            video,
            first_candidates,
            second_candidates,
            duration=float(_probe_duration(video, config.tools.ffprobe) or 0.0),
            work_dir=work_dir_for(video, config.paths.cache_dir),
            cut=lambda source, start, end, output: cut_audio_part(
                config.tools.ffmpeg, source, start, end, output, ffprobe=config.tools.ffprobe
            ),
            align=align,
            to_srt=to_srt,
            logger=logger,
        )
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        logger.warning("FAIL step=double_episode.prepare video=%s error=%r", video.name, str(exc))
        return None, {"reason": "double_episode_error", "error": str(exc)}, None
    if result.subtitle is None:
        print(t("cli.doubleEpisodeNotBuilt", reason=result.reason))
        return None, {**result.alignment, "reason": result.reason}, None
    print(t("cli.doubleEpisodeBuilt", path=result.subtitle, seconds=f"{result.boundary:.0f}"))
    return result.subtitle, result.alignment, result.boundary


class _VideoRun:
    """One video given to ``pudge.cli``: its AniList entry, its subtitles, then the player, or with
    ``--prepare-only`` the result printed for the manager (``PREPARE_STATUS=`` and the others).

    ``run`` goes through the steps in order. A step leaves what it found in the attributes below;
    one that returns a number ends the run with it.
    """

    def __init__(
        self, video: Path, args: argparse.Namespace, config: AppConfig, llm: OllamaClient | None
    ) -> None:
        self.video, self.args, self.config, self.llm = video, args, config, llm
        self.logger = configure_logging()
        self.timer = StageTimer(self.logger, video=video.name)
        self.reporter = SubtitleJobReporter.from_environment()
        self.identity = VideoIdentity(title="")
        self.anime_hint: AniListAnime | None = None
        # Whose progress AniList gets for this video.
        self.tracking_anime: AniListAnime | None = None
        self.tracking_episode: int | None = None
        self.tracking_mapping_key = ""
        self.tracking_auto = False
        # The subtitles: a file, or a track of the video.
        self.subtitle: Path | None = None
        self.subtitle_id: int | None = None
        self.source = ""
        self.candidate: SubtitleCandidate | None = None
        self.synced = False
        self.alignment: dict[str, object] = {}
        self.from_cache = False
        # What is left when no text subtitles pass: images, or a file that did not synchronize.
        self.embedded_bitmap: EmbeddedSubtitle | None = None
        self.image_candidate: SubtitleCandidate | None = None
        self.raw_candidate: SubtitleCandidate | None = None
        self.generated_by_ocr = False
        self.ocr_source_path: Path | None = None
        self.ocr_source_stream: int | None = None
        # Two episodes in one file: subtitles per episode, and where the second one starts.
        self.two_episode_file = False
        self.part_boundary: float | None = None

    @property
    def has_subtitles(self) -> bool:
        return self.subtitle is not None or self.subtitle_id is not None

    @property
    def sync_enabled(self) -> bool:
        return self.config.sync.enabled and not self.args.no_sync

    def run(self) -> int:
        self._begin()
        self._find_anilist_entry()
        for step in (
            self._take_ready_subtitles,
            self._prepare_two_episodes,
            self._find_and_align,
            self._align_given_file,
            self._fall_back_to_images,
            self._read_images,
            self._convert_to_srt,
            self._repair_known_source,
            self._clean_for_playback,
            self._fall_back_to_embedded_images,
            self._stop_without_subtitles,
        ):
            status = step()
            if status is not None:
                return status
        self._remember_result()
        return self._report_prepared() if self.args.prepare_only else self._play()

    def _begin(self) -> None:
        video, args, config = self.video, self.args, self.config
        self.reporter.update(SubtitleJobStage.DISCOVERING, video=video.name)
        if not args.prepare_only:
            mark_foreground(config.paths.cache_dir, video=video)
        if args.resync:
            # One resync is one run: what this process remembered (timeline alignments, a
            # timing-reference timeout of this video) is recomputed; inside the run it is reused.
            from .syncing import begin_forced_run

            begin_forced_run(video)
            invalidate_final_pipeline_result(video, config)
        if video.suffix.casefold() not in VIDEO_EXTENSIONS:
            print(t("cli.unusualExtension", extension=video.suffix or t("cli.noExtension")))

        self.identity = parse_anime_filename(video.name)
        if self.llm is not None and (self.identity.episode is None or len(self.identity.title) < 4):
            self.identity = self.llm.improve_identity(self.identity)
        _print_identity(self.identity)
        self.timer.mark("identity")
        self.anime_hint = _anime_hint_from_args(args)

    # ------------------------------------------------------------------ the AniList entry
    def _find_anilist_entry(self) -> None:
        """The title and episode whose progress the player updates."""
        args, config = self.args, self.config
        available = (
            config.anilist.enabled
            and bool(config.anilist.access_token)
            and not args.offline
            and not args.no_anilist_progress
        )
        self.tracking_auto = available and config.anilist.auto_update_progress
        if args.fast_play and self.anime_hint is not None and available:
            self._entry_from_the_manager(self.anime_hint)
        elif args.offline:
            print(t("cli.anilistOffline"))
        elif args.no_anilist_progress:
            print(t("cli.anilistProgressDisabled"))
        elif not config.anilist.enabled:
            print(t("cli.anilistIntegrationDisabled"))
        elif not config.anilist.access_token:
            print(t("cli.anilistTokenMissing"))
        else:
            self._search_anilist_entry()
        self.timer.mark("anilist_tracking")

    def _entry_from_the_manager(self, hint: AniListAnime) -> None:
        args, config = self.args, self.config
        self.tracking_anime = hint
        self.tracking_mapping_key = mapping_key(self.video, self.identity)
        if args.episode_hint is not None:
            resolved_hint = _tracking_episode_from_hint(hint, args.episode_hint, config, self.logger)
            if resolved_hint is not None:
                self.tracking_anime, self.tracking_episode = resolved_hint
            else:
                self.tracking_episode = None
                print(
                    tn(
                        "cli.anilistEpisodeOutOfRange",
                        hint.episodes or "?",
                        episode=args.episode_hint,
                    )
                )
        else:
            self.tracking_episode = _anilist_episode(self.identity, hint)
        title = self.tracking_anime.titles[0] if self.tracking_anime.titles else str(self.tracking_anime.id)
        print(t("cli.anilistUsingPrepared", title=repr(title), id=hint.id))
        if self.tracking_episode is not None:
            print(
                t(
                    "cli.anilistWillUpdate",
                    percent=f"{config.anilist.watched_threshold * 100:.1f}",
                    episode=self.tracking_episode,
                )
            )

    def _search_anilist_entry(self) -> None:
        args, config, identity = self.args, self.config, self.identity
        if not config.anilist.auto_update_progress:
            print(t("cli.anilistAutoCountOff"))

        anime, self.tracking_mapping_key = _resolve_tracking_anilist(
            self.video, identity, config, self.llm, args.verbose
        )
        self.tracking_anime = anime
        if anime is None:
            print(t("cli.anilistNoMatch"))
            return
        self.tracking_episode = _anilist_episode(identity, anime)
        if (
            self.tracking_episode is None
            and identity.episode is not None
            and anime.episodes is not None
            and identity.episode > anime.episodes
        ):
            self._resolve_absolute_episode(anime, identity.episode)
        if self.tracking_episode is None:
            print(t("cli.anilistNoEntry"))
            return
        title = self.tracking_anime.titles[0] if self.tracking_anime.titles else str(self.tracking_anime.id)
        if self.tracking_auto:
            percent = config.anilist.watched_threshold * 100
            print(
                t(
                    "cli.anilistWillUpdateTitle",
                    percent=f"{percent:.1f}",
                    title=repr(title),
                    episode=self.tracking_episode,
                )
            )
        else:
            print(t("cli.anilistManualFor", title=repr(title), episode=self.tracking_episode))
        print(t("cli.anilistHotkeys"))

    def _resolve_absolute_episode(self, anime: AniListAnime, absolute: int) -> None:
        """A number above the entry's last episode counts from an earlier part: the entry and
        its own number, from the local relations or from AniList."""
        args, config = self.args, self.config
        local_relative = next(
            (
                value
                for value in _jimaku_episode_aliases(anime, absolute, config, self.logger)
                if 1 <= value <= int(anime.episodes or 0)
            ),
            None,
        )
        if local_relative is not None:
            self.tracking_episode = int(local_relative)
            title = anime.titles[0] if anime.titles else str(anime.id)
            print(
                t(
                    "cli.anilistAbsoluteLocal",
                    absolute=absolute,
                    title=repr(title),
                    episode=self.tracking_episode,
                )
            )
            return
        print(
            t(
                "cli.anilistAbsoluteSearching",
                absolute=absolute,
                episodes=anime.episodes,
            )
        )
        client = AniListClient(
            config.anilist.endpoint,
            access_token=config.anilist.access_token,
        )
        try:
            resolved = client.resolve_absolute_episode(anime, absolute)
        except AniListError as exc:
            print(t("cli.anilistAbsoluteFailed", error=message(str(exc))))
            resolved = None
        finally:
            client.close()
        if resolved is None:
            return
        self.tracking_anime, self.tracking_episode, chain = resolved
        chain_text = " → ".join((item.titles[0] if item.titles else str(item.id)) for item in chain)
        target_title = (
            self.tracking_anime.titles[0] if self.tracking_anime.titles else str(self.tracking_anime.id)
        )
        print(
            t(
                "cli.anilistAbsoluteResolved",
                absolute=absolute,
                title=repr(target_title),
                episode=self.tracking_episode,
            )
        )
        if args.verbose:
            print(f"AniList cour chain: {chain_text}")

    # ------------------------------------------------------------------ the subtitles
    def _take_ready_subtitles(self) -> int | None:
        """What needs no search: the result of an earlier run, a file or track given on the
        command line, or a text track of the video."""
        video, args, config = self.video, self.args, self.config
        cache_allowed = (
            not args.resync
            and args.sub is None
            and args.embedded_sid is None
            and not args.force_search
            and not args.fast_play
            and not args.text_only
        )
        cached = load_final_pipeline_result(video, config) if cache_allowed else None
        if cached is not None:
            self._take_cached(cached)
        elif args.sub:
            self.subtitle = _validate_explicit_subtitle(args.sub)
            self.source = "manual"
            if args.fast_play:
                self.synced = True
                print(t("cli.preparedSubtitles", path=self.subtitle))
        elif args.prepared_bitmap_sub is not None:
            self.subtitle = _validate_explicit_subtitle(args.prepared_bitmap_sub)
            if self.subtitle.suffix.casefold() not in IMAGE_SUBTITLE_EXTENSIONS | {".pgs"}:
                raise RuntimeError(f"Prepared bitmap subtitle is not PGS/SUP: {self.subtitle}")
            self.source = "prepared_bitmap_cache"
            # The manager stores the synchronized bitmap path after the first
            # preparation attempt. Re-synchronizing that file would compound the
            # timing correction; v38 feeds it directly into OCR instead.
            self.synced = True
            self.logger.info(
                "CACHE step=subtitle.prepared_bitmap video=%s path=%s", video.name, self.subtitle
            )
            self.timer.mark("prepared_bitmap_cache", cache="hit")
        elif args.embedded_sid is not None:
            self.subtitle_id = int(args.embedded_sid)
            self.source = "embedded"
            print(t("cli.preparedEmbeddedTrack", sid=self.subtitle_id))
        elif not args.force_search:
            status = self._look_inside_the_video()
            if status is not None:
                return status
        if not self.from_cache:
            self.timer.mark("embedded_probe")
        return None

    def _take_cached(self, cached: dict[str, Any]) -> None:
        cached_subtitle = str(cached.get("subtitle") or "").strip()
        self.subtitle = Path(cached_subtitle) if cached_subtitle else None
        raw_subtitle_id = cached.get("subtitle_id")
        self.subtitle_id = int(raw_subtitle_id) if raw_subtitle_id is not None else None
        self.synced = True
        self.from_cache = True
        self.source = "pipeline_cache"
        self.generated_by_ocr = str(cached.get("source") or "").casefold() == "ocr"
        print(t("cli.cachedResult", subtitle=self.subtitle or t("cli.embeddedSid", sid=self.subtitle_id)))
        self.logger.info(
            "RESULT step=pipeline.final_cache video=%s cache=hit subtitle=%s embedded_sid=%s",
            self.video.name,
            self.subtitle or "",
            self.subtitle_id,
        )
        self.timer.mark("final_cache", cache="hit")

    def _look_inside_the_video(self) -> int | None:
        args, config = self.args, self.config
        try:
            embedded_candidates = find_embedded_japanese_subtitles(
                self.video,
                config.tools.ffprobe,
                config.tools.ffmpeg,
                verbose=args.verbose,
            )
        except MediaProbeError as exc:
            print(exc)
            if args.prepare_only:
                print("PREPARE_STATUS=waiting_video")
                print(f"Video container is not readable yet: {exc}", file=sys.stderr)
                return 4
            embedded_candidates = []

        embedded_text = next(
            (candidate for candidate in embedded_candidates if candidate.codec in TEXT_CODECS),
            None,
        )
        self.embedded_bitmap = next(
            (candidate for candidate in embedded_candidates if candidate.codec not in TEXT_CODECS),
            None,
        )

        if embedded_text is not None:
            self.subtitle_id = embedded_text.subtitle_id
            self.source = "embedded"
            print(
                t(
                    "cli.embeddedTextSubtitles",
                    sid=embedded_text.subtitle_id,
                    codec=embedded_text.codec,
                    language=embedded_text.language or "-",
                    title=embedded_text.title or "-",
                )
            )
        elif self.embedded_bitmap is not None:
            print(
                t(
                    "cli.embeddedImageOnly",
                    sid=self.embedded_bitmap.subtitle_id,
                    codec=self.embedded_bitmap.codec,
                )
            )

        return None

    def _prepare_two_episodes(self) -> int | None:
        span = _double_episode_span_from_args(self.args)
        if span is None or self.has_subtitles or self.args.fast_play:
            return None
        # Never align one episode's subtitles to the whole two-episode file.
        self.two_episode_file = True
        outcome = _prepare_double_episode_subtitles(
            self.video,
            self.identity,
            span,
            self.args,
            self.config,
            self.llm,
            self.anime_hint or self.tracking_anime,
            self.logger,
        )
        if isinstance(outcome, int):
            return outcome
        self.subtitle, double_alignment, self.part_boundary = outcome
        self.alignment = dict(double_alignment or {})
        if self.subtitle is not None:
            self.synced = True
            self.source = "double-episode"
        self.timer.mark("double_episode", ready=self.subtitle is not None)
        return None

    def _find_and_align(self) -> int | None:
        """The best subtitle file of this Mac and of Jimaku, synchronized with the video."""
        if self.has_subtitles or self.args.fast_play or self.two_episode_file:
            return None
        found, duplicates = self._find_candidates()
        candidates = self._text_first(found)
        if duplicates and self.args.verbose:
            print(f"  Removed SRT/ASS duplicates by content: {duplicates}")
        self.timer.mark("candidate_discovery", candidates=len(candidates), duplicates=duplicates)
        if self._compared_before(found):
            return 4
        self._align_candidates(candidates)
        args, config = self.args, self.config
        self.raw_candidate = _confident_raw_unsynced_candidate(
            candidates,
            expected_episode=(
                int(args.episode_hint) if args.episode_hint is not None else self.identity.episode
            ),
            manually_selected=bool(args.sub is not None),
            minimum_score=max(
                float(config.matching.local_min_score),
                float(config.matching.jimaku_min_score),
            ),
            alignment_result=self.alignment,
            video=self.video,
            cache_dir=config.paths.cache_dir,
            ffprobe_path=config.tools.ffprobe,
        )
        self.timer.mark("candidate_selection", selected=self.subtitle or "")
        return None

    def _find_candidates(self) -> tuple[list[SubtitleCandidate], int]:
        """Every subtitle file found for the episode, once per content, and how many were
        dropped as another copy of the same text."""
        video, args, config = self.video, self.args, self.config
        candidates: list[SubtitleCandidate] = []
        local_candidates = find_local_subtitles(
            video=video,
            identity=self.identity,
            subtitle_dirs=config.paths.subtitle_dirs,
            cache_dir=config.paths.cache_dir,
            max_files=config.paths.max_scanned_files,
            prefer_srt=config.matching.prefer_srt,
            verbose=args.verbose,
            min_score=config.matching.local_min_score,
            titles=_anime_title_names(self.anime_hint or self.tracking_anime),
        )
        candidates.extend(
            candidate for candidate in local_candidates if candidate.score >= config.matching.local_min_score
        )

        # When the manager invokes subtitle preparation it already knows the
        # season-local episode. Filenames from release groups may use absolute
        # numbering (Seihantai S2: local 7 == release 19). Keep local-file
        # matching on the raw filename identity, but give Jimaku the
        # authoritative episode so its alias resolver can include both 7 and 19.
        authoritative_anime = self.anime_hint or self.tracking_anime
        online_identity = _authoritative_online_identity(
            self.identity, args.episode_hint, authoritative_anime
        )
        if online_identity is not self.identity:
            self.logger.info(
                "RESULT step=jimaku.authoritative_episode video=%s filename_episode=%s "
                "media_episode=%s anilist_id=%s",
                video.name,
                self.identity.episode,
                online_identity.episode,
                authoritative_anime.id,
            )

        # When full comparison is enabled, a merely acceptable local subtitle
        # should not block a substantially better Jimaku release.
        if not args.offline and (config.matching.evaluate_all_jimaku or not candidates):
            self.reporter.update(SubtitleJobStage.DOWNLOADING_CANDIDATES, video=video.name)
            candidates.extend(
                _find_online_subtitles(
                    video,
                    online_identity,
                    config,
                    self.llm,
                    args.verbose,
                    anime_hint=authoritative_anime,
                    skip_airing_lookup=args.skip_airing_lookup,
                )
            )

        _keep_original_subtitles(video, candidates, config, self.logger)
        original_candidate_count = len(candidates)
        candidates, duplicates = _deduplicate_subtitle_candidates(
            candidates,
            config.paths.cache_dir,
            ffmpeg_path=config.tools.ffmpeg,
        )
        self.reporter.update(
            SubtitleJobStage.NORMALIZING,
            video=video.name,
            candidates=len(candidates),
        )
        self.logger.info(
            "RESULT step=subtitle.deduplicate video=%s before=%s after=%s removed=%s",
            video.name,
            original_candidate_count,
            len(candidates),
            duplicates,
        )
        return candidates, duplicates

    def _text_first(self, found: list[SubtitleCandidate]) -> list[SubtitleCandidate]:
        """The files to compare: text ones when there are any, else images."""
        config = self.config
        candidates = _webvtt_candidates_as_srt(found, config.paths.cache_dir)
        candidates = _drop_machine_translated(candidates, self.logger, self.video.name)
        text_candidates = [
            candidate
            for candidate in candidates
            if candidate.path.suffix.casefold() in TEXT_SUBTITLE_EXTENSIONS
        ]
        bitmap_candidates = [
            candidate
            for candidate in candidates
            if candidate.path.suffix.casefold() in IMAGE_SUBTITLE_EXTENSIONS | {".pgs"}
        ]
        if text_candidates:
            # Text subtitles always win, even when a bitmap release has a
            # numerically higher filename/source score. Keep one bitmap only as
            # a final fallback if every text candidate fails validation.
            self.image_candidate = _choose_with_optional_llm(
                bitmap_candidates,
                self.identity,
                self.llm,
                config.llm.ambiguity_margin,
                allow_llm=False,
            )
            self.logger.info(
                "RESULT step=subtitle.prefer_text video=%s text=%s bitmap_deferred=%s",
                self.video.name,
                len(text_candidates),
                len(bitmap_candidates),
            )
            return text_candidates
        return bitmap_candidates or candidates

    def _compared_before(self, found: list[SubtitleCandidate]) -> bool:
        """The very files an earlier run looked at: its verdict stands (the manager's runs)."""
        from .subtitles.verification import unchanged_candidates_can_skip

        args = self.args
        fingerprint = _subtitle_candidate_set_fingerprint(found)
        print(f"SUBTITLE_CANDIDATE_FINGERPRINT={fingerprint}")
        print(f"SUBTITLE_CANDIDATE_COUNT={len(found)}")
        evaluated = str(getattr(args, "evaluated_candidate_fingerprint", "") or "").strip()
        previous = str(getattr(args, "previous_candidate_fingerprint", "") or "").strip()
        unchanged = fingerprint == evaluated or (
            unchanged_candidates_can_skip(
                previous, fingerprint, getattr(args, "previous_candidate_outcome", "unknown")
            )
            and not args.force_search
        )
        if not (args.prepare_only and unchanged and not args.resync and args.sub is None):
            return False
        self.logger.info(
            "SKIP step=subtitle.alignment video=%s reason=candidate_set_unchanged fingerprint=%s candidates=%s",
            self.video.name,
            fingerprint[:12],
            len(found),
        )
        print(t("cli.candidatesUnchanged"))
        print("PREPARE_STATUS=waiting_unchanged_candidates")
        return True

    def _align_candidates(self, candidates: list[SubtitleCandidate]) -> None:
        video, args, config, llm = self.video, self.args, self.config, self.llm
        compare = self.sync_enabled and config.matching.evaluate_all_jimaku and len(candidates) > 1
        to_align = candidates
        if not compare:
            chosen = _choose_with_optional_llm(
                candidates, self.identity, llm, config.llm.ambiguity_margin, allow_llm=False
            )
            to_align = [chosen] if chosen is not None else []
            if chosen is not None and chosen.source == "jimaku":
                _print_jimaku_entry(chosen)
                print(t("cli.downloadedSubtitles", path=chosen.path))
            elif chosen is not None:
                print(t("cli.localSubtitles", path=chosen.path, score=f"{chosen.score:.1f}"))
            if chosen is not None and (_is_image(chosen.path) or not self.sync_enabled):
                self.candidate, self.source, self.subtitle = chosen, chosen.source, chosen.path
                to_align = []
        if to_align:
            self.reporter.update(SubtitleJobStage.ALIGNING, video=video.name, candidates=len(to_align))
            print(tn("cli.comparingCandidates", len(to_align)) if compare else t("cli.syncAnalyzing"))
            best, aligned_path, result = _align_text(
                video, to_align, args, config, llm, verbose=compare or args.verbose
            )
            self.alignment = dict(result)
            self.reporter.update(SubtitleJobStage.VALIDATING, video=video.name)
            if best is not None and aligned_path is not None:
                self.candidate = best
                self.source = best.source
                self.subtitle = aligned_path
                self.synced = True
                if compare:
                    print(t("cli.selectedCandidate", name=best.name, source=best.source))
                    if best.source == "jimaku":
                        _print_jimaku_entry(best)
                _print_sync_result(self.subtitle, result)
            elif result.get("candidate_quality_accepted") is False:
                _print_rejected(to_align, result)
            if self.subtitle is None and all(_is_image(candidate.path) for candidate in to_align):
                chosen = _choose_with_optional_llm(
                    to_align, self.identity, llm, config.llm.ambiguity_margin, allow_llm=False
                )
                if chosen is not None:
                    self.candidate = chosen
                    self.source = chosen.source
                    self.subtitle = chosen.path
                    print(t("cli.imageCandidate", path=self.subtitle))

    def _align_given_file(self) -> None:
        """A file given on the command line, or an image subtitle found alone."""
        if self.subtitle is None or not self.sync_enabled or self.synced:
            return
        video, args, config, llm = self.video, self.args, self.config, self.llm
        self.reporter.update(SubtitleJobStage.ALIGNING, video=video.name, candidates=1)
        print(t("cli.syncAnalyzing"))
        if _is_image(self.subtitle):
            synchronized_path, result = _align_image(video, self.subtitle, args, config, llm)
            # OCR can still use the original PGS when optional onset-based
            # synchronization has no suitable embedded text reference.
            self.subtitle = synchronized_path if bool(result.get("sync_was_successful")) else self.subtitle
        else:
            given = SubtitleCandidate(path=self.subtitle, source="manual", score=0.0, name=self.subtitle.name)
            _best, self.subtitle, result = _align_text(
                video, [given], args, config, llm, verbose=args.verbose
            )
            if self.subtitle is None:
                _print_rejected([given], result)
        self.alignment = dict(result)
        self.reporter.update(SubtitleJobStage.VALIDATING, video=video.name)
        if self.subtitle is not None:
            _print_sync_result(self.subtitle, result)
        self.timer.mark("single_candidate_sync", accepted=self.subtitle is not None)

    def _fall_back_to_images(self) -> None:
        """No text subtitles passed: the image subtitles found next to them."""
        if self.subtitle is not None or self.image_candidate is None:
            return
        video, args, config, llm = self.video, self.args, self.config, self.llm
        chosen = self.image_candidate
        self.candidate = chosen
        self.source = chosen.source
        self.subtitle = chosen.path
        self.synced = False
        print(t("cli.usingImageFallback", path=self.subtitle))
        if self.sync_enabled:
            self.reporter.update(SubtitleJobStage.ALIGNING, video=video.name, candidates=1)
            synchronized_path, result = _align_image(video, self.subtitle, args, config, llm)
            self.alignment = dict(result)
            _print_sync_result(synchronized_path, result)
            if bool(result.get("sync_was_successful")):
                self.subtitle = synchronized_path

    def _read_images(self) -> None:
        """Image subtitles turned into text (OCR), when Settings allow it."""
        video, args, config = self.video, self.args, self.config
        if not config.matching.ocr_image_subtitles or args.fast_play or args.text_only:
            return
        image_path = (
            self.subtitle
            if self.subtitle is not None
            and self.subtitle.suffix.casefold() in IMAGE_SUBTITLE_EXTENSIONS | {".pgs"}
            else None
        )
        embedded_stream_index = (
            self.embedded_bitmap.stream_index
            if image_path is None
            and self.subtitle is None
            and self.subtitle_id is None
            and self.embedded_bitmap is not None
            else None
        )
        if image_path is None and embedded_stream_index is None:
            return
        print(t("cli.ocrStarting"))
        try:
            ocr_subtitle, ocr_result = image_subtitle_to_srt(
                video,
                config.paths.cache_dir,
                subtitle_path=image_path,
                embedded_stream_index=embedded_stream_index,
                embedded_codec=(
                    self.embedded_bitmap.codec
                    if embedded_stream_index is not None and self.embedded_bitmap is not None
                    else None
                ),
                ffmpeg_path=config.tools.ffmpeg,
                ffprobe_path=config.tools.ffprobe,
                force=args.resync,
            )
        except (OCRUnavailableError, OCRConversionError, OSError, ValueError) as exc:
            ocr_subtitle = None
            ocr_result = {"reason": "ocr_error", "error": str(exc)}
        self.logger.info(
            "RESULT step=subtitle.ocr_prepare video=%s source=%s embedded_stream=%s result=%s",
            video.name,
            image_path or "",
            embedded_stream_index,
            ocr_result,
        )
        ocr_quality = ocr_result.get("quality", {}) if isinstance(ocr_result, dict) else {}
        ocr_accepted = bool(ocr_quality.get("accepted", True))
        if ocr_subtitle is not None and ocr_accepted:
            self.generated_by_ocr = True
            self.ocr_source_path = image_path
            self.ocr_source_stream = embedded_stream_index
            self.subtitle = ocr_subtitle
            self.subtitle_id = None
            self.embedded_bitmap = None
            self.synced = True
            print(tn("cli.ocrDone", ocr_result.get("cue_count", 0), path=ocr_subtitle))
            self.timer.mark(
                "subtitle_ocr",
                reason=ocr_result.get("reason"),
                cues=ocr_result.get("cue_count", 0),
            )
        else:
            reason = ocr_result.get("error", ocr_result.get("reason", "unknown"))
            if ocr_subtitle is not None and not ocr_accepted:
                reason = "quality_review:" + ",".join(ocr_quality.get("warnings", []))
            print(t("cli.ocrFailed", reason=str(reason)))

    def _convert_to_srt(self) -> None:
        subtitle, args, config = self.subtitle, self.args, self.config
        if subtitle is None or args.fast_play:
            return
        suffix = subtitle.suffix.casefold()
        # WebVTT always: the sync engines take no .vtt.
        if suffix != ".vtt" and not (config.matching.convert_ass_to_srt and suffix in {".ass", ".ssa"}):
            return
        converted, conversion_result = convert_to_plain_srt(
            subtitle,
            config.paths.cache_dir,
            ffmpeg_path=config.tools.ffmpeg,
            force=args.resync,
            verbose=args.verbose,
        )
        if converted != subtitle:
            self.subtitle = converted
            print(t("cli.assConverted", path=self.subtitle))
        else:
            print(
                t(
                    "cli.assConversionFailed",
                    error=message(str(conversion_result.get("error", conversion_result.get("reason")))),
                )
            )
        self.timer.mark("subtitle_conversion", reason=conversion_result.get("reason"))

    def _repair_known_source(self) -> None:
        """A release whose file is known to be shifted or cut (source_repairs)."""
        subtitle, candidate, args = self.subtitle, self.candidate, self.args
        if subtitle is None or subtitle.suffix.casefold() != ".srt" or candidate is None or args.fast_play:
            return
        timing_reference_raw = str(self.alignment.get("timing_reference") or "").strip()
        timing_reference = Path(timing_reference_raw).expanduser() if timing_reference_raw else None
        repaired_subtitle, source_repair = apply_known_source_repair(
            subtitle,
            self.config.paths.cache_dir,
            media_id=(int(args.media_id) if args.media_id is not None else None),
            episode=(int(args.episode_hint) if args.episode_hint is not None else None),
            candidate_name=candidate.name,
            timing_reference=timing_reference,
            force=args.resync,
        )
        if repaired_subtitle != subtitle:
            self.subtitle = repaired_subtitle
            self.alignment["source_repair"] = source_repair
            self.logger.info(
                "REPAIR step=subtitle.known_source source=%s rule=%s output=%s",
                candidate.name,
                source_repair.get("rule"),
                self.subtitle,
            )
            if not args.prepare_only:
                print(t("cli.knownSourceRepaired"))

    def _clean_for_playback(self) -> None:
        subtitle, args = self.subtitle, self.args
        if subtitle is None or subtitle.suffix.casefold() != ".srt":
            return
        self.reporter.update(SubtitleJobStage.SELECTING, video=self.video.name)
        cleaned_subtitle, cleanup_result = clean_srt_for_playback(
            subtitle,
            self.config.paths.cache_dir,
            force=args.resync,
        )
        if cleaned_subtitle != subtitle:
            self.subtitle = cleaned_subtitle
            if not args.fast_play:
                print(t("cli.srtCleaned", path=self.subtitle))
        elif args.verbose and cleanup_result.get("reason") not in {"already_clean", "cached"}:
            print(f"SRT cleanup skipped: {cleanup_result.get('reason')}")
        self.logger.info(
            "RESULT step=subtitle.playback_clean source=%s output=%s reason=%s cues=%s conflicts=%s",
            subtitle,
            self.subtitle,
            cleanup_result.get("reason"),
            cleanup_result.get("cue_count"),
            cleanup_result.get("conflict_count"),
        )
        self.timer.mark(
            "playback_clean",
            reason=cleanup_result.get("reason"),
            conflicts=cleanup_result.get("conflict_count"),
        )

    def _fall_back_to_embedded_images(self) -> None:
        if self.has_subtitles or self.embedded_bitmap is None:
            return
        self.source = "embedded_bitmap"
        self.subtitle_id = self.embedded_bitmap.subtitle_id
        print(t("cli.usingEmbeddedImageTrack", sid=self.subtitle_id, codec=self.embedded_bitmap.codec))

    # ------------------------------------------------------------------ the result for the manager
    def _stop_without_subtitles(self) -> int | None:
        if self.has_subtitles:
            return None
        if not self.args.prepare_only:
            print(t("cli.subtitlesNotFound"))
            return None
        from .subtitles.verification import verification_failure

        video, raw = self.video, self.raw_candidate
        failure = verification_failure(self.alignment)
        if failure and (failure["retryable"] or raw is None):
            metadata = {
                "alignment": self.alignment,
                "verification_failure": failure,
                "quality": {"accepted": False, "reason": failure["reason"]},
            }
            self.reporter.update(SubtitleJobStage.WAITING_VERIFICATION, video=video.name, **failure)
            print(t("cli.speechCheckIncomplete", reason=failure["reason"]))
            print("PREPARED_SUBTITLE_META=" + json.dumps(metadata, ensure_ascii=False, default=str))
            print("PREPARE_STATUS=waiting_verification")
            return 4
        if raw is not None:
            metadata = {
                "source": raw.source,
                "name": raw.name,
                "filename_score": raw.score,
                "candidate_path": str(raw.path),
                "raw_unsynced_path": str(raw.path),
                "final_path": "",
                "details": raw.details,
                "alignment": self.alignment,
                "quality": {"accepted": False, "reason": "couldnt_sync"},
            }
            if failure:
                metadata["verification_failure"] = failure
            self.reporter.update(SubtitleJobStage.WAITING_SOURCE, video=video.name)
            print(t("cli.confidentButUnsynced"))
            print("PREPARED_RAW_SUBTITLE=" + str(raw.path))
            print("PREPARED_SUBTITLE_META=" + json.dumps(metadata, ensure_ascii=False, default=str))
            print("PREPARE_STATUS=couldnt_sync")
            return 4
        self.reporter.update(SubtitleJobStage.WAITING_SOURCE, video=video.name)
        print(t("cli.subtitlesNotFoundYet"))
        print("PREPARE_STATUS=waiting_subtitles")
        return 4

    @property
    def _image_subtitle(self) -> bool:
        """What was chosen is pictures of text: it plays, but text is still looked for."""
        if self.subtitle is not None:
            return self.subtitle.suffix.casefold() in IMAGE_SUBTITLE_EXTENSIONS
        return self.embedded_bitmap is not None and self.subtitle_id == self.embedded_bitmap.subtitle_id

    def _remember_result(self) -> None:
        """The next run of this video takes the same subtitles without looking again."""
        video, args, config = self.video, self.args, self.config
        if (
            not self.has_subtitles
            or self._image_subtitle
            or args.sub is not None
            or args.embedded_sid is not None
            or args.force_search
            or args.fast_play
            or self.from_cache
        ):
            return
        try:
            manifest = save_final_pipeline_result(
                video,
                config,
                subtitle=self.subtitle,
                subtitle_id=self.subtitle_id,
                dependency=self.subtitle,
                source=(
                    "ocr"
                    if self.generated_by_ocr
                    else "external"
                    if self.subtitle is not None
                    else "embedded"
                ),
                raw_source=(self.candidate.path if self.candidate is not None else None),
                alignment=self.alignment if isinstance(self.alignment, dict) else None,
                candidate_details=(
                    self.candidate.details
                    if self.candidate is not None and isinstance(self.candidate.details, dict)
                    else None
                ),
            )
        except OSError as exc:
            # Only the shortcut for the next run is lost (a full disk, a removed video):
            # the subtitles prepared just now are still used.
            self.logger.warning(
                "SKIP step=pipeline.final_cache video=%s cache=write_failed error=%r", video.name, str(exc)
            )
            self.timer.mark("final_cache", cache="write_failed")
            return
        self.logger.info(
            "RESULT step=pipeline.final_cache video=%s cache=write manifest=%s subtitle=%s embedded_sid=%s",
            video.name,
            manifest,
            self.subtitle or "",
            self.subtitle_id,
        )
        self.timer.mark("final_cache", cache="write")

    def _report_prepared(self) -> int:
        """Print what the manager reads: the metadata, then the file or track and the status."""
        video, args, config = self.video, self.args, self.config
        evidence = dict(self.alignment)
        if self.subtitle_id is not None and not evidence:
            evidence = {
                "sync_was_successful": True,
                "reference_alignment_reliable": True,
                "engine": "embedded-exact",
                "reason": "embedded_exact_video_clock",
            }
        quality = quality_from_result(
            evidence,
            accepted=not self._image_subtitle and self.has_subtitles,
            reason=str(
                evidence.get("candidate_quality_reason")
                or evidence.get("reason")
                or ("embedded exact video clock" if self.subtitle_id is not None else "prepared")
            ),
        )
        metadata = self._metadata(evidence, quality)
        if args.compare_with is not None and self.subtitle is not None and not self.generated_by_ocr:
            from .subtitles import agreement

            metadata["timing_agreement"] = agreement.compare_files(
                video,
                args.compare_with,
                self.subtitle,
                config.paths.cache_dir,
                ffmpeg=config.tools.ffmpeg,
                ffprobe=config.tools.ffprobe,
            )
            self.logger.info(
                "RESULT step=subtitle.timing_agreement video=%s %s",
                video.name,
                json.dumps(metadata["timing_agreement"], ensure_ascii=False, sort_keys=True),
            )
        print("PREPARED_SUBTITLE_META=" + json.dumps(metadata, ensure_ascii=False, default=str))
        if self._image_subtitle:
            self.reporter.update(SubtitleJobStage.WAITING_SOURCE, video=video.name, bitmap=True)
            # Bitmap PGS/SUP is a Library-only fallback, never a completed
            # background preparation result. Remove a manifest written by an
            # older release so future retries continue searching for text.
            invalidate_final_pipeline_result(video, config)
            if self.subtitle is not None:
                print(f"PREPARED_SUBTITLE={self.subtitle}")
            elif self.embedded_bitmap is not None:
                print(f"PREPARED_EMBEDDED_SID={self.subtitle_id or self.embedded_bitmap.subtitle_id}")
            print("PREPARE_STATUS=waiting_text_subtitles")
            return 4
        if self.part_boundary is not None:
            print(f"PREPARED_PART_BOUNDARY={self.part_boundary:.3f}")
        print(f"PREPARED_SUBTITLE={self.subtitle or ''}")
        if self.subtitle_id is not None:
            print(f"PREPARED_EMBEDDED_SID={self.subtitle_id}")
        print("PREPARE_STATUS=ready")
        self.reporter.update(
            SubtitleJobStage.READY,
            video=video.name,
            confidence=quality.confidence.value,
            quality=quality.score,
        )
        return 0

    def _metadata(self, evidence: dict[str, Any], quality: Any) -> dict[str, Any]:
        subtitle, candidate = self.subtitle, self.candidate
        return {
            "source": self.source or (candidate.source if candidate else ""),
            "name": candidate.name
            if candidate
            else (subtitle.name if subtitle else "embedded" if self.subtitle_id is not None else ""),
            # The public score is final prepared quality. Filename ranking is
            # retained only as discovery evidence and never drives upgrades.
            "score": quality.score,
            "filename_score": candidate.score if candidate else None,
            "candidate_path": str(candidate.path) if candidate else str(subtitle or ""),
            "final_path": str(subtitle or ""),
            "embedded_sid": self.subtitle_id,
            "details": candidate.details if candidate else {},
            "generated_by_ocr": bool(self.generated_by_ocr),
            "ocr_source_path": str(self.ocr_source_path or ""),
            "ocr_source_embedded_stream_index": self.ocr_source_stream,
            "alignment": evidence,
            "quality": quality.as_dict(),
        }

    # ------------------------------------------------------------------ the player
    def _play(self) -> int:
        """mpv with the subtitles found; returns its exit code when it is closed."""
        from .private_files import private_socket_dir

        video, args, config = self.video, self.args, self.config
        env = self._script_environment()
        self._tell_the_progress_script(env)
        # Replay / previous / next line and auto-pause at line end.
        scripts = [_mpv_script("pudge_line_keys.lua")]
        segments_file = self._skip_session(env, scripts)
        segments_pending = segments_file is not None and _session_pending(segments_file)
        arguments = self._player_arguments(env, scripts)
        # Never in a shared /tmp: whoever connects to mpv's socket can run commands as this user.
        ipc_socket = private_socket_dir() / f"pudge-mpv-{secrets.token_hex(10)}.sock"
        command = build_mpv_command(
            config.tools.mpv,
            video,
            self.subtitle,
            self.subtitle_id,
            arguments,
            script=_mpv_script("pudge_anilist.lua"),
            ipc_socket=ipc_socket,
            extra_scripts=scripts,
        )
        self.timer.mark("ready_to_launch", subtitle=self.subtitle or "", embedded_sid=self.subtitle_id)
        self.logger.info(
            "EVENT mpv.launch video=%s subtitle=%s embedded_sid=%s sub_fix_timing=%s skip_segments=%s",
            video,
            self.subtitle or "",
            self.subtitle_id,
            next((arg for arg in command if arg.startswith("--sub-fix-timing")), ""),
            ("pending" if segments_pending else "session") if segments_file is not None else "none",
        )
        stop_marker = None
        if not args.dry_run:
            # Kept for as long as mpv runs: background subtitle work stops for it (without it the
            # scheduled agent started ffmpeg/ffsubsync while the user was watching).
            # The marker names mpv's socket: the OP/ED detection may run while it is paused.
            # Refreshed while mpv runs: a 6-hour-old marker of a long session is not "stale".
            mark_foreground(config.paths.cache_dir, video=video, mpv_ipc=ipc_socket)
            stop_marker = keep_foreground(config.paths.cache_dir)
        playback_detection = None
        if segments_pending and segments_file is not None:
            playback_detection = _start_playback_intro_detection(config, video, segments_file)
        try:
            return run_mpv(
                command,
                dry_run=args.dry_run,
                env_overrides=env,
                focus=args.fullscreen,
            )
        finally:
            if playback_detection is not None:
                playback_detection.stop()
            if stop_marker is not None:
                stop_marker()
            ipc_socket.unlink(missing_ok=True)
            # The tracking file stays: deleting it here beat the detached "count on
            # close" helper (started as mpv exits) to it, so the episode was never
            # counted. create_tracking_file removes old ones at the next launch.
            if segments_file is not None:
                try:
                    segments_file.unlink(missing_ok=True)
                except OSError:
                    pass

    def _script_environment(self) -> dict[str, str]:
        """What every script of Pudge in mpv is told about the video and Settings."""
        from .mpv_assistant import llm_configured

        video, config = self.video, self.config
        env = {
            "PUDGE_PYTHON": python_executable(),
            "PUDGE_CONFIG": str(config.config_path),
            "PUDGE_UI_LANGUAGE": config.ui.language,
            # The mpv scripts read their OSD texts from the interface catalog.
            "PUDGE_LOCALE_FILE": str(catalog_path(config.ui.language)),
            "PUDGE_APP_NAME": APP_NAME,
            "PUDGE_PLAYBACK_ENABLED": "1" if config.playback.enabled else "0",
            "PUDGE_PLAYBACK_VIDEO": str(video),
            "PUDGE_PLAYBACK_INTERVAL": str(config.playback.save_interval_seconds),
            "PUDGE_SHORTCUT_MARK_WATCHED": config.shortcuts.mpv_mark_watched,
            "PUDGE_SHORTCUT_TRANSLATE_SUBTITLE": config.shortcuts.mpv_translate_subtitle,
            "PUDGE_SHORTCUT_EXPLAIN_SUBTITLE": config.shortcuts.mpv_explain_subtitle,
            # Line keys (pudge_line_keys.lua) and the carried-delay reset; "" leaves a key unbound.
            **mpv_line_shortcut_env(config.shortcuts),
            "PUDGE_LLM_CONFIGURED": "1" if llm_configured(config) else "0",
            "PUDGE_SUBTITLE_PATH": str(self.subtitle or ""),
            # The embedded track Pudge chose (no external file): the mpv script saves
            # the z/x delay only while this track or the prepared file is shown.
            "PUDGE_SUBTITLE_SID": str(self.subtitle_id)
            if self.subtitle is None and self.subtitle_id is not None
            else "",
        }
        if self.has_subtitles:
            # Every original file found for the episode, as extra tracks beside the prepared ones.
            originals = _original_subtitles_for_playback(video, self.subtitle, config)
            if originals:
                env["PUDGE_SUBTITLE_ORIGINALS"] = json.dumps(
                    [str(path) for path in originals], ensure_ascii=False
                )
        return env

    def _tell_the_progress_script(self, env: dict[str, str]) -> None:
        """The AniList entry whose progress pudge_anilist.lua updates near the end."""
        config, anime = self.config, self.tracking_anime
        if anime is None or self.tracking_episode is None or not config.anilist.access_token:
            return
        threshold = max(0.1, min(0.99, config.anilist.watched_threshold))
        title = anime.titles[0] if anime.titles else str(anime.id)
        episode_end, boundary = self._second_episode(anime, self.tracking_episode)
        tracking_file = create_tracking_file(
            config.paths.cache_dir,
            TrackingPayload(
                video=str(self.video),
                title=title,
                media_id=anime.id,
                episode=self.tracking_episode,
                total_episodes=anime.episodes,
                threshold=threshold,
                mapping_key=self.tracking_mapping_key,
                episode_end=episode_end,
                part_boundary=boundary,
            ),
        )
        env.update(
            {
                "PUDGE_ANILIST_TRACKING_FILE": str(tracking_file),
                "PUDGE_ANILIST_THRESHOLD": str(threshold),
                "PUDGE_ANILIST_MAX_REMAINING_MINUTES": str(
                    max(0.0, config.anilist.watched_max_remaining_minutes)
                ),
                "PUDGE_ANILIST_MEDIA_ID": str(anime.id),
                "PUDGE_ANILIST_TITLE": title,
                "PUDGE_ANILIST_AUTO_UPDATE": "1" if self.tracking_auto else "0",
            }
        )
        if episode_end is not None:
            # Episode one of a two-episode file counts where episode two starts
            # (half the file when subtitles have not found the boundary).
            env["PUDGE_ANILIST_PART_BOUNDARY"] = f"{boundary:.3f}" if boundary is not None else "half"

    def _second_episode(self, anime: AniListAnime, episode: int) -> tuple[int | None, float | None]:
        """The second episode of a two-episode file and where it starts, when known."""
        args = self.args
        span = _double_episode_span_from_args(args)
        if span is None or self.anime_hint is None:
            return None, None
        resolved = _tracking_episode_from_hint(self.anime_hint, span[1], self.config, self.logger)
        if resolved is None or resolved[0].id != anime.id or resolved[1] != episode + 1:
            return None, None
        # The boundary worked out in this run when none was passed (a run without
        # --fast-play counted episode 1 at half the file).
        boundary = getattr(args, "part_boundary", None) or self.part_boundary
        return resolved[1], float(boundary) if boundary and boundary > 0 else None

    def _skip_session(self, env: dict[str, str], scripts: list[Path]) -> Path | None:
        """The OP/ED skip button: only already detected segments; never analysed here. A file
        without them gets a pending session that a background step fills while mpv plays."""
        config = self.config
        if not getattr(config.playback, "skip_segments_enabled", True):
            return None
        scripts.append(_mpv_script("pudge_skip_segments.lua"))
        env["PUDGE_SHORTCUT_SKIP_SEGMENT"] = config.shortcuts.mpv_skip_segment
        if self.args.dry_run:
            return None
        try:
            from .intro_skipper import detection_enabled, write_playback_session

            session = write_playback_session(
                config.paths.cache_dir, self.video, pending=detection_enabled(config)
            )
        except Exception as exc:  # noqa: BLE001 - skipping is optional
            self.logger.warning("FAIL step=intro_skipper.session error=%r", str(exc)[:200])
            return None
        if session is not None:
            env["PUDGE_SEGMENTS_FILE"] = str(session)
        return session

    def _player_arguments(self, env: dict[str, str], scripts: list[Path]) -> list[str]:
        args, config = self.args, self.config
        arguments = list(config.tools.mpv_extra_args)
        self._study_plugin(arguments, scripts)
        if args.start_at and args.start_at > 0:
            arguments.append(f"--start={max(0.0, float(args.start_at)):.3f}")
        if not any(arg.startswith("--sub-delay") for arg in arguments):
            remembered_delay = _remembered_subtitle_delay_for_launch(
                config, self.video, self.subtitle, self.subtitle_id
            )
            if remembered_delay is not None:
                # The z/x delay set last time for this same prepared subtitle.
                arguments.append(f"--sub-delay={remembered_delay:.3f}")
            elif not args.dry_run:
                carried_delay = _carried_subtitle_delay_for_launch(
                    config, self.video, self.subtitle, self.subtitle_id
                )
                if carried_delay is not None:
                    # Set by hand on other episodes of this release; the mpv script says so and
                    # offers the reset key.
                    arguments.append(f"--sub-delay={carried_delay:.3f}")
                    env["PUDGE_SUBTITLE_DELAY_CARRIED"] = f"{carried_delay:.3f}"
        # No spatial audio: surround is downmixed by mpv (an explicit --audio-channels wins).
        if getattr(config.playback, "stereo_downmix", False) and not any(
            arg.startswith("--audio-channels") for arg in arguments
        ):
            arguments.append("--audio-channels=stereo")
        if args.fullscreen and not any(
            arg in {"--fs", "--fullscreen"} or arg.startswith("--fs=") for arg in arguments
        ):
            arguments.append("--fs")
        return arguments

    def _study_plugin(self, arguments: list[str], scripts: list[Path]) -> None:
        """The study plugin chosen in Settings (JitenMPV or jpdb-mpv-plugin), and only it."""
        config = self.config
        try:
            from .first_experience import mpv_study_script_plan
            from .light_novels import LightNovelService

            study_settings = LightNovelService(config).settings()
            study_plan = mpv_study_script_plan(
                config.tools.mpv_study_plugin,
                jiten_api_key=study_settings.jiten_api_key,
                jpdb_api_token=study_settings.jpdb_api_token,
            )
            if (
                sys.platform == "darwin"
                and study_plan.get("selected") == "jiten"
                and not config.ui.jiten_developer_tools_confirmed
            ):
                self.logger.warning(
                    "ACTION_REQUIRED step=jiten.developer_tools "
                    "detail='Enable both Pudge and mpv in Privacy & Security > Developer Tools'"
                )
            if study_plan["exclusive"]:
                # Explicit loading keeps all ordinary user scripts while ensuring
                # JitenMPV and jpdb-mpv-plugin never run together in Pudge's mpv.
                arguments.append("--load-scripts=no")
                arguments.extend(f"--script={path}" for path in study_plan["scripts"])
            if study_plan.get("selected") == "jiten":
                # JitenMPV's program can crash right after mpv opens; this starts it again.
                scripts.append(_mpv_script("pudge_jiten_restart.lua"))
        except (OSError, ValueError):
            # Playback remains available if a third-party plugin is being changed
            # on disk while the command is constructed.
            pass


def _mpv_script(name: str) -> Path:
    return Path(str(files("pudge").joinpath(f"mpv_scripts/{name}")))


def process_video(
    video: Path,
    args: argparse.Namespace,
    config: AppConfig,
    llm: OllamaClient | None,
) -> int:
    """Find and check the subtitles of ``video``, then play it (or, with ``--prepare-only``, print
    what was found)."""
    video = video.expanduser().resolve()
    if not video.is_file():
        raise RuntimeError(err("cli.videoNotFound", path=video))
    return _VideoRun(video, args, config, llm).run()


def _session_pending(path: Path) -> bool:
    try:
        return bool(json.loads(Path(path).read_text(encoding="utf-8")).get("pending"))
    except (OSError, ValueError, AttributeError):
        return False


def _start_playback_intro_detection(config: AppConfig, video: Path, session: Path):
    """OP/ED detection for the video mpv is about to play, beside it (never blocks playback).

    One step at a time in the low-RAM worker (numpy stays out of this process); the
    segments it finds reach the running mpv through the pending session file.
    """
    try:
        from . import low_ram
        from .intro_skipper import PlaybackDetection

        logger = configure_logging()
        payload = {
            "config_path": str(config.config_path),
            "incomplete_paths": [],
            "playback_video": str(video),
        }

        def inline():
            from .low_ram_worker import intro_pass

            return intro_pass(payload)

        def run_pass():
            return low_ram.worker_or_inline(
                "intro_pass",
                payload,
                inline,
                use_worker=low_ram.worker_allowed(config),
                logger=logger,
                timeout=600.0,
            )

        return PlaybackDetection(
            cache_dir=config.paths.cache_dir, video=video, session=session, run_pass=run_pass, logger=logger
        ).start()
    except Exception as exc:  # noqa: BLE001 - skipping is optional
        configure_logging().warning("FAIL step=intro_skipper.playback error=%r", str(exc)[:200])
        return None


def doctor(config: AppConfig) -> int:
    print(f"Config: {config.config_path} ({'ok' if config.config_path.exists() else 'missing'})")
    status = 0
    for label, command, version_args in (
        ("mpv", config.tools.mpv, ["--version"]),
        ("ffmpeg", config.tools.ffmpeg, ["-version"]),
        ("ffprobe", config.tools.ffprobe, ["-version"]),
    ):
        resolved = shutil.which(command) if "/" not in command else command
        if label == "mpv" and not (resolved and Path(resolved).is_file()):
            # mpv is optional (install.sh no longer installs it): missing is not a broken install.
            print(t("cli.doctorMpvOptional", path=command))
            continue
        ok = False
        detail = "missing"
        if resolved and Path(resolved).is_file():
            try:
                completed = subprocess.run(
                    [resolved, *version_args],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=8,
                    check=False,
                )
                ok = completed.returncode == 0
                detail = "ok" if ok else f"broken, exit={completed.returncode}"
            except (OSError, subprocess.TimeoutExpired) as exc:
                detail = f"broken: {exc}"
        print(f"{label}: {resolved or command} ({detail})")
        status |= 0 if ok else 1

    try:
        import ffsubsync  # noqa: F401

        print("ffsubsync: ok")
    except ImportError:
        print("ffsubsync: missing")
        status |= 1

    alass = shutil.which(config.tools.alass) if "/" not in config.tools.alass else config.tools.alass
    if not alass and config.tools.alass in {"alass", "alass-cli"}:
        alass = shutil.which("alass-cli") or shutil.which("alass")
    print(
        f"alass: {alass or config.tools.alass} ({'ok' if alass else 'missing; auto fallback to ffsubsync'})"
    )

    # macOS's bsdtar unpacks .7z/.rar; 7-Zip is optional (a fallback) and no longer installed.
    unpacker = find_bsdtar() or find_7zip()
    print(
        f"Archive tool (.7z/.rar): {unpacker or 'missing'} "
        f"({'ok' if unpacker else 'missing; .7z/.rar Jimaku and Light Novel archives unavailable'})"
    )

    print(f"Jimaku API key: {'set' if config.jimaku.api_key else 'missing'}")
    print(
        "AniList: "
        f"enabled={'yes' if config.anilist.enabled else 'no'}, "
        f"token={'set' if config.anilist.access_token else 'missing'}, "
        f"auto_update={'yes' if config.anilist.auto_update_progress else 'no'}, "
        f"threshold={config.anilist.watched_threshold * 100:.1f}%"
    )
    print(f"Library: {config.library.root_dir} ({'ok' if config.library.root_dir.exists() else 'missing'})")
    database_path = config.library.database_path
    if not database_path.is_file():
        # A check only: opening it created an empty library here (on the system disk when
        # the library's disk is unplugged) and migrated it under a running Pudge. Missing is
        # normal before the first start of the app.
        print(f"Database: {database_path} (missing)")
    else:
        try:
            uri = Path(database_path).resolve().as_uri() + "?mode=ro"
            with closing(sqlite3.connect(uri, uri=True, timeout=5)) as conn:
                row = conn.execute("PRAGMA quick_check").fetchone()
            result = str(row[0] if row else "no result")
            if result.casefold() == "ok":
                print(f"Database: {database_path} (ok)")
            else:
                print(f"Database: {database_path} (broken: {result})")
                status |= 1
        except sqlite3.Error as exc:
            print(f"Database: {database_path} (broken: {exc})")
            status |= 1
    from .sources import load_sources

    print(
        "Release search: "
        f"enabled={'yes' if config.nyaa.enabled else 'no'}, "
        f"source={load_sources(config).release_host or 'not set'}, "
        f"mode={config.nyaa.proxy_mode}, "
        f"proxy={'set' if config.nyaa.proxy_url else 'empty'}, "
        f"auto_download={'yes' if config.nyaa.auto_download_current else 'no'}"
    )
    print(
        "Agent: "
        f"enabled={'yes' if config.agent.enabled else 'no'}, "
        f"torrent_poll={config.agent.poll_minutes}m, "
        f"anilist_refresh={config.agent.anilist_refresh_minutes}m, "
        f"subtitle_poll={config.agent.subtitle_poll_minutes}m, "
        f"delete_after={config.agent.delete_after_watched_hours}h"
    )
    if config.qbittorrent.enabled or config.aria2.enabled:
        try:
            from .manager import AnimeManager

            manager = AnimeManager(config)
            client = manager.qbt_client()
            try:
                torrent_version = client.version()
            finally:
                client.close()
            print(f"Torrent backend: {manager.torrent_backend_name()} ({torrent_version})")
        except Exception as exc:
            print(f"Torrent backend: unavailable ({exc})")
            status |= 1
    else:
        print("Torrent backend: disabled")
    if config.llm.enabled:
        candidate = OllamaClient(config.llm, config.paths.cache_dir)
        try:
            print(f"LLM: {'ok' if candidate.available() else 'unavailable'} ({config.llm.model})")
        finally:
            candidate.close()
    else:
        print("LLM: disabled")
    return status


def _repair_episode_identity(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog=f"{APP_CLI} repair-episode-identity",
        description="Review a local file identity repair, then explicitly apply the saved plan. Close playback before applying.",
    )
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument(
        "--apply-plan", type=Path, help="Apply a previously reviewed JSON plan; creates a database backup"
    )
    parser.add_argument("--plan-file", type=Path, help="Write a read-only repair plan for review")
    parser.add_argument("--video", type=Path)
    parser.add_argument("--torrent-hash")
    for name in ("media-id", "expected-media-episode", "media-episode", "release-episode"):
        parser.add_argument("--" + name, type=int)
    parser.add_argument(
        "--migrate-history",
        action="store_true",
        help="Relabel the single watch-history entry of this file to the corrected episode (shown in the plan)",
    )
    args = parser.parse_args(argv)
    database_path = args.database.expanduser().resolve()
    try:
        if not database_path.is_file():
            raise ValueError("The selected database does not exist")
        # Do not initialize/migrate a user's database as a side effect of a dry-run.
        with sqlite3.connect(f"{database_path.as_uri()}?mode=ro", uri=True) as conn:
            if conn.execute("PRAGMA user_version").fetchone()[0] != LATEST_SCHEMA_VERSION:
                raise ValueError("Open the current app once to migrate this database before repairing")
        db = Database(database_path, initialize=False)
        if args.apply_plan:
            if (
                args.plan_file
                or args.video
                or args.torrent_hash
                or args.migrate_history
                or any(
                    getattr(args, name) is not None
                    for name in ("media_id", "expected_media_episode", "media_episode", "release_episode")
                )
            ):
                parser.error("--apply-plan must be used without dry-run parameters")
            plan = json.loads(args.apply_plan.read_text(encoding="utf-8"))
            result = db.apply_episode_identity_repair(plan)
        else:
            required = (
                "plan_file",
                "video",
                "torrent_hash",
                "media_id",
                "expected_media_episode",
                "media_episode",
                "release_episode",
            )
            if any(getattr(args, name) is None for name in required):
                parser.error(
                    "dry-run requires --plan-file, --video, --torrent-hash and all episode identity parameters"
                )
            result = db.plan_episode_identity_repair(
                args.torrent_hash,
                args.video,
                media_id=args.media_id,
                expected_media_episode=args.expected_media_episode,
                media_episode=args.media_episode,
                release_episode=args.release_episode,
                migrate_history=args.migrate_history,
            )
            # A reviewed plan must not be silently overwritten by a fresh snapshot.
            with args.plan_file.open("x", encoding="utf-8") as stream:
                json.dump(result, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1 if result.get("conflicts") else 0
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error) as exc:
        print(f"Identity repair failed: {exc}", file=sys.stderr)
        return 1


def _run_mpv_helper(args: argparse.Namespace, config: AppConfig) -> int:
    """Subtitle prewarm / translation, playback save and AniList count started by mpv."""
    if args.subtitle_prewarm_file:
        from .mpv_study import SubtitleStudyApi

        try:
            if hasattr(os, "nice"):
                try:
                    os.nice(10)
                except OSError:
                    pass
            result = SubtitleStudyApi(config, media_id=args.subtitle_study_media_id).prewarm_file(
                args.subtitle_prewarm_file,
                start_seconds=args.subtitle_prewarm_from,
                ipc_socket=args.subtitle_prewarm_ipc or None,
            )
        except Exception as exc:
            print(f"Subtitle translation prewarm failed: {exc}", file=sys.stderr)
            return 1
        print("PUDGE_TRANSLATION_PREWARM_JSON=" + json.dumps(result, ensure_ascii=False))
        return 0
    if args.subtitle_translate:
        from .mpv_study import SubtitleStudyApi

        try:
            result = SubtitleStudyApi(config, media_id=args.subtitle_study_media_id).translate_visible(
                args.subtitle_study_text,
                args.subtitle_study_context,
                subtitle_path=args.subtitle_study_file,
                position=args.subtitle_study_time,
                secondary=args.subtitle_study_secondary,
            )
        except Exception as exc:
            print(f"Subtitle translation failed: {exc}", file=sys.stderr)
            return 1
        print("PUDGE_TRANSLATION_JSON=" + json.dumps(result, ensure_ascii=False))
        return 0
    if args.playback_save:
        return _run_playback_save(args, config)
    return _run_anilist_action(args, config)


def _stop_on_sigterm() -> object | None:
    """Turn the manager's SIGTERM into SystemExit, so ``finally`` blocks clean up.

    The manager starts a background prepare in its own process group and cancels
    it by signalling the group: ffmpeg, alass and the candidate pool get the same
    SIGTERM, and this process stops through its cleanup instead of mid-write.
    Returns the previous handler, or None when it could not be installed.
    """

    def stop(signum: int, _frame: object) -> None:
        raise SystemExit(128 + int(signum))

    try:
        return signal.signal(signal.SIGTERM, stop)
    except ValueError:  # not the main thread
        return None


def main(argv: list[str] | None = None) -> int:
    from .private_files import harden_private_storage
    from .process_priority import lower_if_requested

    harden_private_storage()
    lower_if_requested()
    command_args = list(sys.argv[1:] if argv is None else argv)
    if command_args and command_args[0] == "repair-episode-identity":
        return _repair_episode_identity(command_args[1:])
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.init_config:
        path = write_default_config(args.config)
        print(path)
        return 0

    config = load_config(args.config)
    from .providers.anilist import configure_rate_limit_dir

    configure_rate_limit_dir(getattr(getattr(config, "paths", None), "cache_dir", None))
    from . import jiten_client

    jiten_client.configure(getattr(getattr(config, "paths", None), "cache_dir", None))
    if args.export_episode_debug:
        if args.playback_video is None:
            print("Episode debug export requires --playback-video", file=sys.stderr)
            return 1
        from .debug_snapshot import DebugSnapshotService
        from .manager import AnimeManager

        video = args.playback_video.expanduser().resolve()
        manager = AnimeManager(config)
        episode = manager.db.episode_by_path(video)
        if episode is None or episode.media_id is None:
            print(f"Episode is not present in the local library: {video}", file=sys.stderr)
            return 1
        payload = DebugSnapshotService(manager, cache_dir=config.paths.cache_dir).snapshot(
            episode.media_id, episode.media_episode
        )
        target = debug_log_dir() / (
            f"pudge-debug-{int(episode.media_id)}"
            f"-ep{episode.media_episode if episode.media_episode is not None else 'movie'}"
            f"-{int(time.time())}.json"
        )
        # The same redaction as the debug ZIP: stored client payloads (raw), helper
        # command lines and job details can carry credentials.
        from .diagnostics import DebugBundleBuilder

        redacted = DebugBundleBuilder._redact(payload)
        target.write_text(json.dumps(redacted, ensure_ascii=False, indent=2), encoding="utf-8")
        if sys.platform == "darwin":
            subprocess.run(["open", "-R", str(target)], check=False)
        print(f"PUDGE_EPISODE_DEBUG={target}")
        return 0
    if args.subtitle_prewarm_file or args.subtitle_translate or args.playback_save or args.anilist_action:
        # mpv's helpers open the library directly: wait while the app restores a
        # backup over it (see restore_guard).
        from .restore_guard import RestoreInProgress, database_use

        try:
            with database_use(config.library.database_path):
                return _run_mpv_helper(args, config)
        except RestoreInProgress as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
    if args.app:
        from .app_ui import launch_app

        return launch_app(args.config)
    if args.agent_once:
        from .manager import AnimeManager

        stats = AnimeManager(config).run_once()
        print(", ".join(f"{key}={value}" for key, value in stats.items()))
        return 0
    if args.anilist_correct:
        if len(args.videos) != 1:
            parser.error("--anilist-correct needs exactly one video file")
        return _correct_anilist_mapping(args.videos[0], args.anilist_correct, config)
    if args.doctor:
        return doctor(config)
    if not args.videos:
        from .app_ui import launch_app

        return launch_app(args.config)

    background_prepare = os.environ.get("PUDGE_BACKGROUND_PREPARE") == "1"
    # Subtitle candidates may be checked 2-3 at a time in this process's children
    # (only on mains power; see syncing._candidate_evaluation_workers).
    os.environ.setdefault("PUDGE_CANDIDATE_PROCESSES", "auto")
    # A manual ``--prepare-only`` is foreground work too: the user is waiting
    # for this exact episode. Only manager-spawned workers carry the explicit
    # background marker and are allowed to run without claiming priority.
    if not background_prepare:
        mark_foreground(config.paths.cache_dir, video=args.videos[0].expanduser())

    llm: OllamaClient | None = None
    all_videos_have_final_cache = bool(args.videos) and all(
        final_pipeline_cache_available(video.expanduser().resolve(), config) for video in args.videos
    )
    cache_shortcut_allowed = (
        not args.resync
        and args.sub is None
        and args.embedded_sid is None
        and not args.force_search
        and not args.fast_play
    )
    need_llm = (
        not args.fast_play
        and config.llm.enabled
        and bool(config.llm.model)
        and not (cache_shortcut_allowed and all_videos_have_final_cache)
    )
    if need_llm:
        candidate = OllamaClient(config.llm, config.paths.cache_dir)
        if candidate.available():
            llm = candidate
        else:
            candidate.close()
            print(t("cli.llmUnavailable"))
    elif cache_shortcut_allowed and all_videos_have_final_cache and config.llm.enabled:
        configure_logging().info("SKIP step=llm.available reason=all_videos_final_cache")

    exit_code = 0
    previous_sigterm = _stop_on_sigterm() if background_prepare else None
    try:
        for video in args.videos:
            try:
                exit_code = process_video(video, args, config, llm)
            except (RuntimeError, JimakuError, KeyboardInterrupt) as exc:
                print(t("error.generic", error=exc), file=sys.stderr)
                exit_code = MPV_MISSING_EXIT_CODE if isinstance(exc, MpvNotFoundError) else 1
            if exit_code != 0:
                break
    finally:
        clear_foreground(config.paths.cache_dir, pid=os.getpid())
        if llm is not None:
            llm.close()
        if previous_sigterm is not None:
            signal.signal(signal.SIGTERM, previous_sigterm)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
