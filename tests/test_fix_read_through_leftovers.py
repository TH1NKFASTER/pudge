"""Small faults found by reading the rest of the code: a check started twice, a cache file nobody
could read, a small tsu that doubled the word after it, an error without its reason in the log."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from pudge import logging_utils
from pudge.config import LLMConfig
from pudge.global_search import _kana_to_romaji
from pudge.llm import OllamaClient


def test_every_opening_of_settings_goes_on_with_one_chain_of_mokuro_checks(page) -> None:
    result = page.run(
        r"""
        setPage('settings'); await __tick(20);
        for (let i = 0; i < 4; i++) await PudgeMedia.refreshMangaOcrStatus();
        const before = window.CHECKS;
        await __tick(6100);
        const during = window.CHECKS - before;
        window.RUNNING = false;
        await __tick(3000);
        const done = window.CHECKS;
        await __tick(6000);
        return {during, after: window.CHECKS - done};
        """,
        before=r"""
        window.CHECKS = 0; window.RUNNING = true;
        __api.manga_ocr_status = async () => {
          window.CHECKS += 1;
          return {backend: 'mokuro', state: window.RUNNING ? 'installing_package' : 'ready', running: window.RUNNING};
        };
        """,
    )
    assert result.value == {"during": 5, "after": 0}  # one every 1.2 s, not one per opening


def test_only_the_tab_of_the_settings_is_marked_as_chosen(page) -> None:
    result = page.run(
        r"""
        setPage('settings'); await __tick(100);
        await __click('.settings-categories [data-settings-category="advanced"]'); await __tick(10);
        const marked = [...document.querySelectorAll('#settingsContent [aria-selected="true"]')];
        return {
          tabs: marked.map(node => node.dataset.settingsCategory),
          blocks: marked.filter(node => node.matches('.setting-block')).length,
          active: document.querySelectorAll('.setting-block.active').length,
        };
        """
    )
    assert result.value == {"tabs": ["advanced"], "blocks": 0, "active": 0}


REGIONS = [
    {
        "name": "after_opening",
        "japanese": [{"index": 0, "start": 200.0, "end": 202.0, "text": "日本語 1"}],
        "english": [{"index": 0, "start": 194.5, "end": 196.5, "text": "English 1"}],
    }
]


def _anchors(client: OllamaClient, _tmp_path: Path) -> dict:
    return client.match_subtitle_anchor_regions(REGIONS)


def _semantics(client: OllamaClient, tmp_path: Path) -> dict:
    lines = {"ja.srt": ("こんにちは", "元気ですか"), "en.srt": ("Hello", "How are you?")}
    for name, (first, second) in lines.items():
        if not (tmp_path / name).is_file():
            (tmp_path / name).write_text(
                f"1\n00:00:01,000 --> 00:00:02,000\n{first}\n\n2\n00:00:05,000 --> 00:00:06,000\n{second}\n",
                encoding="utf-8",
            )
    return client.compare_subtitle_semantics(tmp_path / "ja.srt", tmp_path / "en.srt")


ANSWERS = {
    "llm-anchor-alignment": {
        "regions": [
            {"name": "after_opening", "matches": [{"japanese": [0], "english": [0], "confidence": 0.95}]}
        ]
    },
    "llm-semantic": {
        "same_episode": False,
        "usable_for_timing": False,
        "similarity": 0.1,
        "matched_samples": 0,
        "total_samples": 2,
        "sample_scores": [0.1, 0.1],
        "reason": "mismatch",
    },
}


@pytest.mark.parametrize("ask,folder", [(_anchors, "llm-anchor-alignment"), (_semantics, "llm-semantic")])
@pytest.mark.parametrize("damage", ['{"cached_at": 17', '{"cached_at": "?", "result": {}}'])
def test_a_cached_answer_that_cannot_be_read_is_asked_once_more(
    tmp_path, monkeypatch, ask, folder, damage
) -> None:
    config = LLMConfig(
        enabled=True,
        model="test-model",
        embedded_reference_sample_count=2,
        embedded_reference_phrases_per_sample=1,
    )
    client = OllamaClient(config, tmp_path / "cache")
    asked: list[int] = []

    def answer(_system: str, _user: str) -> dict:
        asked.append(1)
        return json.loads(json.dumps(ANSWERS[folder]))

    monkeypatch.setattr(client, "_json_chat", answer)
    try:
        ask(client, tmp_path)
        [cached] = (tmp_path / "cache" / folder).glob("*.json")
        ask(client, tmp_path)
        assert len(asked) == 1
        cached.write_text(damage, encoding="utf-8")  # cut short by a full disk, edited by hand
        ask(client, tmp_path)
        assert len(asked) == 2
        ask(client, tmp_path)  # written again: it was asked at every comparison from then on
        assert len(asked) == 2
    finally:
        client.close()


@pytest.mark.parametrize(
    "kana,romaji",
    [("あっ！かわいい", "akawaii"), ("がっこう", "gakkou"), ("えっ 本当", "e本当"), ("マッチ", "matchi")],
)
def test_a_small_tsu_doubles_only_the_kana_right_after_it(kana, romaji) -> None:
    assert _kana_to_romaji(kana) == romaji


def test_a_manga_volume_linked_to_anilist_can_be_unlinked_in_its_window(page, tmp_path) -> None:
    """The backend answered with a database row, which cannot be sent to the page: the window
    took every volume for one without a link and offered no Unlink."""
    from test_web_app import make_api

    api = make_api(tmp_path)
    with api.manager.db.connect() as conn:
        for title, linked in (("Linked", 30013), ("Free", None)):
            conn.execute(
                "INSERT INTO manga_books(path,title,page_count,anilist_id,created_at,updated_at) "
                "VALUES(?,?,3,?,1,1)",
                (str(tmp_path / f"{title}.cbz"), title, linked),
            )
        ids = [int(row[0]) for row in conn.execute("SELECT id FROM manga_books ORDER BY id")]
    answers = json.dumps({str(book): api.media_identity_current("manga", book) for book in ids})
    result = page.run(
        f"""
        const out = [];
        for (const id of {ids}) {{
          void showMediaIdentity('manga', id, 'Volume'); await __tick(50);
          out.push(__visible('#mediaIdentityUnlink'));
        }}
        return out;
        """,
        api={"media_identity_search": []},
        before=f"const answers = {answers}; __api.media_identity_current = async (kind, id) => answers[id];",
    )
    assert result.value == [True, False]


def test_the_window_process_sends_the_error_of_an_exception_with_its_line() -> None:
    sent: list[str] = []
    logger = logging.getLogger("pudge")
    forwarded = logging_utils.ForwardedLog(sent.append)
    logger.addHandler(forwarded)
    try:
        try:
            raise OSError("no window\nserver")
        except OSError:
            logger.exception("FAIL step=window.show")
    finally:
        logger.removeHandler(forwarded)
    assert sent == ["FAIL step=window.show error=OSError: no window server"]
