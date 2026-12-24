import XCTest
@testable import PudgeCore

/// Jiten and jpdb asked by the iPhone itself (the user's key) while the Mac is away. Invented
/// words in the providers' real shapes (Jiten's WordDto as in tests/test_v27_ui_and_workers.py).
final class DirectStudyTests: XCTestCase {
    private let powder: [String: Any] = [
        "wordId": 1504770,
        "mainReading": ["text": "粉[こな]", "readingIndex": 0, "readingType": 0],
        "alternativeReadings": [
            ["text": "粉", "readingIndex": 0, "readingType": 0],
            ["text": "こな", "readingIndex": 1, "readingType": 1, "frequencyRank": 900],
        ],
        "definitions": [["meanings": ["powder", "flour"]], ["meanings": ["dust"]]],
    ]

    private func json(_ value: Any) -> Data { try! JSONSerialization.data(withJSONObject: value) }

    func testAJitenWordReadsLikeTheMacShowsIt() throws {
        let detail = try DirectStudy.jitenWord(json(powder), wordId: 1504770, readingIndex: 0, surface: "粉", states: ["mature", "due"])
        XCTAssertEqual(detail.meanings, ["powder, flour", "dust"])
        XCTAssertEqual(detail.readings, ["粉[こな]", "粉", "こな"])
        XCTAssertEqual(detail.reading, "こな")  // the kana of 粉[こな], as on the Mac
        XCTAssertEqual(detail.spelling, "粉")
        XCTAssertEqual(detail.state, 2)  // due first
        XCTAssertEqual(detail.stateLabel, "Due")
        XCTAssertTrue(detail.complete)
        XCTAssertNil(detail.frequencyRank)  // only the other reading has one
        let kana = try DirectStudy.jitenWord(json(powder), wordId: 1504770, readingIndex: 1, surface: "こな", states: ["mastered"])
        XCTAssertEqual(kana.frequencyRank, 900)
        XCTAssertEqual(kana.state, 3)
        XCTAssertEqual(kana.stateLabel, "Mastered")
        let unknown = try DirectStudy.jitenWord(json(["data": powder]), wordId: 1504770, readingIndex: 0, surface: "粉", states: nil)
        XCTAssertEqual(unknown.state, 0)
        XCTAssertEqual(unknown.stateLabel, "New")
        XCTAssertEqual(unknown.meanings.count, 2)
    }

    func testJitenStatesAreNumbersOrNames() {
        XCTAssertEqual(DirectStudy.jitenStates([2, 4]), ["mature", "due"])
        XCTAssertEqual(DirectStudy.jitenStates(["Mature", "NeverForget", "0"]), ["mature", "never-forget", "new"])
        XCTAssertNil(DirectStudy.jitenStates(["state": 1]))
    }

    func testJitenSaysWhichDecksAWordIsIn() throws {
        let inside = try XCTUnwrap(DirectStudy.jitenLookup(json(["result": [[0]], "decks": [[12]]])))
        XCTAssertEqual(inside.states, ["new"])
        XCTAssertEqual(inside.inDeck, true)
        XCTAssertEqual(DirectStudy.jitenLookup(json(["result": [[0]], "decks": [[]]]))?.inDeck, false)
        // Decks left out: not known, never "in no deck".
        let silent = try XCTUnwrap(DirectStudy.jitenLookup(json(["result": [[1]]])))
        XCTAssertEqual(silent.states, ["young"])
        XCTAssertNil(silent.inDeck)
        XCTAssertNil(DirectStudy.jitenLookup(json(["error_message": "no"])))
    }

    func testAnAddedWordGoesToTheDeckLikeFromTheMac() throws {
        let jiten = try XCTUnwrap(DirectStudy.addRequest(.jiten, key: "k1", wordId: 7, readingIndex: 2, deckId: "12", sentence: "猫が好きだ。", surface: "猫"))
        XCTAssertEqual(jiten.url?.absoluteString, "https://api.jiten.moe/api/srs/study-decks/12/words")
        let body = try JSONSerialization.jsonObject(with: jiten.httpBody!) as! [String: Any]
        XCTAssertEqual(body["wordId"] as? Int, 7)
        XCTAssertEqual(body["readingIndex"] as? Int, 2)
        XCTAssertEqual(body["occurrences"] as? Int, 1)
        XCTAssertEqual(body["sentence"] as? String, "猫が好きだ。")
        XCTAssertNil(DirectStudy.addRequest(.jiten, key: "k1", wordId: 7, readingIndex: 2, deckId: "", sentence: "", surface: ""))
        let jpdb = try XCTUnwrap(DirectStudy.addRequest(.jpdb, key: "k2", wordId: 7, readingIndex: 2, deckId: "", sentence: "", surface: ""))
        let jpdbBody = try JSONSerialization.jsonObject(with: jpdb.httpBody!) as! [String: Any]
        XCTAssertEqual(jpdbBody["id"] as? String, "forq")
        XCTAssertEqual(jpdbBody["vocabulary"] as? [[Int]], [[7, 2]])
        let sentence = try XCTUnwrap(DirectStudy.sentenceRequest(.jiten, key: "k1", wordId: 7, readingIndex: 2, sentence: "猫が好きだ。", surface: "猫"))
        XCTAssertEqual(sentence.url?.absoluteString, "https://api.jiten.moe/api/user/example-sentences/7/2")
        XCTAssertEqual((try JSONSerialization.jsonObject(with: sentence.httpBody!) as! [String: Any])["text"] as? String, "**猫**が好きだ。")
        XCTAssertNil(DirectStudy.sentenceRequest(.jiten, key: "k1", wordId: 7, readingIndex: 2, sentence: "犬だ。", surface: "猫"))
    }

    func testALongSentenceIsCutAroundTheWordAsOnTheMac() {
        // The same case as tests/test_manga_extras_fixes.py.
        let long = String(repeating: "い", count: 150) + "猫" + String(repeating: "い", count: 149)
        let marked = String(repeating: "い", count: 72) + "**猫**" + String(repeating: "い", count: 73)
        XCTAssertEqual(DirectStudy.markedSentence(long, surface: "猫"), marked)
        XCTAssertEqual(DirectStudy.deckSentence(long, surface: "猫"), marked.replacingOccurrences(of: "**", with: ""))
        XCTAssertEqual(DirectStudy.deckSentence(long, surface: "犬"), String(repeating: "い", count: 150))
        XCTAssertNil(DirectStudy.deckSentence("", surface: "猫"))
    }

    func testAJpdbWordWithItsCardState() throws {
        let row: [Any] = [1234, 5, 77, "粉", "こな", 900, ["powder", ["flour", "meal"]], ["known"], 3, NSNull(), ["n"]]
        let known = try DirectStudy.jpdbWord(json(["vocabulary_info": [row]]), wordId: 1234, readingIndex: 5, surface: "粉")
        XCTAssertEqual(known.detail.meanings, ["powder", "flour; meal"])
        XCTAssertEqual(known.detail.state, 3)
        XCTAssertEqual(known.detail.frequencyRank, 900)
        XCTAssertEqual(known.inDeck, true)
        XCTAssertEqual(known.states, ["known"])
        let outside: [Any] = [1234, 5, 77, "粉", "こな", NSNull(), [], NSNull(), NSNull(), NSNull(), []]
        let notInDeck = try DirectStudy.jpdbWord(json(["vocabulary_info": [outside]]), wordId: 1234, readingIndex: 5, surface: "粉")
        XCTAssertEqual(notInDeck.inDeck, false)
        XCTAssertEqual(notInDeck.detail.state, 0)
        XCTAssertThrowsError(try DirectStudy.jpdbWord(json(["vocabulary_info": [NSNull()]]), wordId: 1234, readingIndex: 5, surface: "粉"))
        // Another word than asked is never shown as this one.
        XCTAssertThrowsError(try DirectStudy.jpdbWord(json(["vocabulary_info": [row]]), wordId: 9, readingIndex: 5, surface: "粉"))
    }

    func testRequestsCarryTheKeyTheirWay() throws {
        let info = DirectStudy.wordRequest(.jiten, key: "k1", wordId: 7, readingIndex: 2)
        XCTAssertEqual(info.url?.absoluteString, "https://api.jiten.moe/api/vocabulary/7/2/info")
        XCTAssertEqual(info.value(forHTTPHeaderField: "Authorization"), "ApiKey k1")
        let lookup = DirectStudy.wordRequest(.jpdb, key: "k2", wordId: 7, readingIndex: 2)
        XCTAssertEqual(lookup.url?.absoluteString, "https://jpdb.io/api/v1/lookup-vocabulary")
        XCTAssertEqual(lookup.value(forHTTPHeaderField: "Authorization"), "Bearer k2")
        let body = try JSONSerialization.jsonObject(with: lookup.httpBody!) as! [String: Any]
        XCTAssertEqual(body["list"] as? [[Int]], [[7, 2]])
        XCTAssertEqual(body["fields"] as? [String], DirectStudy.jpdbFields)
        let jiten = DirectStudy.reviewRequest(.jiten, key: "k1", wordId: 7, readingIndex: 2, wire: "3", attemptId: "a1")
        let jitenBody = try JSONSerialization.jsonObject(with: jiten.httpBody!) as! [String: Any]
        XCTAssertEqual(jiten.url?.absoluteString, "https://api.jiten.moe/api/srs/review")
        XCTAssertEqual(jitenBody["rating"] as? Int, 3)
        XCTAssertEqual(jitenBody["clientRequestId"] as? String, "a1")
        let jpdb = DirectStudy.reviewRequest(.jpdb, key: "k2", wordId: 7, readingIndex: 2, wire: "okay", attemptId: "a1")
        let jpdbBody = try JSONSerialization.jsonObject(with: jpdb.httpBody!) as! [String: Any]
        XCTAssertEqual(jpdb.url?.absoluteString, "https://jpdb.io/api/v1/review")
        XCTAssertEqual(jpdbBody["vid"] as? Int, 7)
        XCTAssertEqual(jpdbBody["grade"] as? String, "okay")
    }

    func testGradesMapToTheProvidersOwn() {
        XCTAssertEqual(DirectStudy.wire("again", provider: .jiten), "1")
        XCTAssertEqual(DirectStudy.wire("pass", provider: .jiten), "3")
        XCTAssertEqual(DirectStudy.wire("something", provider: .jpdb), "something")
        XCTAssertEqual(DirectStudy.wire("good", provider: .jpdb), "okay")
        XCTAssertNil(DirectStudy.wire("something", provider: .jiten))
        XCTAssertEqual(DirectStudy.defaultGrades(.jpdb).map(\.id), ["nothing", "something", "hard", "okay", "easy"])
        XCTAssertEqual(DirectProvider(namespace: "jpdb"), .jpdb)
        XCTAssertEqual(DirectProvider(namespace: nil), .jiten)
    }

    func testAGradedWordsNewRowKeepsTheReadersMarks() {
        let row = DirectStudy.row(wordId: 7, readingIndex: 2, states: ["young"], inDeck: nil, provider: .jiten, keeping: 3 | (1 << 3))
        XCTAssertEqual(row.state, 1)
        XCTAssertEqual(row.flags & 3, 3)
        XCTAssertEqual((row.flags >> 3) & 15, 2)  // Jiten Young + 1
        XCTAssertEqual((row.flags >> 7) & 15, ReaderLook.wordStates.firstIndex(of: "young")! + 1)
        let known = DirectStudy.row(wordId: 7, readingIndex: 2, states: ["known"], inDeck: true, provider: .jpdb, keeping: 0)
        XCTAssertEqual(known.state, 3)
        XCTAssertEqual(known.flags & 4, 4)
        XCTAssertEqual(StudyToken(start: 0, end: 1, wordId: 7, readingIndex: 2, state: known.state, flags: known.flags).wordState, "mature")
        XCTAssertEqual(StudyToken(start: 0, end: 1, wordId: 7, readingIndex: 2, state: known.state, flags: known.flags).inDeck, true)
        // No word about its decks: what was known stays.
        let outside = DirectStudy.row(wordId: 7, readingIndex: 2, states: ["new"], inDeck: false, provider: .jiten, keeping: 3)
        let again = DirectStudy.row(wordId: 7, readingIndex: 2, states: ["new"], inDeck: nil, provider: .jiten, keeping: outside.flags)
        XCTAssertEqual(again, outside)
        XCTAssertEqual(StudyToken(start: 0, end: 1, wordId: 7, readingIndex: 2, state: again.state, flags: again.flags).wordState, "not_in_deck")
    }

    func testStudyOptionsSayWhichKeysTheMacHas() throws {
        let older = try JSONDecoder().decode(StudyOptions.self, from: json(["backend": "jiten", "decks": [], "deckId": "", "grades": [], "message": ""]))
        XCTAssertNil(older.namespace)
        XCTAssertNil(older.macKeys)
        let newer = try JSONDecoder().decode(StudyOptions.self, from: json([
            "backend": "jiten", "namespace": "jiten", "macKeys": ["jiten": "jiten:abc", "jpdb": ""],
            "decks": [], "deckId": "", "grades": [], "message": ""]))
        XCTAssertEqual(newer.macKeys?["jiten"], "jiten:abc")
        XCTAssertEqual(newer.macKeys?["jpdb"], "")
    }

    // MARK: Network

    private func client(_ provider: DirectProvider) -> DirectStudyClient {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [StubProtocol.self]
        return DirectStudyClient(provider: provider, key: "key", session: URLSession(configuration: configuration))
    }

    override func tearDown() { StubProtocol.answers = [:]; StubProtocol.seen = [] }

    func testAGradeIsSentOnceAndItsOutcomeIsKept() async {
        StubProtocol.answers = ["/api/srs/review": .status(200, Data("{}".utf8))]
        let ok = await client(.jiten).review(wordId: 7, readingIndex: 2, grade: "good", attemptId: "a1")
        XCTAssertEqual(ok, .confirmed)
        XCTAssertEqual(StubProtocol.seen, ["/api/srs/review"])
        StubProtocol.answers = ["/api/srs/review": .status(502, Data())]
        if case .unknown = await client(.jiten).review(wordId: 7, readingIndex: 2, grade: "good", attemptId: "a2") {} else { XCTFail("5xx is unknown") }
        StubProtocol.answers = ["/api/v1/review": .failure(URLError(.notConnectedToInternet))]
        if case .notSent = await client(.jpdb).review(wordId: 7, readingIndex: 2, grade: "okay", attemptId: "a3") {} else { XCTFail("offline is not sent") }
        StubProtocol.answers = ["/api/v1/review": .failure(URLError(.timedOut))]
        if case .unknown = await client(.jpdb).review(wordId: 7, readingIndex: 2, grade: "okay", attemptId: "a4") {} else { XCTFail("a timeout is unknown") }
        StubProtocol.answers = ["/api/v1/review": .status(403, Data())]
        if case .failed = await client(.jpdb).review(wordId: 7, readingIndex: 2, grade: "okay", attemptId: "a5") {} else { XCTFail("a refused key fails") }
        // Jiten saying no in a 200: refused, as on the Mac (not counted as a grade).
        StubProtocol.answers = ["/api/srs/review": .status(200, json(["error_message": "Card not found"]))]
        if case .failed = await client(.jiten).review(wordId: 7, readingIndex: 2, grade: "good", attemptId: "a6") {} else { XCTFail("an error answer is refused") }
    }

    func testAnAddIsSentOnceAndTheCardsSentenceAfterIt() async {
        StubProtocol.answers = ["/api/srs/study-decks/12/words": .status(200, Data()), "/api/user/example-sentences/7/2": .status(500, Data())]
        let ok = await client(.jiten).add(wordId: 7, readingIndex: 2, deckId: "12", sentence: "猫だ。", surface: "猫", cardSentence: true)
        XCTAssertEqual(ok, .confirmed)  // the sentence is extra: its failure does not undo the add
        XCTAssertEqual(StubProtocol.seen, ["/api/srs/study-decks/12/words", "/api/user/example-sentences/7/2"])
        StubProtocol.seen = []
        StubProtocol.answers = ["/api/srs/study-decks/12/words": .status(400, Data("\"Deck is not static\"".utf8))]
        let refused = await client(.jiten).add(wordId: 7, readingIndex: 2, deckId: "12", sentence: "猫だ。", surface: "猫", cardSentence: true)
        XCTAssertEqual(refused, .failed("Jiten refused the word (HTTP 400: Deck is not static)."))
        XCTAssertEqual(StubProtocol.seen, ["/api/srs/study-decks/12/words"])
        StubProtocol.answers = ["/api/srs/study-decks/12/words": .failure(URLError(.networkConnectionLost))]
        if case .unknown = await client(.jiten).add(wordId: 7, readingIndex: 2, deckId: "12", sentence: "", surface: "猫", cardSentence: false) {} else { XCTFail("a dropped connection is unknown") }
        StubProtocol.answers = ["/api/reader/lookup-vocabulary": .status(200, json(["result": [[0]], "decks": [[12]]]))]
        let inDeck = await client(.jiten).inDeck(7, 2)
        XCTAssertEqual(inDeck, true)
        StubProtocol.answers = [:]
        let silent = await client(.jiten).inDeck(7, 2)
        XCTAssertNil(silent)
    }

    func testRubyReadsAsKanaAndAWordWithoutReadingsIsNoCard() {
        XCTAssertEqual(DirectStudy.rubyKana("粉[こな]"), "こな")
        XCTAssertEqual(DirectStudy.rubyKana("1[いっ]カ[か]月[げつ]"), "いっかげつ")
        XCTAssertEqual(DirectStudy.rubyKana("お茶[ちゃ]"), "おちゃ")
        XCTAssertEqual(DirectStudy.rubyKana("こな"), "こな")
        XCTAssertThrowsError(try DirectStudy.jitenWord(json(["meanings": [["x"]]]), wordId: 1, readingIndex: 0, surface: "x", states: nil))
    }

    func testAJitenWordAsksItsStateToo() async throws {
        StubProtocol.answers = [
            "/api/vocabulary/1504770/0/info": .status(200, json(powder)),
            "/api/reader/lookup-vocabulary": .status(200, json(["result": [[1]], "decks": [[]]])),
        ]
        let word = try await client(.jiten).word(1504770, 0, surface: "粉")
        XCTAssertEqual(word.states, ["young"])
        XCTAssertEqual(word.inDeck, false)
        XCTAssertEqual(word.detail.inDeck, false)
        XCTAssertEqual(word.detail.state, 1)
        StubProtocol.answers = ["/api/vocabulary/9/0/info": .status(404, Data())]
        let missing = try await client(.jiten).word(9, 0, surface: "x")
        XCTAssertTrue(missing.detail.meanings.isEmpty && missing.detail.complete)
        StubProtocol.answers = ["/api/vocabulary/9/0/info": .status(401, Data())]
        do { _ = try await client(.jiten).word(9, 0, surface: "x"); XCTFail("a refused key throws") }
        catch { XCTAssertEqual(error as? DirectStudyError, .rejectedKey(.jiten)) }
    }
}

final class StubProtocol: URLProtocol {
    enum Answer { case status(Int, Data); case failure(URLError) }
    static var answers: [String: Answer] = [:]
    static var seen: [String] = []

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        let path = request.url?.path ?? ""
        Self.seen.append(path)
        switch Self.answers[path] ?? .status(404, Data()) {
        case .failure(let error):
            client?.urlProtocol(self, didFailWithError: error)
        case .status(let code, let data):
            let response = HTTPURLResponse(url: request.url!, statusCode: code, httpVersion: nil, headerFields: nil)!
            client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: data)
            client?.urlProtocolDidFinishLoading(self)
        }
    }
    override func stopLoading() {}
}
