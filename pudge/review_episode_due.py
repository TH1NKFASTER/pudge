from __future__ import annotations

import hashlib
import logging
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from .media import TEXT_CODECS, find_embedded_japanese_subtitles, probe_media
from .models import EmbeddedSubtitle
from .subtitle_formats import convert_to_plain_srt, parse_srt
from .i18n import err
from .logging_utils import log_ignored


def resolve_episode_review_subtitle(
    *,
    video_path: Path,
    subtitle_path: Path | None,
    embedded_subtitle_id: int | None,
    cache_dir: Path,
    ffmpeg_path: str = "ffmpeg",
    ffprobe_path: str = "ffprobe",
) -> tuple[Path, dict[str, Any]]:
    """Return a text subtitle file suitable for episode-scoped Jiten parsing.

    Prefer an already prepared external subtitle. If the library row points at
    an embedded Japanese text track (or the row is stale but the MKV contains
    one), extract that exact track to a content-addressed SRT cache. Bitmap
    tracks are intentionally not OCR'd here: the review gate only consumes
    trustworthy text subtitles.
    """
    external = Path(subtitle_path).expanduser() if subtitle_path is not None else None
    if external is not None and external.is_file():
        return external, {"source": "external", "path": str(external)}

    video = Path(video_path).expanduser()
    if not video.is_file():
        raise FileNotFoundError(err("review.episodeVideoMissing", video=video))

    selected: EmbeddedSubtitle | None = None
    # The library's stored mpv sid is already the track Pudge selected for
    # playback. Resolve that ordinal directly first: Netflix/multi-sub releases
    # often contain many tracks, and rescanning every unlabelled subtitle just to
    # rediscover the stored one can make the review gate unnecessarily slow.
    if embedded_subtitle_id is not None:
        try:
            info = probe_media(video, str(ffprobe_path or "ffprobe"))
            streams = [
                row
                for row in (info.get("streams") or [])
                if isinstance(row, dict) and row.get("codec_type") == "subtitle"
            ]
            sid = int(embedded_subtitle_id)
            if 1 <= sid <= len(streams):
                row = streams[sid - 1]
                codec = str(row.get("codec_name") or "").casefold()
                if codec in TEXT_CODECS:
                    tags = row.get("tags") if isinstance(row.get("tags"), dict) else {}
                    selected = EmbeddedSubtitle(
                        stream_index=int(row["index"]),
                        subtitle_id=sid,
                        codec=codec,
                        language=str(tags.get("language") or ""),
                        title=str(tags.get("title") or ""),
                        score=1000.0,
                    )
        except Exception as exc:  # noqa: BLE001 - fall back to a full subtitle scan
            logging.getLogger(__name__).info(
                "FALLBACK step=review_gate.episode_due.stored_sid video=%r sid=%s error=%r",
                str(video),
                embedded_subtitle_id,
                exc,
            )
            selected = None

    if selected is None:
        candidates = [
            candidate
            for candidate in find_embedded_japanese_subtitles(
                video, str(ffprobe_path or "ffprobe"), str(ffmpeg_path or "ffmpeg")
            )
            if candidate.codec in TEXT_CODECS
        ]
        if not candidates:
            if embedded_subtitle_id is not None:
                raise ValueError(err("review.embeddedNoText"))
            raise FileNotFoundError(err("review.noPreparedSubtitles"))
        selected = next(
            (item for item in candidates if item.subtitle_id == embedded_subtitle_id),
            candidates[0],
        )
    stat = video.stat()
    digest = hashlib.sha256(
        (
            f"review-gate-embedded-v1:{video.resolve()}:{stat.st_size}:{stat.st_mtime_ns}:"
            f"{selected.stream_index}:{selected.subtitle_id}:{selected.codec}"
        ).encode("utf-8")
    ).hexdigest()[:24]
    output_dir = Path(cache_dir).expanduser() / "review_gate" / "embedded"
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / f"{digest}.srt"
    if output.is_file() and output.stat().st_size > 0:
        return output, {
            "source": "embedded",
            "cached": True,
            "path": str(output),
            "stream_index": selected.stream_index,
            "subtitle_id": selected.subtitle_id,
            "codec": selected.codec,
        }

    handle = tempfile.NamedTemporaryFile(prefix=f".{digest}.", suffix=".srt", dir=output_dir, delete=False)
    temporary = Path(handle.name)
    handle.close()
    try:
        completed = subprocess.run(
            [
                str(ffmpeg_path or "ffmpeg"),
                "-y",
                "-v",
                "error",
                "-nostdin",
                "-i",
                str(video),
                "-map",
                f"0:{selected.stream_index}",
                "-c:s",
                "srt",
                str(temporary),
            ],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if completed.returncode != 0 or not temporary.is_file() or temporary.stat().st_size <= 0:
            detail = str(completed.stderr or completed.stdout or "").strip()[-800:]
            raise ValueError(
                err("review.embeddedExtractFailed", error=detail)
                if detail
                else err("review.embeddedExtractFailedPlain")
            )
        temporary.replace(output)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(err("review.embeddedExtractFailed", error=exc)) from exc
    finally:
        temporary.unlink(missing_ok=True)

    return output, {
        "source": "embedded",
        "cached": False,
        "path": str(output),
        "stream_index": selected.stream_index,
        "subtitle_id": selected.subtitle_id,
        "codec": selected.codec,
    }


def _pair(item: dict[str, Any]) -> tuple[int, int] | None:
    try:
        word_id = int(item.get("wordId"))
        reading_index = int(item.get("readingIndex"))
    except (TypeError, ValueError):
        return None
    if word_id <= 0 or reading_index < 0:
        return None
    return word_id, reading_index


def _is_due(state: dict[str, Any]) -> bool:
    normalized = str(state.get("normalizedState") or "").strip().casefold()
    if normalized == "due":
        return True
    states = state.get("states") or state.get("knownState") or []
    return any(str(value or "").strip().casefold() == "due" for value in states if value is not None)


def _definitions(item: dict[str, Any]) -> list[dict[str, Any]]:
    chunks = item.get("meaningsChunks") or item.get("meanings") or []
    if not isinstance(chunks, list):
        return []
    pos = item.get("partsOfSpeech") or []
    if not isinstance(pos, list):
        pos = []
    rows: list[dict[str, Any]] = []
    for index, chunk in enumerate(chunks):
        meanings = chunk if isinstance(chunk, list) else [chunk]
        cleaned = [str(value).strip() for value in meanings if str(value or "").strip()]
        if cleaned:
            rows.append({"index": index, "meanings": cleaned, "partsOfSpeech": list(pos)})
    return rows


_KANJI_RUN = re.compile(r"([\u3400-\u9fff々〆]+)")


def _hiragana(text: str) -> str:
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in text)


_RUBY_PART = re.compile(r"[\u3400-\u9fff々〆ヵヶ0-9０-９]+\[([^\[\]]*)\]")


def _ruby_kana(reading: str) -> str:
    """The kana of a bracket-ruby reading (促[うなが]す -> うながす); plain kana as it is."""
    return _RUBY_PART.sub(lambda match: match.group(1), reading).replace(" ", "")


def _bracket_ruby(spelling: str, reading: str) -> str:
    """Jiten bracket ruby (選[えら]ぶ, 取[と]り扱[あつか]う) of a spelling and its kana reading.

    Each kanji run gets its part of the reading; when spelling and reading cannot be
    aligned, the plain spelling (kanji without furigana) is returned. Jiten can send the
    reading already as bracket ruby (促[うなが]す): it is the ruby as it is, never wrapped
    a second time (that showed 促[うなが above 促 ]す).
    """
    if "[" in reading:
        return reading
    if not spelling or not reading or not _KANJI_RUN.search(spelling):
        return spelling or reading
    parts = [part for part in _KANJI_RUN.split(spelling) if part]
    pattern = "".join("(.+?)" if _KANJI_RUN.fullmatch(part) else re.escape(_hiragana(part)) for part in parts)
    match = re.fullmatch(pattern, _hiragana(reading))
    if not match:
        return spelling
    out, group = [], 0
    for part in parts:
        if _KANJI_RUN.fullmatch(part):
            group += 1
            low, high = match.span(group)
            out.append(f"{part}[{reading[low:high]}]")
        else:
            out.append(part)
    return "".join(out)


def _media_image_url(media: dict[str, Any] | None) -> str:
    if not isinstance(media, dict):
        return ""
    image = media.get("image")
    if not isinstance(image, dict):
        return ""
    return str(image.get("url") or "").strip()


def build_episode_due_review_cards(
    service: Any,
    subtitle_path: Path,
    cache_dir: Path,
) -> dict[str, Any]:
    """Return currently-due Jiten cards occurring in exactly one subtitle file.

    The subtitle corpus defines membership; Jiten live state defines whether each
    word is currently due. The first subtitle cue containing a card becomes its
    local context sentence. No new Jiten cards are created.
    """
    cue_rows, digest, conversion = _episode_cue_rows(subtitle_path, cache_dir)
    if not cue_rows:
        return {"cards": [], "episode_pairs": 0, "due_pairs": 0, "conversion": conversion}
    return _build_cue_due_review_cards(service, cue_rows, digest, conversion)


def _episode_cue_rows(subtitle_path: Path, cache_dir: Path) -> tuple[list, str, dict[str, Any]]:
    """Non-empty subtitle lines (start, end, text) and the parse-cache digest of the file."""
    subtitle = Path(subtitle_path).expanduser()
    if not subtitle.is_file():
        raise FileNotFoundError(err("review.subtitleMissing", subtitle=subtitle))

    plain_path, conversion = convert_to_plain_srt(
        subtitle,
        Path(cache_dir).expanduser() / "review_gate",
    )
    if plain_path.suffix.casefold() != ".srt":
        raise ValueError(err("review.srtConversionFailed"))
    cues = parse_srt(plain_path)
    cue_rows = [
        (float(start), float(end), " ".join(str(text or "").split()).strip())
        for start, end, text in cues
        if " ".join(str(text or "").split()).strip()
    ]
    stat = plain_path.stat()
    digest = hashlib.sha256(
        (f"review-gate-episode-v1:{plain_path.resolve()}:{stat.st_size}:{stat.st_mtime_ns}").encode("utf-8")
    ).hexdigest()
    return cue_rows, digest, conversion


def episode_cue_words(service: Any, subtitle_path: Path, cache_dir: Path) -> list[list[Any]]:
    """Statistics: each subtitle line as [start, end, [[wordId, readingIndex], ...]].

    Shares the review gate's parse of the same file (one Jiten parse per episode,
    background priority)."""
    cue_rows, digest, _conversion = _episode_cue_rows(subtitle_path, cache_dir)
    if not cue_rows:
        return []
    parsed = service.jiten_preparse("\n".join(row[2] for row in cue_rows), digest=digest, interactive=False)
    token_rows = parsed.get("tokens") if isinstance(parsed, dict) else None
    if not isinstance(token_rows, list) or len(token_rows) != len(cue_rows):
        raise ValueError(err("review.jitenParseIncomplete"))
    result: list[list[Any]] = []
    for (start, end, _text), tokens in zip(cue_rows, token_rows):
        pairs = [p for p in (_pair(t) for t in tokens or [] if isinstance(t, dict)) if p is not None]
        result.append([round(start, 3), round(end, 3), [list(pair) for pair in pairs]])
    return result


def build_text_due_review_cards(service: Any, text: str, revision: str) -> dict[str, Any]:
    rows = [
        (float(i), float(i + 1), line.strip()) for i, line in enumerate(text.splitlines()) if line.strip()
    ]
    return _build_cue_due_review_cards(service, rows, revision, {})


def _build_cue_due_review_cards(
    service: Any, cue_rows: list, digest: str, conversion: dict
) -> dict[str, Any]:
    parsed = service.jiten_preparse("\n".join(row[2] for row in cue_rows), digest=digest)
    token_rows = parsed.get("tokens") if isinstance(parsed, dict) else None
    vocabulary = parsed.get("vocabulary") if isinstance(parsed, dict) else None
    if (
        not isinstance(token_rows, list)
        or len(token_rows) != len(cue_rows)
        or not isinstance(vocabulary, list)
    ):
        raise ValueError(err("review.jitenParseIncomplete"))

    context: dict[tuple[int, int], dict[str, Any]] = {}
    order: list[tuple[int, int]] = []
    occurrences: dict[tuple[int, int], int] = {}
    for index, tokens in enumerate(token_rows):
        if index >= len(cue_rows) or not isinstance(tokens, list):
            continue
        start, end, sentence = cue_rows[index]
        for token in tokens:
            if not isinstance(token, dict):
                continue
            pair = _pair(token)
            if pair is None:
                continue
            occurrences[pair] = occurrences.get(pair, 0) + 1
            if pair not in context:
                context[pair] = {
                    "sentence": sentence,
                    "start": start,
                    "end": end,
                }
                order.append(pair)

    if not order:
        return {"cards": [], "episode_pairs": 0, "due_pairs": 0, "conversion": conversion}

    vocab_by_pair: dict[tuple[int, int], dict[str, Any]] = {}
    for item in vocabulary:
        if not isinstance(item, dict):
            continue
        pair = _pair(item)
        if pair is not None:
            vocab_by_pair[pair] = item

    live_by_pair: dict[tuple[int, int], dict[str, Any]] = {}
    for offset in range(0, len(order), 400):
        chunk = order[offset : offset + 400]
        for state in service.jiten_live_states(chunk, force=True):
            if not isinstance(state, dict):
                continue
            pair = _pair(state)
            if pair is not None:
                if state.get("stale") or state.get("knowledgeStatus") == "stale_live_state_cache":
                    raise ValueError(err("review.jitenStatesStale"))
                live_by_pair[pair] = state

    missing = set(order) - set(live_by_pair)
    if missing:
        raise ValueError(err("review.jitenStatesIncomplete"))
    unknown_words = [
        dict(vocab_by_pair.get(pair, {}), wordId=pair[0], readingIndex=pair[1])
        for pair in order
        if str(live_by_pair[pair].get("normalizedState") or "").casefold()
        in {"new", "not_in_deck", "unknown"}
        or "new" in (live_by_pair[pair].get("states") or [])
    ]
    due_pairs = [pair for pair in order if _is_due(live_by_pair.get(pair, {}))]
    media_by_pair: dict[tuple[int, int], dict[str, Any]] = {}
    if due_pairs and hasattr(service, "jiten_card_media"):
        try:
            media_by_pair = service.jiten_card_media(due_pairs)
        except Exception:
            # Card media is cosmetic. Never make the review gate fail because a
            # signed image URL could not be fetched.
            log_ignored()
            media_by_pair = {}

    cards: list[dict[str, Any]] = []
    for word_id, reading_index in due_pairs:
        pair = (word_id, reading_index)
        item = vocab_by_pair.get(pair, {})
        ctx = context[pair]
        spelling = str(item.get("spelling") or "").strip()
        ruby_reading = str(item.get("reading") or "").strip()
        reading = _ruby_kana(ruby_reading)
        word_text = spelling or reading or f"#{word_id}"
        card: dict[str, Any] = {
            "wordId": word_id,
            "readingIndex": reading_index,
            "wordText": word_text,
            "wordTextPlain": word_text,
            "reading": reading,
            "readings": (
                [
                    {
                        "text": reading,
                        "rubyText": _bracket_ruby(spelling, ruby_reading) if spelling else reading,
                        "readingIndex": reading_index,
                        "formType": 0,
                    }
                ]
                if reading
                else []
            ),
            "definitions": _definitions(item),
            "partsOfSpeech": list(item.get("partsOfSpeech") or []),
            "pitchAccents": list(item.get("pitchAccents") or []),
            "frequencyRank": int(item.get("frequencyRank") or 0),
            "pudgeCardKey": f"{word_id}:{reading_index}",
            "pudgePreviouslyReviewed": True,
            "pudgeProvider": "jiten",
            "pudgeContextSentence": str(ctx["sentence"]),
            "pudgeContextStart": float(ctx["start"]),
            "pudgeContextEnd": float(ctx["end"]),
            "pudgeEpisodeOccurrences": int(occurrences.get(pair, 1)),
        }
        image_url = _media_image_url(media_by_pair.get(pair))
        if image_url:
            card["pudgeContextImage"] = image_url
        cards.append(card)

    return {
        "cards": cards,
        "unknown_words": unknown_words,
        "episode_pairs": len(order),
        "due_pairs": len(due_pairs),
        "conversion": conversion,
    }
