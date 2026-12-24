import XCTest
@testable import PudgeCore

/// The audiobook's own volume, 0–200 % as heard: the player's volume up to 100 %, above it a gain
/// on the samples with a limiter just below full scale.
final class AudioGainTests: XCTestCase {
    func testVolumesAreWholeStepsWithinTheRange() {
        XCTAssertEqual(AudioGain.clamped(150), 150)
        XCTAssertEqual(AudioGain.clamped(152.4), 150)
        XCTAssertEqual(AudioGain.clamped(153), 155)
        XCTAssertEqual(AudioGain.clamped(-20), 0)
        XCTAssertEqual(AudioGain.clamped(260), 200)
        XCTAssertEqual(AudioGain.clamped(Double.nan), 100)
        XCTAssertEqual(AudioGain.text(175), "175 %")
    }

    func testThePercentageIsLoudnessAsHeard() {
        XCTAssertEqual(AudioGain.amplitude(100), 1)
        XCTAssertEqual(AudioGain.amplitude(0), 0)
        // Twice as loud is +10 dB: 3.16 times the amplitude (2 times, +6 dB, was hardly louder).
        XCTAssertEqual(20 * log10(Double(AudioGain.amplitude(200))), 10, accuracy: 0.01)
        XCTAssertEqual(20 * log10(Double(AudioGain.amplitude(50))), -10, accuracy: 0.01)
        XCTAssertEqual(AudioGain.playerVolume(50), AudioGain.amplitude(50))
        XCTAssertEqual(AudioGain.sampleGain(50), 1)
        XCTAssertEqual(AudioGain.playerVolume(100), 1)
        XCTAssertEqual(AudioGain.sampleGain(100), 1)
        XCTAssertEqual(AudioGain.playerVolume(200), 1)
        XCTAssertEqual(AudioGain.sampleGain(200), 3.162, accuracy: 0.001)
        XCTAssertLessThan(AudioGain.sampleGain(150), AudioGain.sampleGain(200))
    }

    /// Frames through the tap's processing: `channels` channels, one buffer each or interleaved.
    private func run(_ input: [[Float]], gain: Float, interleaved: Bool = false, state: inout AudioGain.State) -> [[Float]] {
        let channels = input.count, frames = input[0].count
        var flat: [Float] = interleaved ? (0..<frames).flatMap { f in (0..<channels).map { input[$0][f] } } : input.flatMap { $0 }
        state.gain = gain
        flat.withUnsafeMutableBufferPointer { samples in
            var pointers = (0..<channels).map { interleaved ? samples.baseAddress! + $0 : samples.baseAddress! + $0 * frames }
            withUnsafeMutablePointer(to: &state) { pointer in
                pointers.withUnsafeMutableBufferPointer {
                    AudioGain.process(pointer, channels: $0.baseAddress!, count: channels, stride: interleaved ? channels : 1, frames: frames)
                }
            }
        }
        return (0..<channels).map { c in (0..<frames).map { f in interleaved ? flat[f * channels + c] : flat[c * frames + f] } }
    }

    private func sine(_ amplitude: Float, frames: Int, rate: Float = 44100) -> [Float] {
        (0..<frames).map { amplitude * sin(2 * .pi * 220 * Float($0) / rate) }
    }

    func testAQuietBookIsLouderUntouchedByTheLimiter() {
        var state = AudioGain.State(gain: 1)
        state.prepare(sampleRate: 44100, floatSamples: true)
        let quiet = sine(0.05, frames: 4410)
        let out = run([quiet], gain: AudioGain.sampleGain(200), state: &state)
        for (a, b) in zip(quiet, out[0]) { XCTAssertEqual(b, a * AudioGain.sampleGain(200), accuracy: 1e-5) }
        XCTAssertEqual(state.limitedFrames, 0)
        XCTAssertEqual(AudioGain.takeLevels(&state), "in -26.0 dB, out -16.0 dB, limited 0.0 %")
        XCTAssertEqual(AudioGain.takeLevels(&state), "no audio through the tap")
    }

    func testALoudPassageIsHeldBelowFullScaleAndLetGoAfterwards() {
        var state = AudioGain.State(gain: 1)
        state.prepare(sampleRate: 44100, floatSamples: true)
        let loud = sine(0.6, frames: 22050), quiet = sine(0.05, frames: 44100)
        let out = run([loud + quiet, loud + quiet], gain: AudioGain.sampleGain(200), state: &state)
        for channel in out { XCTAssertLessThanOrEqual(channel.map(abs).max()!, AudioGain.ceiling + 1e-5) }
        XCTAssertEqual(out[0], out[1])  // one gain for every channel of a frame
        XCTAssertGreaterThan(state.limitedFrames, 20000)
        // Half a second after the loud passage, the quiet one is back at the full gain.
        let tail = out[0].suffix(4410).map(abs).max()!
        XCTAssertEqual(tail, 0.05 * AudioGain.sampleGain(200), accuracy: 0.003)
    }

    func testInterleavedFramesAreTheSame() {
        var a = AudioGain.State(gain: 1), b = AudioGain.State(gain: 1)
        a.prepare(sampleRate: 48000, floatSamples: true); b.prepare(sampleRate: 48000, floatSamples: true)
        let left = sine(0.5, frames: 2000), right = sine(0.2, frames: 2000)
        XCTAssertEqual(run([left, right], gain: 2.5, state: &a), run([left, right], gain: 2.5, interleaved: true, state: &b))
    }

    func testAt100PercentNothingChanges() {
        var state = AudioGain.State(gain: 1)
        state.prepare(sampleRate: 44100, floatSamples: true)
        let loud = sine(0.99, frames: 1000)
        XCTAssertEqual(run([loud], gain: 1, state: &state), [loud])
        XCTAssertEqual(state.frames, 0)
    }

    func testEachBookKeepsItsOwnVolume() throws {
        let suite = "AudioGainTests-\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        addTeardownBlock { defaults.removePersistentDomain(forName: suite) }
        XCTAssertEqual(AudioGain.stored(assetId: "quiet", defaults), 100)
        AudioGain.store(180, assetId: "quiet", defaults)
        AudioGain.store(60, assetId: "loud", defaults)
        XCTAssertEqual(AudioGain.stored(assetId: "quiet", defaults), 180)
        XCTAssertEqual(AudioGain.stored(assetId: "loud", defaults), 60)
        XCTAssertEqual(AudioGain.stored(assetId: "other", defaults), 100)
        AudioGain.store(100, assetId: "quiet", defaults)  // back to 100 %: nothing kept
        XCTAssertNil(defaults.object(forKey: AudioGain.key("quiet")))
        XCTAssertEqual(AudioGain.stored(assetId: "quiet", defaults), 100)
    }
}
