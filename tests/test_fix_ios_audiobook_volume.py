"""iPhone audiobook player: the book's own volume, 0-200 % (some books are recorded very quietly).

Up to 100 % it is AVPlayer's volume; above it an audio processing tap on the item multiplies
the samples, with a limiter just below full scale. The percentage is loudness as heard (200 %
is +10 dB): a doubled amplitude (+6 dB) under a limiter at 0.8 of full scale was hardly louder
(user: "громкость при 200% очень слабо отличается от 100%"). The slider is drawn on its own while
it moves (user: "очень сильно лагает ползунок громкости"): every step redrew the whole player.
Kept per book on the phone.

Source guards: the Swift runs only in Xcode on the Mac (PudgeCore's AudioGainTests cover the
curve, the limiter and the per-book store; a run of the tap under AVPlayer on the Mac its levels).
"""

from __future__ import annotations

import re

from source_policy import source

SERVICE = "ios/Pudge/Features/Audio/AudioPlayerService.swift"
SCREEN = "ios/Pudge/UI/PlayerScreen.swift"
GAIN = "ios/PudgeCore/Sources/PudgeCore/AudioGain.swift"


def _flat(path: str, start: str, end: str) -> str:
    text = source(path)
    at = text.index(start)
    return re.sub(r"\s+", " ", text[at : text.index(end, at)])


def test_the_percentage_is_loudness_and_the_limiter_holds_the_peaks() -> None:
    gain = re.sub(r"\s+", " ", source(GAIN))
    assert "public static let range = 0...200" in gain
    assert "static let loudnessExponent = 0.5 / log10(2.0)" in gain
    assert "Float(pow(Double(clamped(percent)) / Double(normal), loudnessExponent))" in gain
    assert "public static func playerVolume(_ percent: Int) -> Float { min(1, amplitude(percent)) }" in gain
    assert "public static func sampleGain(_ percent: Int) -> Float { max(1, amplitude(percent)) }" in gain
    process = _flat(GAIN, "public static func process(", "public static func takeLevels(")
    assert "let target: Float = boosted > ceiling ? ceiling / boosted : 1" in process
    assert (
        "if target < envelope { envelope = target } else { envelope += (target - envelope) * release }"
        in process
    )
    assert 'static func key(_ assetId: String) -> String { "pudge.audiobookVolume." + assetId }' in gain


def test_each_item_gets_the_books_volume() -> None:
    service = re.sub(r"\s+", " ", source(SERVICE))
    assert "volumePercent = AudioGain.stored(assetId: book.assetId)" in service
    assert "gainBox = nil; applyVolume(volumePercent, to: item)" in service
    apply = _flat(SERVICE, "private func applyVolume(", "private func logGainLevels(")
    assert "player?.volume = AudioGain.playerVolume(percent)" in apply
    assert "if let gainBox { gainBox.gain = gain; return }" in apply
    assert "guard gain > 1, let item = item ?? player?.currentItem else { return }" in apply
    assert "guard let self, self.gainBox === box, self.player?.currentItem === item else { return }" in apply
    assert "if let mix { item.audioMix = mix;" in apply
    setter = _flat(SERVICE, "func setVolume(_ percent: Int) {", "func previewVolume(")
    assert "if let book { AudioGain.store(volumePercent, assetId: book.assetId) }" in setter
    preview = _flat(SERVICE, "func previewVolume(", "private func applyVolume(")
    assert "applyVolume(AudioGain.clamped(percent))" in preview and "volumePercent =" not in preview
    # The levels in the diagnostics report while a book plays above 100 %.
    assert "logGainLevels(now)" in _flat(SERVICE, "private func tick(", "func snapshot(_ reason: String)")


def test_the_tap_limits_float_frames_with_one_gain_per_frame() -> None:
    tap = _flat(SERVICE, "enum AudioGainTap {", "private static let tapInit")
    assert "loadTracks(withMediaType: .audio).first" in tap
    assert "clientInfo: Unmanaged.passRetained(box).toOpaque()" in tap  # released in tapFinalize
    assert "parameters.audioTapProcessor = tap" in tap
    prepare = _flat(SERVICE, "private static let tapPrepare", "private static let tapProcess")
    assert "state.pointee.prepare(sampleRate: description.mSampleRate, floatSamples: float32)" in prepare
    process = _flat(SERVICE, "private static let tapProcess", "\n}\n")
    assert (
        "MTAudioProcessingTapGetSourceAudio(tap, frames, buffers, flagsOut, nil, framesOut) == noErr"
        in process
    )
    assert "guard state.pointee.floatSamples, state.pointee.gain != 1 else { return }" in process
    assert "let interleaved = list.count == 1 && list[0].mNumberChannels > 1" in process
    assert "AudioGain.process(state, channels:" in process
    assert "Unmanaged<AudioGainBox>.fromOpaque(MTAudioProcessingTapGetStorage(tap)).release()" in source(
        SERVICE
    )


def test_the_slider_is_drawn_on_its_own_while_it_moves() -> None:
    screen = re.sub(r"\s+", " ", source(SCREEN))
    assert (
        "AudiobookVolumeRow(percent: player.volumePercent, preview: { player.previewVolume($0) }, "
        "change: { player.setVolume($0) })" in screen
    )
    row = _flat(SCREEN, "struct AudiobookVolumeRow: View {", "struct ReaderTarget")
    assert "@State private var draft: Int?" in row
    assert "let shown = draft ?? percent" in row
    assert "set: { move(to: AudioGain.clamped($0)) }" in row
    assert "onEditingChanged: { editing in if !editing { keep() } }" in row
    move = row[row.index("private func move(to value: Int) {") :]
    assert "preview(value)" in move and "change(" not in move[: move.index("private var shownValue")]
    assert "change(value)" in row[row.index("private func keep() {") :]
    assert "Button(AudioGain.text(shown))" in row
