"""iPhone/iPad audiobooks have one button, Download (Swift; runs only in Xcode on the Mac).

A book the Mac had not prepared yet (a lazy catalog) showed "Prepare on the Mac to download"
first; once it was ready it had to be found in the library again, opened and downloaded there.
Now it opens as every other book and has the same Download: the Mac prepares it, then the
download begins by itself, also when Pudge was left or closed meanwhile (WantedBooks in
PudgeCore, tested by its own XCTest). The Mac's side of it is tested in
test_fix_iphone_lazy_catalog.py."""

from __future__ import annotations

import re

from source_policy import source

LIBRARY = "ios/Pudge/UI/LibraryScreen.swift"
MODEL = "ios/Pudge/App/PudgeModel.swift"
READ = "ios/Pudge/UI/ReadScreen.swift"


def _between(path: str, start: str, end: str) -> str:
    text = source(path)
    begin = text.index(start)
    return text[begin : text.index(end, begin)]


def test_no_audiobook_screen_offers_to_prepare() -> None:
    for path in (LIBRARY, READ):
        texts = re.findall(r'"([^"\\]*(?:\\.[^"\\]*)*)"', source(path))
        assert [text for text in texts if "prepare" in text.lower()] == [], path


def test_a_book_only_on_the_mac_opens_and_downloads_as_every_other_one() -> None:
    card = _between(LIBRARY, "struct PendingBookCard: View", "struct PendingBookScreen: View")
    assert "open: open) {" in card and "Button { model.download(item) } label: {" in card
    page = _between(LIBRARY, "struct PendingBookScreen: View", "struct BookDownloadLabel: View")
    assert "Button { model.download(item) } label: { BookDownloadLabel() }" in page
    assert "BookScreen(model: model, book: book)" in page  # its own page once it is prepared
    # Not an older edition of it that is still on the device.
    assert "guard !model.pendingBooks.contains(where: { $0.assetId == item.assetId }) else" in page
    # Asked for: what it waits for, and a way to take it back.
    for place in (card, page):
        assert "model.waitingText(item)" in place and "model.cancelDownload(item)" in place
    # The reader's Listen offers the same for a volume's audiobook.
    assert 'Button("Download the audiobook") { media.app.download(item) }' in source(READ)


def test_the_download_begins_by_itself_once_the_mac_is_ready() -> None:
    prepare = _between(MODEL, "private func prepareWanted(", "/// Statistics: time read and watched here")
    assert "if wantedBooks.take(item.assetId) { download(manifest) }" in prepare
    # The Mac away or Pudge suspended is no failure: the wish stays.
    failure = prepare[prepare.index("} catch {") :]
    assert failure.index("guard MacFailure.unreachable(error) else {") < failure.index("wantedBooks.forget(")
    # Closed meanwhile: the wishes are kept, and every catalog goes on with them.
    model = source(MODEL)
    assert 'UserDefaults.standard.set(wantedBooks.assets, forKey: "pudge.wantedBooks")' in model
    refresh = _between(MODEL, "private func refreshOnce() async {", "private func noteSkipped(")
    assert refresh.index(
        "reloadLocal()\n            bringWantedBooks(prepared: catalog.items)"
    ) > refresh.index("wantedBooks.keep(listed: ")
    # A catalog asked for before the book was ready does not list it as waiting again.
    assert refresh.index("justPrepared = []") < refresh.index("connection.dataIfChanged(route")
    assert "!justPrepared.contains(item.assetId) &&" in refresh


def test_the_main_button_is_right_under_the_title() -> None:
    page = _between(LIBRARY, "struct BookScreen: View", "struct NovelFinishOffer: View")
    top = page[page.index("Text(book.title)") : page.index('LabeledContent("Duration"')]
    assert "mainAction" in top
    action = page[page.index("private var mainAction: some View {") :]
    assert "model.continueListening(book)" in action and "ProgressView(value: Double(receivedBytes)" in action
    assert "BookDownloadLabel(retry: failedTransfer != nil)" in action
