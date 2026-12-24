"""Review round 8 (iPhone app): places that were lost or held back.

* Switching Macs: a place carried from the old Mac was dropped when the new Mac listed the
  book only as "to be prepared" (a lazy catalog's pending books have no audio to match).
  It waits now, and moves to the book once the Mac has prepared it.
* Pausing during the first jump after Play (a new player starts at 0:00) saved 0:00 as the
  place, and Play went on from there. The place stays the jump's target; Play finishes it.
* The app killed with a book loaded left its files marked as playing: "Free up space"
  refused them until the book was played and closed again. A launch releases them.
* One volume the Mac refused (deleted there) stopped every later reading place, every time.
Source guards: the Swift runs only in Xcode on the Mac (PudgeCore's own XCTest covers
LocalStore.clearActive).
"""

from __future__ import annotations

from source_policy import source

MODEL = "ios/Pudge/App/PudgeModel.swift"
AUDIO = "ios/Pudge/Features/Audio/AudioPlayerService.swift"
MEDIA = "ios/Pudge/Features/Media/MediaModel.swift"
STORE = "ios/PudgeCore/Sources/PudgeCore/LocalStore.swift"


def _swift(path: str, start: str | None = None, end: str | None = None) -> str:
    text = source(path)
    if start is None:
        return text
    at = text.index(start)
    return text[at : text.index(end, at)] if end else text[at:]


def test_carried_places_wait_for_books_the_mac_has_not_prepared() -> None:
    move = _swift(MODEL, "private func moveCarriedPlaces(", "private func prefetchCovers(")
    assert "(catalog.pending ?? []).isEmpty { dropped = try store.dropCarried() }" in move
    prepare = _swift(MODEL, "private func prepareWanted(", "/// Statistics: time read and watched here")
    assert "if try store.adoptCarried(manifest, deviceId: deviceId) {" in prepare
    assert prepare.index("try store.saveManifest(manifest)") < prepare.index("store.adoptCarried(manifest")


def test_a_pause_during_a_jump_keeps_the_jumps_target() -> None:
    pause = _swift(AUDIO, "    func pause(reason: String", "    private func reclaimSession()")
    assert "seeking = false; needsSeek = true }" in pause
    resume = pause[pause.index("func resume()") :]
    assert "if needsSeek || over {" in resume and "try await self?.seek(target" in resume
    capture = _swift(AUDIO, "    private func capturePosition() {", "updatePosition(")
    assert "if needsSeek { return }" in capture
    assert "seeking = true; needsSeek = false" in _swift(AUDIO, "func seek(", "func jump(")
    assert "player = nil; needsSeek = false" in _swift(AUDIO, "func stop(", "func playerDismissed(")


def test_a_launch_releases_files_left_marked_as_playing() -> None:
    clear = _swift(STORE, "public func clearActive()", "public func evict(")
    assert "state.active = false" in clear
    init = _swift(MODEL, "store = try LocalStore.open(at: directory)", "reloadLocal()")
    assert init.index("store.clearActive()") < init.index("player = AudioPlayerService(")


def test_a_refused_reading_place_no_longer_holds_back_the_others() -> None:
    send = _swift(MEDIA, "func sendReadingPositions() async {", "// MARK: Study")
    assert "} catch let refusal as MacRefusal where refusal.status == 422 {" in send
    refused = send[send.index("where refusal.status == 422") : send.index("} catch {")]
    assert "refused.positionDirty = false; saveReadingRecord(refused)" in refused
    other = send[send.index("} catch {") :]
    assert "if unreachable(error) { return }" in other
    assert "\n                return\n" not in other
