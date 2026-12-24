"""One video given to ``pudge.cli`` goes through steps of their own (``cli._VideoRun``).

It was one function of 1100 lines, and several of its branches had no test at all: a number above
the entry's last episode, a file with two episodes, a video that is still arriving, a file that
matched but did not synchronize. The split was checked by running the old and the new code on 8000
random sets of answers (the same calls, printed lines, log lines and environment of mpv); these
tests keep the branches that nothing covered. Invented data only.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import pudge.cli as cli
from pudge.config import AppConfig
from pudge.media import MediaProbeError
from pudge.models import AniListAnime, EmbeddedSubtitle, SubtitleCandidate
from pudge.subtitle_formats import write_srt


@pytest.fixture
def config(tmp_path, monkeypatch) -> AppConfig:
    config = AppConfig()
    config.config_path = tmp_path / "config.toml"
    config.library.database_path = tmp_path / "library.sqlite3"
    config.paths.cache_dir = tmp_path / "cache"
    config.paths.subtitle_dirs = []
    config.anilist.enabled = False
    config.playback.skip_segments_enabled = False
    monkeypatch.setattr(cli, "find_embedded_japanese_subtitles", lambda *a, **k: [])
    monkeypatch.setattr(cli, "find_local_subtitles", lambda **k: [])
    monkeypatch.setattr(cli, "_find_online_subtitles", lambda *a, **k: [])
    return config


@pytest.fixture
def video(tmp_path) -> Path:
    path = tmp_path / "Show - 17.mkv"
    path.write_bytes(b"video")
    return path


def _subtitle(tmp_path: Path, name: str = "ep.ja.srt") -> Path:
    path = tmp_path / name
    write_srt([(10.0 + 5 * i, 12.0 + 5 * i, f"せりふ{i}") for i in range(200)], path)
    return path


def _anime(number: int, title: str, episodes: int) -> AniListAnime:
    return AniListAnime(
        id=number, titles=[title], synonyms=[], season_year=None, episodes=episodes, format="TV"
    )


def _run(video: Path, config: AppConfig, *arguments: str) -> int:
    return cli.process_video(video, cli.build_parser().parse_args([*arguments, str(video)]), config, None)


def _player(monkeypatch) -> list[dict[str, str]]:
    """What mpv's scripts were told, one entry per launch; mpv itself is not started."""
    launches: list[dict[str, str]] = []
    monkeypatch.setattr(
        cli, "run_mpv", lambda command, **options: launches.append(options["env_overrides"]) or 0
    )
    return launches


def _progress(env: dict[str, str]) -> dict[str, object]:
    return json.loads(Path(env["PUDGE_ANILIST_TRACKING_FILE"]).read_text(encoding="utf-8"))


@pytest.mark.parametrize("known_here", [True, False])
def test_a_number_above_the_last_episode_counts_in_its_own_entry(
    config, video, monkeypatch, capsys, known_here
) -> None:
    config.anilist.enabled, config.anilist.access_token = True, "token"
    config.anilist.auto_update_progress = True
    first, second = _anime(11, "Show", 12), _anime(12, "Show Part 2", 12)
    monkeypatch.setattr(cli, "_resolve_tracking_anilist", lambda *a: (first, "key"))
    monkeypatch.setattr(cli, "_jimaku_episode_aliases", lambda *a: [17, 5] if known_here else [17])
    asked: list[int] = []

    class Client:
        def __init__(self, *_a, **_k) -> None: ...

        def resolve_absolute_episode(self, _start, absolute):
            asked.append(absolute)
            return second, 5, [first, second]

        def close(self) -> None: ...

    monkeypatch.setattr(cli, "AniListClient", Client)
    launches = _player(monkeypatch)
    assert _run(video, config) == 0
    payload = _progress(launches[0])
    # The relations known on this Mac first; AniList only when they do not say.
    assert (payload["media_id"], payload["episode"], asked) == ((11, 5, []) if known_here else (12, 5, [17]))
    assert launches[0]["PUDGE_ANILIST_AUTO_UPDATE"] == "1"
    capsys.readouterr()


def test_a_two_episode_file_counts_the_first_one_where_the_second_starts(
    config, video, tmp_path, monkeypatch, capsys
) -> None:
    config.anilist.enabled, config.anilist.access_token = True, "token"
    joined = _subtitle(tmp_path)
    found = [(joined, {"engine": "double-episode", "reason": "ok"}, 710.25)]
    monkeypatch.setattr(cli, "_prepare_double_episode_subtitles", lambda *a: found[0])
    monkeypatch.setattr(cli, "find_local_subtitles", lambda **k: pytest.fail("one episode's files"))
    launches = _player(monkeypatch)
    both = ("--media-id", "11", "--media-title", "Show", "--media-episodes", "12")
    both += ("--episode-hint", "1", "--episode-end-hint", "2")

    monkeypatch.setattr(cli, "_resolve_tracking_anilist", lambda *a: (_anime(11, "Show", 12), "key"))
    monkeypatch.setattr(cli, "_anilist_episode", lambda *a: 1)
    assert _run(video, config, *both) == 0
    payload = _progress(launches[0])
    assert (payload["episode"], payload["episode_end"], payload["part_boundary"]) == (1, 2, 710.25)
    assert launches[0]["PUDGE_ANILIST_PART_BOUNDARY"] == "710.250"

    assert _run(video, config, "--prepare-only", "--offline", "--resync", *both) == 0
    assert "PREPARED_PART_BOUNDARY=710.250" in capsys.readouterr().out

    # No subtitles for both yet: played, counted at half the file, never one episode's lines.
    found[0] = (None, {"reason": "waiting"}, None)
    assert _run(video, config, "--resync", *both) == 0
    assert launches[1]["PUDGE_ANILIST_PART_BOUNDARY"] == "half"
    assert launches[1]["PUDGE_SUBTITLE_PATH"] == ""


def test_a_video_that_is_still_arriving_is_waited_for(config, video, monkeypatch, capsys) -> None:
    def unreadable(*_a, **_k):
        raise MediaProbeError("moov atom not found")

    monkeypatch.setattr(cli, "find_embedded_japanese_subtitles", unreadable)
    monkeypatch.setattr(cli, "find_local_subtitles", lambda **k: pytest.fail("the video first"))
    assert _run(video, config, "--prepare-only", "--offline") == 4
    assert "PREPARE_STATUS=waiting_video" in capsys.readouterr().out


def test_an_image_track_plays_but_text_is_still_waited_for(config, video, monkeypatch, capsys) -> None:
    track = EmbeddedSubtitle(
        subtitle_id=2, stream_index=4, codec="hdmv_pgs_subtitle", language="jpn", title=""
    )
    monkeypatch.setattr(cli, "find_embedded_japanese_subtitles", lambda *a, **k: [track])
    config.matching.ocr_image_subtitles = False
    assert _run(video, config, "--prepare-only", "--offline") == 4
    out = capsys.readouterr().out
    assert "PREPARED_EMBEDDED_SID=2" in out and "PREPARE_STATUS=waiting_text_subtitles" in out
    launches = _player(monkeypatch)
    assert _run(video, config, "--offline") == 0
    assert launches[0]["PUDGE_SUBTITLE_SID"] == "2"


def test_a_file_that_matched_but_did_not_synchronize_is_offered(
    config, video, tmp_path, monkeypatch, capsys
) -> None:
    found = SubtitleCandidate(
        path=_subtitle(tmp_path), source="jimaku", score=95.0, name="ep.ja.srt", details={"entry_id": 3}
    )
    monkeypatch.setattr(cli, "find_local_subtitles", lambda **k: [found])
    monkeypatch.setattr(cli, "_align_text", lambda *a, **k: (None, None, {"reason": "no_anchors"}))
    monkeypatch.setattr(cli, "_confident_raw_unsynced_candidate", lambda *a, **k: found)
    assert _run(video, config, "--prepare-only", "--offline") == 4
    lines = capsys.readouterr().out.splitlines()
    assert f"PREPARED_RAW_SUBTITLE={found.path}" in lines and "PREPARE_STATUS=couldnt_sync" in lines
    metadata = json.loads(
        next(line for line in lines if line.startswith("PREPARED_SUBTITLE_META=")).partition("=")[2]
    )
    assert metadata["quality"] == {"accepted": False, "reason": "couldnt_sync"}
    assert (metadata["name"], metadata["final_path"], metadata["filename_score"]) == ("ep.ja.srt", "", 95.0)
