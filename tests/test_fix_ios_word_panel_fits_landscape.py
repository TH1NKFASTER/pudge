"""iPhone in landscape: the word card in the player showed the word and its state only.

An empty band sat above the word (the grouped list's top margin, and a header row holding
only the two buttons), the word was large-title size and the compact panel was 55% of the
height: the meanings and the grades were below its edge. Now the buttons sit beside the grip,
the list starts right under it, the word is title size in landscape and the compact corner
card is 70% of the height. Source guards: the Swift runs only in Xcode on the Mac.
"""

from __future__ import annotations

import re

from source_policy import source

STUDY = "ios/Pudge/UI/StudyViews.swift"


def _flat(start: str, end: str) -> str:
    text = source(STUDY)
    at = text.index(start)
    return re.sub(r"\s+", " ", text[at : text.index(end, at)])


def test_the_word_card_starts_right_under_the_panel_top() -> None:
    card = _flat("struct WordDetailView: View {", "\n    private func load(")
    assert "@Environment(\\.verticalSizeClass) private var verticalSize" in card
    assert ".font(JapaneseType.font(verticalSize == .compact ? .title : .largeTitle, bold: true))" in card
    assert ".contentMargins(.top, 4, for: .scrollContent)" in card


def test_without_a_title_the_buttons_sit_beside_the_grip() -> None:
    header = _flat("private var header: some View {", "/// Up: large; down: compact")
    assert (
        "if title.isEmpty { // No title (the word card): the buttons beside the grip, one short row. "
        "ZStack(alignment: .top) { grip HStack(spacing: 4) { Spacer(minLength: 8); buttons }"
    ) in header
    assert "Text(title).font(.headline).lineLimit(1) Spacer(minLength: 8) buttons" in header
    assert header.count("withAnimation(PanelMotion.spring) { expanded.toggle() }") == 1
    assert header.count("Button { onClose() }") == 1


def test_the_compact_panel_is_taller_in_landscape() -> None:
    panel = _flat("struct BottomPanel<Content: View>: View {", "private var header: some View")
    assert "space.height < 500 ? space.height * 0.7 : .infinity" in panel
