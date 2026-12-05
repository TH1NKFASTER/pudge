"""Words written the same way: "Don't confuse with" on a review card's front (as jpdb and Jiten).

Two due cards can share a spelling (節 as せつ "section" and as ふし "joint"). Their fronts
looked identical, so the second one read as the first again. A card now names the other
words of the review spelled like it, with their reading and first meaning, so it is clear
which one is asked.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Iterable

from .jiten_words import kana

MAX_CONFUSABLES = 3
MEANING_CHARS = 40
_RUBY = re.compile(r"\[[^\]]*\]")


def front_spelling(card: dict[str, Any]) -> str:
    """The word as a card's front shows it (Jiten's bracket readings removed)."""
    text = str(
        card.get("wordTextPlain")
        or _RUBY.sub("", str(card.get("wordText") or ""))
        or card.get("spelling")
        or ""
    )
    return unicodedata.normalize("NFKC", text).strip()


def _reading(card: dict[str, Any]) -> str:
    """The card's kana reading (Jiten's bracket ruby read out, a kana spelling as it is)."""
    rows = [row for row in card.get("readings") or [] if isinstance(row, dict)]
    own = [row for row in rows if row.get("readingIndex") == card.get("readingIndex")]
    values = [card.get("primary_reading"), card.get("reading")]
    values += [row.get("rubyText") or row.get("text") for row in own]
    values += [card.get("wordText")]
    for value in values:
        text = kana(value)
        if text and not re.search(r"[㐀-鿿々]", text):
            return text
    return ""


def _meaning(card: dict[str, Any]) -> str:
    for definition in card.get("definitions") or []:
        if not isinstance(definition, dict):
            continue
        for meaning in definition.get("meanings") or []:
            text = str(meaning or "").strip()
            if text:
                return text if len(text) <= MEANING_CHARS else text[: MEANING_CHARS - 1].rstrip() + "…"
    for meaning in card.get("meanings") or []:
        text = str(meaning.get("text") if isinstance(meaning, dict) else meaning or "").strip()
        if text:
            return text if len(text) <= MEANING_CHARS else text[: MEANING_CHARS - 1].rstrip() + "…"
    return ""


def annotate(cards: list[dict[str, Any]], pool: Iterable[dict[str, Any]] = ()) -> list[dict[str, Any]]:
    """``cards`` with ``pudgeConfusables`` ([{reading, meaning}]) for each one that shares its
    spelling with another word among ``cards`` and ``pool`` (the review's other cards)."""
    by_spelling: dict[str, dict[int, dict[str, Any]]] = {}
    for card in [*cards, *pool]:
        if not isinstance(card, dict):
            continue
        spelling = front_spelling(card)
        try:
            word_id = int(card.get("wordId") or 0)
        except (TypeError, ValueError):
            continue
        if spelling and word_id > 0:
            by_spelling.setdefault(spelling, {}).setdefault(word_id, card)
    out = []
    for card in cards:
        if not isinstance(card, dict):
            out.append(card)
            continue
        words = by_spelling.get(front_spelling(card), {})
        try:
            own = int(card.get("wordId") or 0)
        except (TypeError, ValueError):
            own = 0
        others = []
        for word_id, other in words.items():
            if word_id == own:
                continue
            entry = {"reading": _reading(other), "meaning": _meaning(other)}
            if (entry["reading"] or entry["meaning"]) and entry not in others:
                others.append(entry)
            if len(others) >= MAX_CONFUSABLES:
                break
        out.append({**card, "pudgeConfusables": others} if others else card)
    return out
