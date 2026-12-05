"""Jiten's bracket ruby (``漢字[かんじ]``) read as kana: one rule for every reader on the Mac.

A bracket reads what is right before it: a kanji run with the digits before it (``１０万[じゅうまん]``),
digits alone (``2[に]``), or one kana (the counter in ``1[いっ]カ[か]月[げつ]``, read by its
bracket; it was left in, ``いっかかげつ`` or a raw ``[か]``). Kana before a kanji run stay
(``お茶[ちゃ]`` is ``おちゃ``).
"""

from __future__ import annotations

import re

RUBY_RE = re.compile(r"(?:[0-9０-９]*[㐀-鿿々〆ヵヶ]+|[0-9０-９]+|[ぁ-ゖァ-ヺ])\[([^\]]*)\]")


def ruby_reading(text: str) -> str:
    """The text with each bracketed part read as its kana (other text as it is)."""
    return RUBY_RE.sub(lambda match: match.group(1), str(text or ""))
