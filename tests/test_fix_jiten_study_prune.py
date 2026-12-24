"""Pruning old Jiten study texts (independent review follow-up).

It deleted jpdb chapter parses (their account-scoped keys are no chapter hash) and, past 50k rows, the
bubbles of manga volumes still in the library. Now only Jiten one-off study texts are pruned.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path


from pudge.config import AppConfig
from pudge.light_novels import LightNovelService

KEY = "jiten-test-key"


def _config(tmp_path: Path) -> AppConfig:
    config = AppConfig()
    config.library.root_dir = tmp_path / "library"
    config.library.database_path = tmp_path / "db.sqlite3"
    config.paths.cache_dir = tmp_path / "cache"
    config.library.root_dir.mkdir(parents=True, exist_ok=True)
    config.paths.cache_dir.mkdir(parents=True, exist_ok=True)
    return config


def _service(tmp_path: Path) -> LightNovelService:
    service = LightNovelService(_config(tmp_path))
    service.save_settings({"jiten_api_key": KEY, "parse_ahead": "current"})
    return service


def _join(prefix: str) -> None:
    for thread in threading.enumerate():
        if thread.name.startswith(prefix):
            thread.join(timeout=10)


def _account() -> str:
    from pudge.review_providers import credential_account_key

    return credential_account_key("jiten", KEY)


def test_pruning_keeps_the_chapters_and_the_manga_bubbles_of_the_library(tmp_path):
    from pudge.light_novels import JPDB_PARSER_SCHEMA
    from pudge.review_providers import credential_account_key

    service = LightNovelService(_config(tmp_path))
    service.save_settings({"jpdb_api_token": "jpdb-test-token"})
    chapter_key = service._parse_cache_key(
        "chapter-1", ("jpdb", credential_account_key("jpdb", "jpdb-test-token"))
    )
    old = time.time() - 400 * 86400
    bubble = "吾輩は猫である。"
    bubble_key = hashlib.sha256(("study-v1\0" + bubble).encode("utf-8")).hexdigest()
    with service._connection() as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS manga_ocr_cache(book_id INTEGER,page_index INTEGER,region_key TEXT,"
            "text TEXT,updated_at REAL)"
        )
        conn.execute("INSERT INTO manga_ocr_cache VALUES(1,0,'r1',?,0)", (bubble,))
        book = conn.execute(
            "INSERT INTO ln_books(title,file_path,file_type,created_at,updated_at) VALUES('本','/b.epub','epub',0,0)"
        ).lastrowid
        conn.execute(
            "INSERT INTO ln_chapters(book_id,chapter_index,title,text,text_hash) VALUES(?,0,'一','文','chapter-1')",
            (book,),
        )
        rows = [
            (chapter_key, JPDB_PARSER_SCHEMA, old),  # a jpdb parse of a chapter in the library
            ("jpdb-gone", JPDB_PARSER_SCHEMA, old),  # of a book that is no longer there
            (bubble_key, "jiten-v1", old),  # a bubble of a volume still in the library
            ("one-off-old", "jiten-v1", old),  # a VN line nobody needs any more
            ("batch-old", "jiten-batch-v1", old),  # a batch left by an unfinished chapter
            ("recent-a", "jiten-v1", time.time() - 2),
            ("recent-b", "jiten-v1", time.time() - 1),
        ]
        for key, schema, used in rows:
            conn.execute(
                "INSERT INTO ln_parse_cache(text_hash,parsed_json,parser_schema,created_at,used_at) VALUES(?,?,?,?,?)",
                (key, json.dumps({}), schema, used, used),
            )
    service.STUDY_PARSE_KEEP_ROWS = 1  # a "large library": the cap is far below what is kept
    assert service.prune_study_parses() == 4
    with service._connection() as conn:
        left = {row[0] for row in conn.execute("SELECT text_hash FROM ln_parse_cache")}
    assert left == {chapter_key, bubble_key, "recent-b"}


def test_jpdb_parses_without_an_account_in_settings_stay_a_year(tmp_path):
    from pudge.light_novels import JPDB_PARSER_SCHEMA

    service = LightNovelService(_config(tmp_path))
    with service._connection() as conn:
        for key, days in (("half-a-year", 180), ("long-ago", 400)):
            used = time.time() - days * 86400
            conn.execute(
                "INSERT INTO ln_parse_cache(text_hash,parsed_json,parser_schema,created_at,used_at) VALUES(?,?,?,?,?)",
                (key, "{}", JPDB_PARSER_SCHEMA, used, used),
            )
    assert service.prune_study_parses() == 1
    with service._connection() as conn:
        assert [row[0] for row in conn.execute("SELECT text_hash FROM ln_parse_cache")] == ["half-a-year"]


def test_the_settings_are_read_before_the_library_is_held(tmp_path, monkeypatch):
    # settings() opens a connection of its own: a chapter opened at that moment, the pruning and its
    # settings waited 30 s for each other (outside WAL), and what the chapter had to write was lost.
    service = _service(tmp_path)
    settings, held = service.settings, []

    def read():
        held.append(service._active_database_connections)
        return settings()

    monkeypatch.setattr(service, "settings", read)
    service.prune_study_parses()
    assert held and set(held) == {0}
