"""Audiobook downloads take the way past the router too, and iOS has them whenever Pudge does not.

Left a second or two after Download, a book of 230 MB went on over the router for a quarter of an
hour. Now Pudge goes on past the router beside iOS for as long as iOS lets it run (about 25 s).

policy: the app is Swift, built and run only in Xcode on the Mac. PudgeCore's AudiobookDownloadTests
run the choice of what iOS goes on from; the Mac's side is tests/test_fix_iphone_direct_link.py.
"""

from __future__ import annotations

import re

from source_policy import source

TRANSFERS = "ios/Pudge/Features/Transfers/TransferManager.swift"
DIRECT = "ios/Pudge/Features/Transfers/DirectAudio.swift"
MEDIA = "ios/Pudge/Features/Media/MediaModel.swift"
MODEL = "ios/Pudge/App/PudgeModel.swift"


def _swift(relative: str, start: str, end: str) -> str:
    text = source(relative)
    at = text.index(start)
    return re.sub(r"\s+", " ", text[at : text.index(end, at + len(start))])


def test_ios_goes_on_with_the_files_when_pudge_leaves_the_front() -> None:
    left = _swift(MEDIA, "private func leftFront()", "private func cameToFront()")
    assert "app.directAudio?.leftFront()" in left
    # In that moment, not in a Task: what iOS is given later it starts when it likes.
    away = _swift(DIRECT, "func leftFront()", "func cameToFront()")
    assert "stay() manager.giveBack(taken)" in away and "Task" not in away
    # What Pudge writes goes on beside it, until iOS ends its time.
    assert "stop()" not in away
    stay = _swift(DIRECT, "private func stay()", "private func watch()")
    assert "media.backgroundTime(" in stay and "media.endBackgroundTime(background)" in stay
    assert stay.index("self.stop()") < stay.index("await self.last?.value") < stay.index("endBackgroundTime")
    assert "UIApplication.shared.backgroundTimeRemaining >" in source(DIRECT)
    # Marked before the first await: a file taken a moment later would be nobody's.
    assert "manager.take(ids) await manager.drop(ids)" in _swift(
        DIRECT, "private func bring(", "private func giveBack()"
    )
    ended = _swift(TRANSFERS, "didCompleteWithError error: Error?", "didWriteData bytesWritten")
    assert "if own || taken || written {" in ended
    assert "if own, !taken, let record = waiting(id) { goOn(record) }" in ended
    # Given up by iOS for a passing reason (its download service went away): it gets the file again.
    assert "if TransferRetry.isTransient(error), stateLock.withLock({ again[id, default: 0] += 1;" in ended
    assert ended.index("TransferRetry.isTransient(error)") < ended.rindex("goOn(record)")


def test_a_file_both_bring_is_put_together_by_one_of_them() -> None:
    # iOS is done first: laid beside what Pudge writes, and taken in when Pudge closes it.
    arrived = _swift(TRANSFERS, "didFinishDownloadingTo location: URL", "// MARK: The files")
    assert arrived.index("fileLock.withLock") < arrived.index('record.status != "complete" else { return }')
    assert (
        arrived.index("BackgroundCarry.keep(location, rest,")
        < arrived.index("if stateLock.withLock({ writing == id }) { return }")
        < arrived.index("try takeIn(&record)")
    )
    # Pudge is done first: iOS's task ends.
    done = _swift(TRANSFERS, "func directDone(", "// MARK: iOS's answers")
    assert done.index("fileLock.withLock") < done.index("try accept(&record)") < done.index("task.cancel()")
    for one in ("func open(", "func close("):
        assert "fileLock.withLock" in _swift(TRANSFERS, one, "\n    }")
    # Never on the main thread: it may take a second to check a file.
    bring = _swift(DIRECT, "private func bring(_ client: MacConnection) async", "private struct FileProblem")
    assert "Task.detached(priority: .userInitiated) { [startsOver] in manager.close(" in bring


def test_a_file_pudge_was_bringing_when_it_was_ended_goes_on_with_ios() -> None:
    restore = _swift(TRANSFERS, "func restore()", "func updateConnection(")
    assert "if record.direct == true || self.allHere(record) { cut.append(record) }" in restore
    assert "for record in cut { self.goOn(record) }" in restore


def test_the_direct_way_is_looked_for_in_front_and_just_after_it() -> None:
    begins = _swift(DIRECT, "private var begins: Bool {", "private var lasts: Bool {")
    # Not when iOS started or woke Pudge in the background for a download it finished.
    assert "if lane.inFront { return UIApplication.shared.applicationState != .background }" in begins
    assert "-$0.timeIntervalSinceNow < 60 } == true && lasts" in begins
    assert "guard watching == nil, begins," in _swift(DIRECT, "func look()", "private var begins")
    download = _swift(MODEL, "func download(_ book: AudioManifest)", "func play(_ book: AudioManifest")
    assert "try manager.download(book) directAudio?.look()" in download
