"""The window's state carries what the page reads.

On a library of 172 planned titles it was 2.8 MB of JSON per refresh, 2.2 MB of it read by
nothing: the details of the last 80 subtitle choices (1.9 MB), a second, uncut copy of every
relation tree and the relations of each related title. Every change of the library built it,
wrote it, sent it to the page and kept it in memory. Invented data only.
"""

from __future__ import annotations

import json
from pathlib import Path

from pudge.manager_models import LibraryAnime
from test_fix_home_movie_download import _api


def _related(media_id: int, kind: str, relations=()) -> dict:
    return {
        "media_id": media_id,
        "relation_type": kind,
        "title": f"Related {media_id}",
        "format": "TV",
        "season_year": 2000 + media_id,
        "relations": list(relations),
    }


def test_subtitle_history_stays_out_of_it(tmp_path: Path) -> None:
    api = _api(tmp_path)
    for number in range(1, 30):
        api.manager.db.record_subtitle_history(
            video_path=tmp_path / f"Show - {number:02d}.mkv",
            media_id=None,
            episode=number,
            source="jimaku",
            candidate_name="a.srt",
            candidate_path="",
            score=80.0,
            status="selected",
            details={"candidates": ["x" * 20000]},
        )
    state = api.get_state()
    assert not {"subtitle_history", "release_upgrades", "playlists", "integrity_last_run"} & set(state)
    assert len(json.dumps(state, default=str)) < 60_000


def test_a_planning_card_has_its_relations_once(tmp_path: Path) -> None:
    api = _api(tmp_path)
    second = _related(3, "PREQUEL", [_related(4, "PREQUEL")])
    api.manager.db.upsert_anime(
        LibraryAnime(
            media_id=9,
            title="Invented",
            status="PLANNING",
            episodes=12,
            format="TV",
            relations=[_related(5, "PREQUEL", [second]), _related(12, "SEQUEL"), _related(13, "SEQUEL")],
        )
    )
    (card,) = api.get_state()["planned"]
    relations = card["relations"]
    assert [[item["media_id"] for item in level] for level in relations["prequel_levels"]] == [[3], [5]]
    assert [[item["media_id"] for item in level] for level in relations["sequel_levels"]] == [[12, 13], []]
    assert set(relations) == {"current", "prequel_levels", "sequel_levels", "order_mode"}
    assert "relations" not in relations["prequel_levels"][1][0]
