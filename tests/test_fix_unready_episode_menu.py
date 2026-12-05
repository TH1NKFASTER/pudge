"""User (screenshot of a "Waiting for preparation" card's menu): "посмотри на серию аниме которая
еще не готова – у нее есть куча кнопок которые для нее не могут работать типа генерации
аудиокниги ... тут есть например episode words".

The menu offered Make audiobook…, Episode words… and Words of all episodes as soon as an
episode file existed, also while it was still downloading or waiting for its Japanese
subtitles. They are offered now once an episode finished downloading and has its subtitles
prepared (or the title does not require Japanese subtitles). Invented data only.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from pudge.web_app import WebAppApi


def _api(tmp_path: Path, items: list, incomplete: tuple[Path, ...] = ()):
    return SimpleNamespace(
        _build_episodes=lambda media_id: list(items),
        _build_incomplete=lambda: incomplete,
        _build_path_within=lambda path, roots: any(Path(path).is_relative_to(root) for root in roots),
    )


def _episode(
    folder: Path, name: str, *, subtitles: bool = False, embedded: bool = False, exists: bool = True
):
    folder.mkdir(parents=True, exist_ok=True)
    video = folder / f"{name}.mkv"
    if exists:
        video.write_bytes(b"video")
    subtitle = None
    if subtitles:
        subtitle = folder / f"{name}.ja.srt"
        subtitle.write_text("1\n00:00:01,000 --> 00:00:02,000\nこんにちは\n", encoding="utf-8")
    return SimpleNamespace(
        video_path=video, subtitle_path=subtitle, embedded_subtitle_id=1 if embedded else None
    )


def test_only_finished_episodes_with_subtitles_count(tmp_path: Path) -> None:
    library, downloading = tmp_path / "library", tmp_path / "incoming"
    waiting = _episode(library, "Show - 09")  # downloaded, Japanese subtitles not found yet
    loading = _episode(downloading, "Show - 10", subtitles=True)  # still downloading
    gone = _episode(library, "Show - 08", subtitles=True, exists=False)
    count = lambda items, required=True: WebAppApi._prepared_episode_count(
        _api(tmp_path, items, (downloading,)), 1, required
    )
    assert count([waiting, loading, gone]) == 0
    assert count([waiting, _episode(library, "Show - 07", subtitles=True)]) == 1
    assert count([_episode(library, "Show - 06", embedded=True)]) == 1  # Japanese track in the file
    # A title that does not require Japanese subtitles: a finished file is enough.
    assert count([waiting, loading], required=False) == 1


def _card(**values):
    return {
        "media_id": 77,
        "title": "Invented Show",
        "episodes": 12,
        "progress": 8,
        "media_status": "RELEASING",
        "site_url": "https://anilist.co/anime/77",
        "local": None,
        **values,
    }


MENU = r"""
showAnimeMenu(77, false, 10, 10);
return [...document.querySelectorAll('#contextMenu button')].map(b => b.dataset.contextAction);
"""
TOOLS = {"anime-audiobook", "episode-words", "episode-words-all"}


def test_the_menu_of_an_unready_episode_has_no_episode_tools(page) -> None:
    unready = page.run(MENU, state={"current": [_card(local_count=1, prepared_count=0)]}).value
    assert not TOOLS & set(unready)
    assert "delete-files" in unready  # the downloaded file can still be deleted
    ready = page.run(MENU, state={"current": [_card(local_count=2, prepared_count=1)]}).value
    assert TOOLS <= set(ready)
