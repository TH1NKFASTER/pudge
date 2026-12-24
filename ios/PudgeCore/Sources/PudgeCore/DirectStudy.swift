import Foundation

/// The iPhone's own way to Jiten or jpdb, with the user's key kept on this device: a tapped
/// word's meanings and state, its grade and adding it to a deck, while the Mac cannot be reached.
/// With the Mac everything goes through it (one rate limit, one word cache, the review counts
/// before an episode); what is sent from here is reported to it when it answers again.
public enum DirectProvider: String, Codable, CaseIterable, Sendable {
    case jiten, jpdb

    /// The provider of the Mac's word IDs ("jpdb": its vid/sid; anything else: Jiten's).
    public init(namespace: String?) { self = namespace?.lowercased() == "jpdb" ? .jpdb : .jiten }

    public var title: String { self == .jiten ? "Jiten" : "jpdb" }
    /// Where its key is kept on this device (the Keychain, never sent to the Mac).
    public var keychainKey: String { "direct-study-\(rawValue)" }
}

/// A grade this device sent itself. The Mac gets the list when it answers again (it forgets its
/// cached state of those words); nothing is sent to the provider a second time.
public struct DirectGrade: Codable, Hashable, Sendable {
    public let provider: String
    public let wordId: Int
    public let readingIndex: Int
    public let grade: String
    /// "confirmed", or "unknown" (it may have reached the provider).
    public let outcome: String
    public let at: Double
    public let attemptId: String
    public init(provider: String, wordId: Int, readingIndex: Int, grade: String, outcome: String, at: Double, attemptId: String) {
        self.provider = provider; self.wordId = wordId; self.readingIndex = readingIndex; self.grade = grade
        self.outcome = outcome; self.at = at; self.attemptId = attemptId
    }
}

public enum DirectStudyError: Error, LocalizedError, Equatable {
    case rejectedKey(DirectProvider)
    case notFound
    case rateLimited(seconds: Int)
    case http(Int)
    case invalid

    public var errorDescription: String? {
        switch self {
        case .rejectedKey(let provider): return "\(provider.title) did not accept the key in Settings."
        case .notFound: return "No dictionary entry for this word."
        case .rateLimited(let seconds): return "Too many requests: try again in \(max(1, seconds)) s."
        case .http(let status): return "The dictionary answered with an error (HTTP \(status))."
        case .invalid: return "The dictionary's answer could not be read."
        }
    }
}

/// What became of a grade or an added word sent from this device.
public enum DirectReviewOutcome: Equatable, Sendable {
    case confirmed
    /// Not sent (no connection, a rate limit): nothing changed, the same grade may go again.
    case notSent(String)
    /// It may have reached the provider: it is never sent again by itself.
    case unknown(String)
    /// Refused (the key, the grade): nothing changed.
    case failed(String)
}

/// A word as the provider answered it: its card, and its states when they were read.
public struct DirectWord {
    public let detail: WordDetail
    /// Raw states (Jiten's KnownStates, jpdb's card_state); nil when they could not be read.
    public let states: [String]?
    /// In one of the user's decks; nil when the provider did not say.
    public let inDeck: Bool?
}

public enum DirectStudy {
    public static let jitenAPI = "https://api.jiten.moe/api"
    public static let jpdbAPI = "https://jpdb.io/api/v1"
    /// jpdb's word fields in the Mac's order (pudge/jpdb_parse.py JPDB_VOCABULARY_FIELDS).
    public static let jpdbFields = ["vid", "sid", "rid", "spelling", "reading", "frequency_rank", "meanings",
                                    "card_state", "card_level", "due_at", "part_of_speech"]
    /// Jiten's KnownState values (0 New … 7 Suspended).
    static let jitenStateNames = ["new", "young", "mature", "blacklisted", "due", "mastered", "redundant", "suspended"]

    // MARK: Requests

    static func request(_ url: String, method: String, provider: DirectProvider, key: String, body: Any? = nil) -> URLRequest {
        var request = URLRequest(url: URL(string: url)!)
        request.httpMethod = method
        request.timeoutInterval = 20
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue(provider == .jiten ? "ApiKey \(key)" : "Bearer \(key)", forHTTPHeaderField: "Authorization")
        if let body {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try? JSONSerialization.data(withJSONObject: body, options: [.sortedKeys])
        }
        return request
    }

    /// The word's dictionary entry (jpdb: with its card state).
    public static func wordRequest(_ provider: DirectProvider, key: String, wordId: Int, readingIndex: Int) -> URLRequest {
        switch provider {
        case .jiten:
            return request("\(jitenAPI)/vocabulary/\(wordId)/\(readingIndex)/info", method: "GET", provider: .jiten, key: key)
        case .jpdb:
            return request("\(jpdbAPI)/lookup-vocabulary", method: "POST", provider: .jpdb, key: key,
                           body: ["list": [[wordId, readingIndex]], "fields": jpdbFields])
        }
    }

    /// Jiten's states of the word and the user's decks it is in, as the Mac asks for them
    /// (jpdb's come with the word).
    public static func jitenStateRequest(key: String, wordId: Int, readingIndex: Int) -> URLRequest {
        request("\(jitenAPI)/reader/lookup-vocabulary", method: "POST", provider: .jiten, key: key, body: ["words": [[wordId, readingIndex]]])
    }

    /// Adds the word to a deck with its sentence, as the Mac does (jpdb: "forq" without a deck; its
    /// sentence is a request of its own).
    public static func addRequest(_ provider: DirectProvider, key: String, wordId: Int, readingIndex: Int,
                                  deckId: String, sentence: String, surface: String) -> URLRequest? {
        switch provider {
        case .jiten:
            guard let deck = Int(deckId) else { return nil }
            var body: [String: Any] = ["wordId": wordId, "readingIndex": readingIndex, "occurrences": 1, "source": "pudge"]
            if let text = deckSentence(sentence, surface: surface) { body["sentence"] = text }
            return request("\(jitenAPI)/srs/study-decks/\(deck)/words", method: "POST", provider: .jiten, key: key, body: body)
        case .jpdb:
            let deck: Any = Int(deckId) ?? (deckId.isEmpty ? "forq" : deckId)
            return request("\(jpdbAPI)/deck/add-vocabulary", method: "POST", provider: .jpdb, key: key,
                           body: ["id": deck, "vocabulary": [[wordId, readingIndex]], "ignore_unknown": true])
        }
    }

    /// The sentence shown on the word's card: Jiten takes the word marked, jpdb the plain text.
    /// nil: none to send (no sentence, or the word is not in it).
    public static func sentenceRequest(_ provider: DirectProvider, key: String, wordId: Int, readingIndex: Int,
                                       sentence: String, surface: String) -> URLRequest? {
        switch provider {
        case .jiten:
            guard let marked = markedSentence(sentence, surface: surface) else { return nil }
            return request("\(jitenAPI)/user/example-sentences/\(wordId)/\(readingIndex)", method: "POST", provider: .jiten, key: key,
                           body: ["text": marked, "source": "Pudge"])
        case .jpdb:
            guard !sentence.isEmpty else { return nil }
            return request("\(jpdbAPI)/set-card-sentence", method: "POST", provider: .jpdb, key: key,
                           body: ["vid": wordId, "sid": readingIndex, "sentence": sentence])
        }
    }

    // MARK: Sentences (pudge/light_novels.py jiten_deck_sentence, jiten_marked_sentence)

    /// Jiten's limit of a card's sentence; it refuses a word whose sentence is longer.
    public static let sentenceLimit = 150

    static func deckSentence(_ sentence: String, surface: String) -> String? {
        guard !sentence.isEmpty else { return nil }
        if sentence.unicodeScalars.count <= sentenceLimit { return sentence }
        if let marked = markedSentence(sentence, surface: surface) { return marked.replacingOccurrences(of: "**", with: "") }
        return String(String.UnicodeScalarView(sentence.unicodeScalars.prefix(sentenceLimit)))
    }

    /// The sentence with the word marked (**word**), cut around it to the limit; nil when the word
    /// is not in it (Jiten refuses a sentence without the mark).
    static func markedSentence(_ sentence: String, surface: String) -> String? {
        let text = sentence.split(whereSeparator: \.isWhitespace).joined(separator: " ")
        let word = surface.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return nil }
        if text.contains("**") { return text.unicodeScalars.count <= sentenceLimit ? text : nil }
        let room = sentenceLimit - 4 - word.unicodeScalars.count
        guard !word.isEmpty, room >= 0, let found = text.range(of: word) else { return nil }
        var before = Array(text[..<found.lowerBound].unicodeScalars), after = Array(text[found.upperBound...].unicodeScalars)
        if before.count + after.count > room {
            var keepBefore = min(before.count, room / 2)
            let keepAfter = min(after.count, room - keepBefore)
            keepBefore = min(before.count, room - keepAfter)
            before = Array(before.suffix(keepBefore)); after = Array(after.prefix(keepAfter))
        }
        func string(_ scalars: [Unicode.Scalar]) -> String { String(String.UnicodeScalarView(scalars)) }
        let lead = String(string(before).drop(while: \.isWhitespace))
        var tail = string(after)
        while tail.last?.isWhitespace == true { tail.removeLast() }
        return "\(lead)**\(word)**\(tail)"
    }

    /// A grade: Jiten's rating 1-4 with the attempt as its request id (Jiten drops a repeat),
    /// jpdb's grade word (jpdb has no request id).
    public static func reviewRequest(_ provider: DirectProvider, key: String, wordId: Int, readingIndex: Int,
                                     wire: String, attemptId: String) -> URLRequest {
        switch provider {
        case .jiten:
            return request("\(jitenAPI)/srs/review", method: "POST", provider: .jiten, key: key,
                           body: ["wordId": wordId, "readingIndex": readingIndex, "rating": Int(wire) ?? 3,
                                  "clientRequestId": String(attemptId.prefix(64))])
        case .jpdb:
            return request("\(jpdbAPI)/review", method: "POST", provider: .jpdb, key: key,
                           body: ["vid": wordId, "sid": readingIndex, "grade": wire])
        }
    }

    /// A cheap request that needs the key: "Check" in Settings.
    public static func checkRequest(_ provider: DirectProvider, key: String) -> URLRequest {
        switch provider {
        // reader/ping, as the Mac's Check does (known-ids/amount loads every card of the account).
        case .jiten: return request("\(jitenAPI)/reader/ping", method: "POST", provider: .jiten, key: key, body: [String: Any]())
        case .jpdb: return request("\(jpdbAPI)/list-user-decks", method: "POST", provider: .jpdb, key: key, body: ["fields": ["id"]])
        }
    }

    // MARK: Grades

    /// What the provider takes for a tapped grade (the Mac's actions: Jiten again/hard/good/easy
    /// as 1-4, its binary fail/pass as again/good; jpdb's own words). nil: not a grade of it.
    public static func wire(_ grade: String, provider: DirectProvider) -> String? {
        let grade = grade.lowercased()
        switch provider {
        case .jiten:
            return ["again": "1", "hard": "2", "good": "3", "easy": "4", "fail": "1", "pass": "3"][grade]
        case .jpdb:
            if ["nothing", "something", "hard", "okay", "easy", "fail", "pass"].contains(grade) { return grade }
            return ["again": "fail", "good": "okay"][grade]
        }
    }

    /// The provider's own grades, shown before the Mac ever said which ones it uses.
    public static func defaultGrades(_ provider: DirectProvider) -> [StudyGrade] {
        switch provider {
        case .jiten:
            return [StudyGrade(id: "again", label: "Again", tone: "again"), StudyGrade(id: "hard", label: "Hard", tone: "hard"),
                    StudyGrade(id: "good", label: "Good", tone: "good"), StudyGrade(id: "easy", label: "Easy", tone: "easy")]
        case .jpdb:
            return [StudyGrade(id: "nothing", label: "Nothing", tone: "again"), StudyGrade(id: "something", label: "Something", tone: "something"),
                    StudyGrade(id: "hard", label: "Hard", tone: "hard"), StudyGrade(id: "okay", label: "Okay", tone: "good"),
                    StudyGrade(id: "easy", label: "Easy", tone: "easy")]
        }
    }

    // MARK: Answers

    /// Jiten's WordDto as the Mac shows it to the phone (pudge/iphone_media.py `_word_view`).
    public static func jitenWord(_ data: Data, wordId: Int, readingIndex: Int, surface: String, states: [String]?, inDeck: Bool? = nil) throws -> WordDetail {
        guard var payload = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else { throw DirectStudyError.invalid }
        for key in ["data", "word"] { if let inner = payload[key] as? [String: Any] { payload = inner } }
        var meanings: [String] = []
        let raw = (payload["meanings"] ?? payload["meaningsChunks"] ?? payload["definitions"]) as? [Any] ?? []
        for item in raw {
            for entry in (item as? [Any]) ?? [item] {
                if let text = entry as? String { meanings.append(text) }
                else if let row = entry as? [String: Any] {
                    let text = row["meanings"] ?? row["text"] ?? row["gloss"]
                    if let list = text as? [Any] { meanings.append(list.map { "\($0)" }.joined(separator: ", ")) }
                    else if let text { meanings.append("\(text)") }
                }
            }
        }
        var rows: [Any] = []
        if let main = payload["mainReading"] as? [String: Any] { rows.append(main) }
        rows += (payload["readings"] as? [Any] ?? []) + (payload["alternativeReadings"] as? [Any] ?? [])
        var readings: [String] = []
        for row in rows {
            let text = (row as? String) ?? ((row as? [String: Any]).map { ($0["reading"] as? String) ?? ($0["text"] as? String) ?? "" } ?? "")
            if !text.isEmpty && !readings.contains(text) { readings.append(text) }
        }
        // Jiten answers a word it has no reading of as an error (the Mac refuses it too): not a
        // finished card to keep.
        guard !readings.isEmpty || payload["reading"] is String else { throw DirectStudyError.invalid }
        let spelling = (payload["spelling"] as? String) ?? (payload["wordTextPlain"] as? String) ?? surface
        let reading = rubyKana((payload["reading"] as? String) ?? readings.first ?? "")
        let known = states ?? []
        let state = wordState(known, inDeck: inDeck)
        return WordDetail(wordId: wordId, readingIndex: readingIndex, spelling: spelling, reading: reading,
                          readings: Array(readings.prefix(6)), meanings: Array(meanings.filter { !$0.isEmpty }.prefix(12)),
                          state: code(state), stateLabel: state == "due" ? "Due" : jitenLabel(known),
                          frequencyRank: frequencyRank(payload, readingIndex: readingIndex), inDeck: inDeck, complete: true)
    }

    /// Jiten's answer about one word (reader/lookup-vocabulary): its states, and whether it is in
    /// one of the user's decks (nil: Jiten did not say).
    public static func jitenLookup(_ data: Data) -> (states: [String], inDeck: Bool?)? {
        guard let payload = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let rows = payload["result"] as? [Any], rows.count == 1, let states = jitenStates(rows[0]) else { return nil }
        let decks = (payload["decks"] as? [Any]).flatMap { $0.count == 1 ? $0[0] as? [Any] : nil }
        return (states, decks.map { !$0.isEmpty })
    }

    /// KnownState values or names, as lowercase names.
    static func jitenStates(_ value: Any) -> [String]? {
        guard let rows = value as? [Any] else { return nil }
        var result: [String] = []
        for value in rows {
            var name = ""
            if let text = value as? String {
                if let number = Int(text) { name = number >= 0 && number < jitenStateNames.count ? jitenStateNames[number] : "" }
                else {
                    let lowered = text.lowercased()
                    name = ["neverforget": "never-forget", "never_forget": "never-forget"][lowered] ?? lowered.replacingOccurrences(of: "_", with: "-")
                }
            } else if let number = value as? Int {
                name = number >= 0 && number < jitenStateNames.count ? jitenStateNames[number] : ""
            }
            if !name.isEmpty && !result.contains(name) { result.append(name) }
        }
        return result
    }

    /// jpdb's lookup-vocabulary answer for one word (pudge/jpdb_parse.py `vocabulary_entry`).
    public static func jpdbWord(_ data: Data, wordId: Int, readingIndex: Int, surface: String) throws -> DirectWord {
        guard let payload = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let rows = payload["vocabulary_info"] as? [Any] else { throw DirectStudyError.invalid }
        guard let row = rows.first as? [Any], row.count >= jpdbFields.count else { throw DirectStudyError.notFound }
        var fields: [String: Any] = [:]
        for (index, name) in jpdbFields.enumerated() { fields[name] = row[index] }
        guard (fields["vid"] as? Int) == wordId, (fields["sid"] as? Int) == readingIndex else { throw DirectStudyError.notFound }
        var meanings: [String] = []
        for item in fields["meanings"] as? [Any] ?? [] {
            if let text = item as? String { meanings.append(text) }
            else if let parts = item as? [Any] { meanings.append(parts.compactMap { $0 as? String }.joined(separator: "; ")) }
        }
        let inDeck = !(fields["card_state"] is NSNull) && fields["card_state"] != nil
        let states = (fields["card_state"] as? [Any] ?? []).compactMap { ($0 as? String)?.lowercased() }.filter { !$0.isEmpty }
        let state = jpdbState(states, inDeck: inDeck)
        let spelling = (fields["spelling"] as? String) ?? surface
        let detail = WordDetail(wordId: wordId, readingIndex: readingIndex, spelling: spelling,
                                reading: rubyKana((fields["reading"] as? String) ?? ""), readings: [],
                                meanings: Array(meanings.filter { !$0.isEmpty }.prefix(12)), state: code(state),
                                stateLabel: state == "due" ? "Due" : states.joined(separator: ", "),
                                frequencyRank: (fields["frequency_rank"] as? Int).flatMap { $0 > 0 ? $0 : nil }, inDeck: inDeck, complete: true)
        return DirectWord(detail: detail, states: states, inDeck: inDeck)
    }

    static func stripRuby(_ text: String) -> String {
        text.replacingOccurrences(of: "\\[[^\\]]*\\]", with: "", options: .regularExpression)
    }

    /// Jiten's bracket ruby read as kana, as the Mac reads it (pudge/jiten_ruby.py): 粉[こな] is
    /// こな (the reading showed 粉), 1[いっ]カ[か]月[げつ] is いっかげつ; a bracket left over goes.
    static func rubyKana(_ text: String) -> String {
        let read = text.replacingOccurrences(of: "(?:[0-9０-９]*[㐀-鿿々〆ヵヶ]+|[0-9０-９]+|[ぁ-ゖァ-ヺ])\\[([^\\]]*)\\]",
                                             with: "$1", options: .regularExpression)
        return stripRuby(read)
    }

    /// Jiten's frequency rank: on the word, or on the same reading (pudge/iphone_media.py `frequency_rank`).
    static func frequencyRank(_ payload: [String: Any], readingIndex: Int) -> Int? {
        func rank(_ value: Any?) -> Int? {
            guard let value else { return nil }
            let number = (value as? Int) ?? (value as? String).flatMap { Int($0) }
            return number.flatMap { $0 > 0 ? $0 : nil }
        }
        if let found = rank(payload["frequencyRank"]) { return found }
        var rows: [Any] = []
        if let main = payload["mainReading"] { rows.append(main) }
        rows += (payload["alternativeReadings"] as? [Any] ?? []) + (payload["readings"] as? [Any] ?? [])
        for case let row as [String: Any] in rows where (row["readingIndex"] as? Int) == readingIndex {
            if let found = rank(row["frequencyRank"]) { return found }
        }
        return nil
    }

    // MARK: States (pudge/word_states.py, pudge/iphone_media.py)

    static let aliases = ["learning": "young", "failed": "due", "known": "mature", "never-forget": "mastered",
                          "never_forget": "mastered", "neverforget": "mastered", "not-in-deck": "not_in_deck"]
    /// Jiten's priority with due first.
    static let priority = ["due", "blacklisted", "suspended", "redundant", "mastered", "mature", "young"]

    static func canonical(_ name: String) -> String { let lowered = name.lowercased(); return aliases[lowered] ?? lowered }

    /// One of `ReaderLook.wordStates` for raw states (`normalized_word_state`).
    public static func wordState(_ states: [String], inDeck: Bool?) -> String {
        let names = Set(states.map(canonical))
        for name in priority where names.contains(name) { return name }
        return inDeck == false ? "not_in_deck" : "new"
    }

    /// jpdb's card state as a word state; "" for a state Pudge does not guess (locked).
    static func jpdbState(_ states: [String], inDeck: Bool) -> String {
        if !inDeck && states.isEmpty { return "not_in_deck" }
        let names = Set(states.map(canonical))
        if !names.isDisjoint(with: priority) || names.contains("new") { return wordState(Array(names), inDeck: true) }
        return ""
    }

    /// The phone's state code: 0 new/unknown, 1 learning, 2 due, 3 known, 4 ignored.
    public static func code(_ wordState: String) -> Int {
        ["young": 1, "mature": 3, "due": 2, "mastered": 3, "redundant": 3, "blacklisted": 4, "suspended": 4][wordState] ?? 0
    }

    /// Jiten's label: the durable tier first, as on its word page.
    static func jitenLabel(_ states: [String]) -> String {
        let names = Set(states.map { $0.lowercased() })
        for (state, label) in [("blacklisted", "Blacklisted"), ("mastered", "Mastered"), ("mature", "Mature"), ("young", "Young"),
                               ("due", "Due"), ("suspended", "Suspended"), ("redundant", "Redundant"), ("new", "New")]
        where names.contains(state) { return label }
        return "New"
    }

    /// The word's new state row for every text on screen (`token_flags`): the reader's furigana
    /// and mark bits of the word are kept (they follow the Mac's settings), the rest is its state.
    /// Without an answer about its decks (Jiten's known-state has none) what was known stays.
    public static func row(wordId: Int, readingIndex: Int, states: [String], inDeck: Bool?, provider: DirectProvider, keeping flags: Int) -> StudyStateRow {
        let inDeck = inDeck ?? StudyToken(start: 0, end: 0, wordId: wordId, readingIndex: readingIndex, state: 0, flags: flags).inDeck
        let state = provider == .jpdb ? jpdbState(states, inDeck: inDeck ?? true) : wordState(states, inDeck: inDeck)
        let raw = Set(states.map { $0.lowercased() })
        let names = Set(states.map(canonical))
        let jitenOrder = ["new", "young", "mature", "blacklisted", "due", "mastered", "redundant", "suspended"]
        let jitenPriority = ["due", "blacklisted", "mastered", "redundant", "suspended", "mature", "young", "new"]
        let jiten = jitenPriority.first { names.contains($0) }.flatMap { jitenOrder.firstIndex(of: $0) } ?? 0
        let readerIndex = ReaderLook.wordStates.firstIndex(of: state).map { $0 + 1 } ?? 0
        let mature = raw.isDisjoint(with: ["mature", "mastered", "never-forget", "known"]) ? 0 : 4
        let deck = inDeck.map { StudyToken.deckKnownFlag | ($0 ? StudyToken.inDeckFlag : 0) } ?? 0
        let value = (flags & 3) | mature | ((jiten + 1) << 3) | (readerIndex << 7) | deck
        return StudyStateRow(wordId: wordId, readingIndex: readingIndex, state: code(state), flags: value)
    }
}

extension URLError {
    /// The request never reached a server: nothing was changed there.
    public var nothingSent: Bool {
        switch code {
        case .notConnectedToInternet, .cannotFindHost, .cannotConnectToHost, .dnsLookupFailed, .dataNotAllowed,
             .internationalRoamingOff, .callIsActive, .secureConnectionFailed, .appTransportSecurityRequiresSecureConnection:
            return true
        default:
            return false
        }
    }
}

/// Lookups, grades and added words with the user's key (tests pass their own session).
public struct DirectStudyClient {
    public let provider: DirectProvider
    let key: String
    let session: URLSession

    public init(provider: DirectProvider, key: String, session: URLSession = .shared) {
        self.provider = provider; self.key = key; self.session = session
    }

    static func checked(_ response: URLResponse, provider: DirectProvider) throws {
        guard let http = response as? HTTPURLResponse else { throw DirectStudyError.invalid }
        switch http.statusCode {
        case 200..<300: return
        case 401, 403: throw DirectStudyError.rejectedKey(provider)
        case 404: throw DirectStudyError.notFound
        case 429: throw DirectStudyError.rateLimited(seconds: Int(http.value(forHTTPHeaderField: "Retry-After") ?? "") ?? 60)
        default: throw DirectStudyError.http(http.statusCode)
        }
    }

    /// The word's card and state. A word the provider does not know comes back without meanings.
    public func word(_ wordId: Int, _ readingIndex: Int, surface: String) async throws -> DirectWord {
        let (data, response) = try await session.data(for: DirectStudy.wordRequest(provider, key: key, wordId: wordId, readingIndex: readingIndex))
        switch provider {
        case .jpdb:
            do {
                try Self.checked(response, provider: provider)
                return try DirectStudy.jpdbWord(data, wordId: wordId, readingIndex: readingIndex, surface: surface)
            } catch DirectStudyError.notFound {
                return DirectWord(detail: Self.missing(wordId, readingIndex, surface), states: nil, inDeck: nil)
            }
        case .jiten:
            do { try Self.checked(response, provider: provider) }
            catch DirectStudyError.notFound { return DirectWord(detail: Self.missing(wordId, readingIndex, surface), states: nil, inDeck: nil) }
            // The state is a second request; without it the card still shows its meanings.
            let known = await jitenState(wordId, readingIndex)
            let detail = try DirectStudy.jitenWord(data, wordId: wordId, readingIndex: readingIndex, surface: surface,
                                                   states: known?.states, inDeck: known?.inDeck)
            return DirectWord(detail: detail, states: known?.states, inDeck: known?.inDeck)
        }
    }

    private func jitenState(_ wordId: Int, _ readingIndex: Int) async -> (states: [String], inDeck: Bool?)? {
        guard let answer = try? await session.data(for: DirectStudy.jitenStateRequest(key: key, wordId: wordId, readingIndex: readingIndex)),
              (try? Self.checked(answer.1, provider: provider)) != nil else { return nil }
        return DirectStudy.jitenLookup(answer.0)
    }

    /// Whether the word is in one of the user's decks now (nil: no answer).
    public func inDeck(_ wordId: Int, _ readingIndex: Int) async -> Bool? {
        switch provider {
        case .jiten: return await jitenState(wordId, readingIndex)?.inDeck
        case .jpdb: return (try? await word(wordId, readingIndex, surface: ""))?.inDeck
        }
    }

    /// Adds the word to a deck, once; then its sentence for the card, best effort (`cardSentence`:
    /// Jiten keeps one with the word marked, as the Mac sends for manga and subtitle lines).
    public func add(wordId: Int, readingIndex: Int, deckId: String, sentence: String, surface: String, cardSentence: Bool) async -> DirectReviewOutcome {
        guard let request = DirectStudy.addRequest(provider, key: key, wordId: wordId, readingIndex: readingIndex,
                                                   deckId: deckId, sentence: sentence, surface: surface) else {
            return .failed("Choose a \(provider.title) deck first.")
        }
        let outcome = await send(request, what: "word")
        if outcome == .confirmed, cardSentence || provider == .jpdb,
           let extra = DirectStudy.sentenceRequest(provider, key: key, wordId: wordId, readingIndex: readingIndex, sentence: sentence, surface: surface) {
            _ = await send(extra, what: "sentence")
        }
        return outcome
    }

    static func missing(_ wordId: Int, _ readingIndex: Int, _ surface: String) -> WordDetail {
        WordDetail(wordId: wordId, readingIndex: readingIndex, spelling: surface, reading: "", readings: [], meanings: [],
                   state: 0, stateLabel: "", frequencyRank: nil, inDeck: nil, complete: true)
    }

    /// One grade, sent once. A transport failure after the request may have left (a timeout, a
    /// dropped connection) is "unknown" and never retried by itself.
    public func review(wordId: Int, readingIndex: Int, grade: String, attemptId: String) async -> DirectReviewOutcome {
        guard let wire = DirectStudy.wire(grade, provider: provider) else { return .failed("\(provider.title) has no grade “\(grade)”.") }
        return await send(DirectStudy.reviewRequest(provider, key: key, wordId: wordId, readingIndex: readingIndex, wire: wire, attemptId: attemptId),
                          what: "grade")
    }

    /// One change at the provider, sent once, and what became of it.
    private func send(_ request: URLRequest, what: String) async -> DirectReviewOutcome {
        let response: URLResponse
        let body: Data
        do { (body, response) = try await session.data(for: request) }
        catch let error as URLError where error.nothingSent {
            return .notSent("No connection to \(provider.title): not sent. Try again when online.")
        } catch {
            return .unknown("No answer from \(provider.title). The \(what) may or may not be saved — check before trying again.")
        }
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        switch status {
        case 200..<300:
            // Jiten can say no in a 200 (the Mac counts that as refused, not as a grade).
            if let answer = (try? JSONSerialization.jsonObject(with: body)) as? [String: Any],
               let refusal = answer["error_message"] as? String, !refusal.isEmpty {
                return .failed("\(provider.title) refused the \(what): \(refusal)")
            }
            return .confirmed
        case 408, 500...: return .unknown("\(provider.title) answered HTTP \(status). The \(what) may or may not be saved — check before trying again.")
        case 429: return .notSent("\(provider.title) asks to wait: not sent. Try again in a minute.")
        case 401, 403: return .failed(DirectStudyError.rejectedKey(provider).errorDescription ?? "")
        default: return .failed("\(provider.title) refused the \(what) (HTTP \(status)\(Self.reason(body).map { ": " + $0 } ?? "")).")
        }
    }

    /// Why a request was refused, when the answer says (a bare JSON string, or a problem's detail or title).
    static func reason(_ body: Data) -> String? {
        let value = try? JSONSerialization.jsonObject(with: body, options: [.fragmentsAllowed])
        let row = value as? [String: Any]
        let text = value as? String ?? row?["error_message"] as? String ?? row?["detail"] as? String ?? row?["title"] as? String
        return text.flatMap { $0.isEmpty ? nil : String($0.prefix(200)) }
    }

    /// The key works (Settings → Check).
    public func check() async throws {
        let (_, response) = try await session.data(for: DirectStudy.checkRequest(provider, key: key))
        try Self.checked(response, provider: provider)
    }
}
