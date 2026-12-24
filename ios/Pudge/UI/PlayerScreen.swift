import SwiftUI
import PudgeCore

struct MiniPlayer: View {
    @ObservedObject var player: AudioPlayerService
    var open: () -> Void
    var body: some View {
        if let book = player.book, player.embeddedControls == 0 {
            HStack {
                Button(action: open) {
                    VStack(alignment: .leading) { Text(book.title).lineLimit(1); Text(PudgeTheme.time(player.positionMs)).font(.caption.monospacedDigit()).foregroundStyle(.secondary) }
                        .frame(maxWidth: .infinity, alignment: .leading)
                }.buttonStyle(.plain)
                Button { if player.playing { player.pause() } else { player.resume() } } label: {
                    Image(systemName: player.playing ? "pause.fill" : "play.fill").frame(width: 48, height: 48)
                }.accessibilityLabel(player.playing ? "Pause" : "Play")
            }.padding(.horizontal, 16).background(PudgeTheme.panel)
        }
    }
}

struct PlayerScreen: View {
    @ObservedObject var model: PudgeModel
    @ObservedObject var player: AudioPlayerService
    @Environment(\.dismiss) private var dismiss
    @State private var dragging = false
    @State private var target = 0.0
    @State private var bookmarkTitle = ""
    @State private var bookmarkPrompt = false
    @State private var finishPrompt = false
    @State private var readingAlong = false
    @State private var reader: Int?
    var body: some View {
        NavigationStack {
            ScrollView {
                if let book = player.book {
                    VStack(spacing: 24) {
                        BookCover(store: model.store, book: book, width: 160, generation: model.coverGeneration)
                        Text(book.title).font(.title2.bold()).multilineTextAlignment(.center)
                        // The chapter under the thumb (while dragging too) and what is left of it.
                        let shown = Int64(dragging ? target : Double(player.positionMs))
                        Text(ChapterTimeline.chapterLine(positionMs: shown, durationMs: book.durationMs, chapters: book.chapters)
                             ?? book.chapters.last(where: { $0.startMs <= shown })?.title ?? "Audiobook")
                            .font(.subheadline.monospacedDigit()).foregroundStyle(.secondary)
                            .accessibilityIdentifier("player-chapter")
                        VStack {
                            BookTimeline(durationMs: book.durationMs, positionMs: player.positionMs,
                                         marks: ChapterTimeline.marks(positionMs: shown, durationMs: book.durationMs, chapters: book.chapters),
                                         dragging: $dragging, target: $target,
                                         seek: { position in Task { do { try await player.seek(position) } catch { model.message = error.localizedDescription } } },
                                         step: { seconds in player.jump(seconds) })
                            HStack { Text(PudgeTheme.time(shown)); Spacer(); Text("−" + PudgeTheme.time(book.durationMs - player.positionMs)) }.font(.caption.monospacedDigit())
                        }
                        HStack(spacing: 28) {
                            Button { player.skip(-15) } label: { Image(systemName: "gobackward.15").font(.largeTitle).frame(minWidth: 48, minHeight: 48) }.accessibilityLabel("Back 15 seconds")
                            Button { if player.playing { player.pause() } else { player.resume() } } label: { Image(systemName: player.playing ? "pause.circle.fill" : "play.circle.fill").font(.system(size: 70)) }.accessibilityLabel(player.playing ? "Pause" : "Play")
                            Button { player.skip(15) } label: { Image(systemName: "goforward.15").font(.largeTitle).frame(minWidth: 48, minHeight: 48) }.accessibilityLabel("Forward 15 seconds")
                        }
                        HStack {
                            Menu {
                                ForEach([0.5, 0.75, 1, 1.25, 1.5, 1.75, 2, 2.5, 3], id: \.self) { speed in Button(String(format: "%g×", speed)) { player.setRate(Float(speed)) } }
                            } label: { Label(String(format: "%g×", player.rate), systemImage: "speedometer").frame(minHeight: 44) }
                            Spacer()
                            Button { bookmarkPrompt = true } label: { Label("Bookmark", systemImage: "bookmark").frame(minHeight: 44) }
                        }
                        AudiobookVolumeRow(percent: player.volumePercent, preview: { player.previewVolume($0) }, change: { player.setVolume($0) })
                        HStack {
                            Menu {
                                ForEach([5, 15, 30, 45, 60], id: \.self) { minutes in Button("\(minutes) min") { player.setSleep(minutes: minutes) } }
                                Button("End of chapter") { player.setSleep(minutes: nil, chapterEnd: true) }.disabled(book.chapters.isEmpty)
                                Button("Turn off timer") { player.setSleep(minutes: nil) }
                            } label: {
                                // "End of chapter" shows too: nothing on the screen said it was on.
                                Label(player.sleepRemaining.map { "Timer: \($0 / 60):\(String(format: "%02d", $0 % 60))" }
                                      ?? (player.sleepChapterEnd == nil ? "Sleep timer" : "Timer: end of chapter"), systemImage: "moon").frame(minHeight: 44)
                            }
                            Spacer()
                            // Finished without listening to the end (as the Mac's Finished); in view
                            // without scrolling. Mark unfinished is on the book's screen and card.
                            if !model.isFinished(book) {
                                // Asked first far from the end: one stray tap (it sits next to the sleep
                                // timer) marked a book finished at 2:19 of 7:21.
                                Button {
                                    if book.durationMs - player.positionMs > 5 * 60_000 { finishPrompt = true } else { model.markFinished(book) }
                                } label: { Label("Mark finished", systemImage: "checkmark.circle").frame(minHeight: 44) }
                                    .accessibilityIdentifier("player-mark-finished")
                            }
                        }
                        if let error = player.message { Text(error).foregroundStyle(.red).font(.caption) }
                        if model.readAlong(book) != nil {
                            // The light-novel reader follows the audio word by word (as on the Mac).
                            // Without the Mac the reader needs the downloaded volume; otherwise the plain read-along text.
                            Button {
                                if let id = book.lightNovelId, !model.macOffline || model.media.isDownloaded("ln", id) { reader = id } else { readingAlong = true }
                            } label: {
                                Label("Read along", systemImage: "text.book.closed").frame(minHeight: 44)
                            }.buttonStyle(.borderedProminent)
                        }
                        if model.isFinished(book) {
                            // The end of the book (or Finished): said here, and its light novel offered.
                            Label("Finished", systemImage: "checkmark.seal.fill").font(.headline).foregroundStyle(PudgeTheme.good)
                                .accessibilityIdentifier("player-finished")
                            NovelFinishOffer(model: model, media: model.media, book: book)
                        }
                        Button("Close player") { player.stop(); dismiss() }.foregroundStyle(.secondary)
                    }.padding(24).frame(maxWidth: 640).frame(maxWidth: .infinity)
                } else { ContentUnavailableView("Player closed", systemImage: "headphones") }
            }.background(PudgeTheme.background)
                .task { await model.media.loadNovelListIfNeeded() }
                .navigationTitle("Now playing").navigationBarTitleDisplayMode(.inline)
                .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
                // The reader covers the whole screen, as when it is opened from Light Novels: a sheet
                // over the player's own sheet left an empty band at the top (the cards behind it).
                .fullScreenCover(item: Binding(get: { reader.map(ReaderTarget.init) }, set: { reader = $0?.id })) { target in
                    NavigationStack {
                        NovelReaderScreen(media: model.media, bookId: target.id,
                                          title: model.media.novels.first { $0.id == target.id }?.title ?? player.book?.title ?? "Light novel")
                            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Done") { reader = nil } } }
                    }.tint(PudgeTheme.accent).preferredColorScheme(.dark)
                }
                .fullScreenCover(isPresented: $readingAlong) {
                    if let book = player.book, let document = model.readAlong(book) {
                        ReadAlongScreen(player: player, media: model.media, document: document)
                    }
                }
                .confirmationDialog("Mark this book finished?", isPresented: $finishPrompt, titleVisibility: .visible) {
                    Button("Mark finished") { if let book = player.book { model.markFinished(book) } }
                    Button("Cancel", role: .cancel) { }
                } message: {
                    if let book = player.book {
                        Text("\(PudgeTheme.time(max(0, book.durationMs - player.positionMs))) left. Finished shows on every device; the place stays.")
                    }
                }
                .alert("New bookmark", isPresented: $bookmarkPrompt) {
                    TextField("Title", text: $bookmarkTitle)
                    Button("Add") { if let book = player.book { model.addBookmark(book, title: bookmarkTitle); bookmarkTitle = "" } }
                    Button("Cancel", role: .cancel) { }
                }
        }.tint(PudgeTheme.accent).preferredColorScheme(.dark)
    }
}


/// Light-novel text following the audiobook: the spoken sentence is highlighted
/// and kept in view; tapping a paragraph jumps the audio there.
struct ReadAlongScreen: View {
    @ObservedObject var player: AudioPlayerService
    @ObservedObject var media: MediaModel
    let document: ReadAlongDocument
    @Environment(\.dismiss) private var dismiss
    @State private var lookup: WordLookup?
    @State private var resumeAfterLookup = false
    @State private var follow = true
    @State private var pickedChapter = 0
    @AppStorage("pudge.readAlongFontSize") private var fontSize = 19.0

    var body: some View {
        let live = document.location(atMs: player.positionMs)
        let chapterIndex = min(max(0, follow ? (live?.chapter ?? pickedChapter) : pickedChapter), document.chapters.count - 1)
        let chapter = document.chapters[chapterIndex]
        let current = live?.chapter == chapterIndex ? live?.sentence : nil
        let ranges = chapter.paragraphRanges
        NavigationStack {
            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 16) {
                        FollowEdgeRoom()
                        Text(chapter.title).font(.title3.bold()).padding(.bottom, 4)
                        ForEach(ranges, id: \.lowerBound) { range in
                            if let current, range.contains(current) {
                                // Words of the spoken sentence are tappable (definition, Add/Review).
                                paragraph(chapter, range: range, current: current)
                                    .id(range.lowerBound)
                            } else {
                                paragraph(chapter, range: range, current: current)
                                    .id(range.lowerBound)
                                    .contentShape(Rectangle())
                                    .onTapGesture {
                                        follow = true
                                        let target = chapter.startMs(ofSentence: range.lowerBound)
                                        Task { try? await player.seek(target) }
                                    }
                            }
                        }
                        FollowEdgeRoom()
                    }.padding(20).frame(maxWidth: PudgeTheme.readingWidth).frame(maxWidth: .infinity)
                }
                // The spoken sentence stands as high on screen as in its paragraph, between 10 %
                // and 90 % (a long paragraph used to be centred with its sentence at an edge).
                .onChange(of: current) { _, value in
                    guard follow, let value, let range = ranges.first(where: { $0.contains(value) }) else { return }
                    let anchor = UnitPoint(x: 0.5, y: chapter.followAnchor(paragraph: range, current: value))
                    withAnimation(.easeInOut(duration: 0.35)) { proxy.scrollTo(range.lowerBound, anchor: anchor) }
                }
                .onAppear {
                    pickedChapter = live?.chapter ?? 0
                    if let value = current, let range = ranges.first(where: { $0.contains(value) }) {
                        proxy.scrollTo(range.lowerBound, anchor: UnitPoint(x: 0.5, y: chapter.followAnchor(paragraph: range, current: value)))
                    }
                }
            }
            .background(PudgeTheme.background)
            .environment(\.openURL, OpenURLAction { url in
                guard let hit = StudyStyle.parse(url) else { return .systemAction }
            guard let sentence = chapter.sentences[safe: hit.0],
                      let word = sentence.words[safe: hit.1] else { return .discarded }
                let surface = StudyText.segments(sentence.text, tokens: sentence.words.map(\.token)).first { $0.token == hit.1 }?.text ?? ""
                resumeAfterLookup = player.playing
                player.pause()
                let target = chapter.timeMs(atOffset: word.offset)
                lookup = WordLookup(token: word.token, surface: surface, sentence: sentence.text, playFromHere: {
                    lookup = nil; follow = true
                    Task { try? await player.seek(target); player.resume() }
                })
                return .handled
            })
            .bottomPanel(item: $lookup, onDismiss: {
                if resumeAfterLookup { resumeAfterLookup = false; if !player.playing { player.resume() } }
            }) { item in WordSheet(media: media, lookup: item) }
            .japaneseNavigationTitle(document.title.isEmpty ? "Read along" : document.title)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Done") { dismiss() } }
                ToolbarItem(placement: .primaryAction) {
                    Menu {
                        Button(follow ? "Following the audio" : "Follow the audio") { follow = true }
                        Section("Text size") {
                            Button("Larger") { fontSize = min(30, fontSize + 2) }
                            Button("Smaller") { fontSize = max(13, fontSize - 2) }
                        }
                        Section("Chapters") {
                            ForEach(Array(document.chapters.enumerated()), id: \.offset) { index, item in
                                Button(item.title) { follow = false; pickedChapter = index }
                            }
                        }
                    } label: { Image(systemName: "ellipsis.circle") }
                }
            }
            .safeAreaInset(edge: .bottom) {
                HStack(spacing: 32) {
                    Button { player.skip(-15) } label: { Image(systemName: "gobackward.15").font(.title2) }.accessibilityLabel("Back 15 seconds")
                    Button { if player.playing { player.pause() } else { player.resume() } } label: {
                        Image(systemName: player.playing ? "pause.circle.fill" : "play.circle.fill").font(.system(size: 44))
                    }.accessibilityLabel(player.playing ? "Pause" : "Play")
                    Button { player.skip(15) } label: { Image(systemName: "goforward.15").font(.title2) }.accessibilityLabel("Forward 15 seconds")
                    if !follow { Button("Follow") { follow = true }.font(.callout) }
                }.frame(maxWidth: .infinity).padding(.vertical, 10).background(PudgeTheme.panel)
            }
        }.tint(PudgeTheme.accent).preferredColorScheme(.dark)
    }

    private func paragraph(_ chapter: ReadAlongChapter, range: Range<Int>, current: Int?) -> some View {
        var result = AttributedString()
        for index in range {
            let sentence = chapter.sentences[index]
            let color: Color = index == current ? PudgeTheme.accent : (current.map { index < $0 } ?? false) ? .primary : .secondary
            var piece: AttributedString
            if index == current, !sentence.words.isEmpty {
                // The word being spoken is highlighted; links take the accent tint.
                let spoken = sentence.word(atOffset: chapter.offset(atMs: player.positionMs))
                piece = studyText(sentence.text, tokens: sentence.words.map(\.token), group: index, highlight: spoken, base: color)
            } else {
                piece = AttributedString(sentence.text)
                piece[AttributeScopes.SwiftUIAttributes.ForegroundColorAttribute.self] = color
            }
            if index == current {
                piece[AttributeScopes.FoundationAttributes.InlinePresentationIntentAttribute.self] = .stronglyEmphasized
            }
            result += piece
        }
        return Text(result).font(.system(size: fontSize)).lineSpacing(6).tint(PudgeTheme.accent)
    }
}

/// The book's own volume, 0–200 % (some books are recorded very quietly), kept per book on
/// this phone; the percentage puts it back to 100 %. While the slider moves only this row is
/// redrawn and the volume is heard at once (`preview`); it is kept (`change`, which redraws the
/// player) when the slider is let go or still for a moment: every step redrew the whole player.
struct AudiobookVolumeRow: View {
    let percent: Int
    let preview: (Int) -> Void
    let change: (Int) -> Void
    @State private var draft: Int?
    @State private var keeping: Task<Void, Never>?
    var body: some View {
        let shown = draft ?? percent
        HStack(spacing: 12) {
            Image(systemName: shown == 0 ? "speaker.slash" : shown > AudioGain.normal ? "speaker.wave.3" : "speaker.wave.1")
                .frame(width: 28)
                .foregroundStyle(shown > AudioGain.normal ? PudgeTheme.accent : .secondary)
            Slider(value: Binding(get: { Double(shown) }, set: { move(to: AudioGain.clamped($0)) }),
                   in: Double(AudioGain.range.lowerBound)...Double(AudioGain.range.upperBound),
                   step: Double(AudioGain.step),
                   onEditingChanged: { editing in if !editing { keep() } })
                .accessibilityLabel("Volume")
                .accessibilityValue(AudioGain.text(shown))
                .accessibilityIdentifier("player-volume")
            Button(AudioGain.text(shown)) { keeping?.cancel(); draft = nil; change(AudioGain.normal) }
                .font(.callout.monospacedDigit())
                .frame(minWidth: 64, minHeight: 44, alignment: .trailing)
                .accessibilityHint("Back to 100 %")
        }
    }
    private func move(to value: Int) {
        guard value != shownValue else { return }
        draft = value
        preview(value)
        keeping?.cancel()
        keeping = Task { @MainActor in
            try? await Task.sleep(nanoseconds: 700_000_000)
            if !Task.isCancelled { keep() }
        }
    }
    private var shownValue: Int { draft ?? percent }
    private func keep() {
        keeping?.cancel(); keeping = nil
        guard let value = draft else { return }
        draft = nil
        change(value)
    }
}

struct ReaderTarget: Identifiable { let id: Int }

/// The book's position: the played part, the current chapter (a book of more than one chapter)
/// as a lighter band between two marks at its start and end, and a thumb to drag or a tap to
/// jump. The marks and the thumb share one track (ChapterTimeline.x): a native Slider's track
/// is inset by a thumb whose size differs between iOS versions.
struct BookTimeline: View {
    let durationMs: Int64
    let positionMs: Int64
    let marks: ChapterTimeline.Marks?
    @Binding var dragging: Bool
    @Binding var target: Double
    let seek: (Int64) -> Void
    /// VoiceOver's swipe up / down: ±15 s.
    let step: (Int64) -> Void
    private let thumb = 24.0
    /// True while a finger is on the timeline. A touch the system takes over (a call, a
    /// notification pulled down) ends no drag: this resets by itself, so the timeline does
    /// not stay on the dragged place.
    @GestureState private var touching = false
    var body: some View {
        GeometryReader { proxy in
            let width = Double(proxy.size.width)
            let shown = dragging ? target : Double(positionMs)
            let fraction = durationMs > 0 ? shown / Double(durationMs) : 0
            let at = { (value: Double) in CGFloat(ChapterTimeline.x(fraction: value, width: width, thumb: thumb)) }
            ZStack(alignment: .leading) {
                Capsule().fill(Color.white.opacity(0.16)).frame(height: 6)
                if let marks {
                    Rectangle().fill(PudgeTheme.accent.opacity(0.35))
                        .frame(width: max(0, at(marks.end) - at(marks.start)), height: 6).offset(x: at(marks.start))
                }
                Capsule().fill(PudgeTheme.accent).frame(width: at(fraction), height: 6)
                Circle().fill(Color.white).frame(width: CGFloat(thumb), height: CGFloat(thumb)).shadow(radius: 2)
                    .offset(x: at(fraction) - CGFloat(thumb / 2))
                // Over the thumb and taller than it, white with a dark edge: a mark the thumb
                // stands on (the chapter's end near its last minutes) stays in sight.
                if let marks {
                    ForEach(Array([marks.start, marks.end].enumerated()), id: \.offset) { _, mark in
                        Capsule().fill(Color.white)
                            .overlay(Capsule().stroke(Color.black.opacity(0.6), lineWidth: 1))
                            .frame(width: 3, height: CGFloat(thumb) + 8)
                            .offset(x: at(mark) - 1.5)
                            .allowsHitTesting(false)
                    }
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .contentShape(Rectangle())
            .gesture(DragGesture(minimumDistance: 0)
                .updating($touching) { _, state, _ in state = true }
                .onChanged { value in
                    dragging = true
                    target = Double(ChapterTimeline.position(x: Double(value.location.x), width: width, thumb: thumb, durationMs: durationMs))
                }
                .onEnded { value in
                    let position = ChapterTimeline.position(x: Double(value.location.x), width: width, thumb: thumb, durationMs: durationMs)
                    target = Double(position); dragging = false
                    seek(position)
                })
        }
        .frame(height: 32)
        .onChange(of: touching) { _, now in if !now && dragging { dragging = false } }
        .accessibilityElement()
        .accessibilityLabel("Position in audiobook")
        .accessibilityValue(PudgeTheme.time(Int64(dragging ? target : Double(positionMs))))
        .accessibilityAdjustableAction { direction in
            switch direction {
            case .increment: step(15)
            case .decrement: step(-15)
            @unknown default: break
            }
        }
    }
}
