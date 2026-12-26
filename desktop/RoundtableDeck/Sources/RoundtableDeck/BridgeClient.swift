import Foundation

struct BridgeDispatchPayload: Codable, Sendable {
    let topicSlug: String
    let mode: String
    let prompt: String
    let providers: [String]
    var dryRun: Bool = true
    var idempotencyKey: String? = nil
    var reviewedDigest: String? = nil
}

struct BridgeDispatchPreview: Codable, Sendable {
    struct Recipient: Codable, Sendable {
        let provider: String
        let threadRef: String?
        let instruction: String
    }

    let recipients: [Recipient]
    let reviewedDigest: String
}

struct BridgeDispatchResult: Codable, Sendable {
    let ok: Bool
    let message: String
}

struct BridgeAdoptPayload: Codable, Sendable {
    let topicSlug: String
    let text: String
    let reason: String
    let rejectedAlternatives: [String]
    let constraints: [String]
}

struct BridgeLearnPayload: Codable, Sendable {
    let topicSlug: String
    let cardId: String
    let title: String
    let status: String
    let memo: String
}

struct BridgeHandoffPayload: Codable, Sendable {
    let topicSlug: String
    let targetRepo: String
    let worktreeBranch: String
    let provider: String
    let allowedScope: String
    let acceptanceCriteria: [String]
}

struct BridgeHandoffResponse: Codable, Sendable {
    let ok: Bool
    var handoffPrompt: String? = nil
}

struct BridgeImplResultPayload: Codable, Sendable {
    let topicSlug: String
    let handoffId: String
    let summary: String
    let evidence: String
    let commitSha: String
}

struct BridgeRelayRoundResponse: Codable, Sendable {
    let ok: Bool
    var relay: RelayBody? = nil

    struct RelayBody: Codable, Sendable {
        let round: Int
        let packets: [RelayPacket]
    }

    struct RelayPacket: Codable, Sendable {
        let provider: String
        let round: Int
        let instruction: String
    }
}

struct BridgeCreateTopicPayload: Codable, Sendable {
    let slug: String
    let title: String
    let repos: [RepoSpecItem]
    let providers: [String]
}

struct BridgeRelayRoundPayload: Codable, Sendable {
    let topicSlug: String
    let focusPrompt: String
    let providers: [String]
    let quotedOpinions: [[String: String]]
}

struct BridgeBindSeatPayload: Codable, Sendable {
    let topicSlug: String
    let seatId: String?
    let provider: String
    let threadRef: String
    let windowHint: String?
    let title: String?
}

struct BridgeCollectPayload: Codable, Sendable {
    let topicSlug: String
}

struct BridgeConsensusEvaluatePayload: Codable, Sendable {
    let topicSlug: String
    var allowAutoAdopt: Bool = false
    var openConflict: Bool = false
    var conflictKind: String? = nil
}

struct BridgeConsensusEvaluateResponse: Codable, Sendable {
    let ok: Bool
    let consensus: ConsensusSummaryItem
}

struct BridgeConflictOpenPayload: Codable, Sendable {
    let topicSlug: String
    let title: String
    let conflictKind: String
}

struct BridgeConflictPrototypePayload: Codable, Sendable {
    let conflictId: String
    let protoId: String
    let label: String
    let owner: String
    let passed: Bool
    let score: Double
    var latencyMs: Double? = nil
    var notes: String = ""
}

struct BridgeConflictResolvePayload: Codable, Sendable {
    let conflictId: String
    let strategy: String
    let winnerId: String
    let rationale: String
    let decidedByType: String
    let decidedById: String
}

struct BridgeAskQuestionPayload: Codable, Sendable {
    let topicSlug: String
    let fromActorType: String
    let fromActorId: String
    let toActorId: String
    let questionText: String
    let blocking: Bool
}

struct BridgeAnswerQuestionPayload: Codable, Sendable {
    let questionId: String
    let answerText: String
    let answeredByType: String
    let answeredById: String
}

struct BridgePromoteIdeaPayload: Codable, Sendable {
    let ideaId: String
    let newTopicSlug: String
    let newTopicTitle: String
}

struct BridgeEmptyPayload: Codable, Sendable {}

struct BridgeDiscoverResponse: Codable, Sendable {
    let ok: Bool
    let sessions: [DiscoveredSession]
}

struct BridgeSimpleResult: Codable, Sendable {
    let ok: Bool
}

struct BridgeAdaptersResponse: Codable, Sendable {
    let ok: Bool
    let adapters: [AdapterSummary]

    struct AdapterSummary: Codable, Sendable {
        let provider: String
        let tier: Int
        let available: Bool
        let transport: String
    }
}

final class BridgeClient: Sendable {
    let baseURL: URL
    let authToken: String?

    init(
        baseURLString: String = "http://127.0.0.1:8765",
        authToken: String? = ProcessInfo.processInfo.environment["ROUNDTABLE_DECK_TOKEN"]
    ) {
        self.baseURL = URL(string: baseURLString) ?? URL(string: "http://127.0.0.1:8765")!
        let trimmed = authToken?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        self.authToken = trimmed.isEmpty ? nil : trimmed
    }

    private func applyHeaders(_ req: inout URLRequest, isJSONPost: Bool = false) {
        if let token = authToken {
            req.setValue(token, forHTTPHeaderField: "X-Roundtable-Token")
        }
        if isJSONPost {
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
    }

    private func decodeErrorMessage(data: Data, fallback: String) -> String {
        if let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
           let msg = obj["message"] as? String, !msg.isEmpty {
            return msg
        }
        return fallback
    }

    func fetchState(activeSlug: String? = nil) async -> DeckState? {
        var comps = URLComponents(url: baseURL.appendingPathComponent("api/state"), resolvingAgainstBaseURL: false)
        if let slug = activeSlug?.trimmingCharacters(in: .whitespacesAndNewlines), !slug.isEmpty {
            comps?.queryItems = [URLQueryItem(name: "active_slug", value: slug)]
        }
        guard let url = comps?.url else { return nil }
        var req = URLRequest(url: url)
        req.timeoutInterval = 2.0
        applyHeaders(&req)
        do {
            let (data, resp) = try await URLSession.shared.data(for: req)
            guard let http = resp as? HTTPURLResponse, http.statusCode == 200 else { return nil }
            return try JSONDecoder().decode(DeckState.self, from: data)
        } catch {
            return nil
        }
    }

    func fetchTopicDetail(slug: String) async -> TopicDetailResponse? {
        var comps = URLComponents(url: baseURL.appendingPathComponent("api/topic-detail"), resolvingAgainstBaseURL: false)
        comps?.queryItems = [URLQueryItem(name: "slug", value: slug)]
        guard let url = comps?.url else { return nil }
        var req = URLRequest(url: url)
        req.timeoutInterval = 3.0
        applyHeaders(&req)
        do {
            let (data, resp) = try await URLSession.shared.data(for: req)
            guard let http = resp as? HTTPURLResponse, http.statusCode == 200 else { return nil }
            return try JSONDecoder().decode(TopicDetailResponse.self, from: data)
        } catch {
            return nil
        }
    }

    func fetchAdapters() async -> BridgeAdaptersResponse? {
        let url = baseURL.appendingPathComponent("api/adapters")
        var req = URLRequest(url: url)
        req.timeoutInterval = 2.0
        applyHeaders(&req)
        do {
            let (data, resp) = try await URLSession.shared.data(for: req)
            guard let http = resp as? HTTPURLResponse, http.statusCode == 200 else { return nil }
            return try JSONDecoder().decode(BridgeAdaptersResponse.self, from: data)
        } catch {
            return nil
        }
    }

    func discoverSessions(repo: String? = nil) async -> [DiscoveredSession] {
        var comps = URLComponents(url: baseURL.appendingPathComponent("api/discover-sessions"), resolvingAgainstBaseURL: false)
        var items = [URLQueryItem(name: "limit", value: "25")]
        if let repo = repo, !repo.isEmpty {
            items.append(URLQueryItem(name: "repo", value: repo))
        }
        comps?.queryItems = items
        guard let url = comps?.url else { return [] }
        var req = URLRequest(url: url)
        req.timeoutInterval = 3.0
        applyHeaders(&req)
        do {
            let (data, resp) = try await URLSession.shared.data(for: req)
            guard let http = resp as? HTTPURLResponse, http.statusCode == 200 else { return [] }
            let decoded = try JSONDecoder().decode(BridgeDiscoverResponse.self, from: data)
            return decoded.sessions
        } catch {
            return []
        }
    }

    /// 実送信の前に人が確かめる宛先と全文を取る。何も書き込まず、何も送らない。
    func previewDispatch(_ payload: BridgeDispatchPayload) async -> BridgeDispatchPreview? {
        var req = URLRequest(url: baseURL.appendingPathComponent("api/dispatch-preview"))
        req.httpMethod = "POST"
        req.timeoutInterval = 4.0
        applyHeaders(&req, isJSONPost: true)
        do {
            req.httpBody = try JSONEncoder().encode(payload)
            let (data, resp) = try await URLSession.shared.data(for: req)
            guard let http = resp as? HTTPURLResponse, http.statusCode == 200 else { return nil }
            return try JSONDecoder().decode(BridgeDispatchPreview.self, from: data)
        } catch {
            return nil
        }
    }

    func dispatch(_ payload: BridgeDispatchPayload) async -> BridgeDispatchResult {
        let url = baseURL.appendingPathComponent("api/dispatch")
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.timeoutInterval = 4.0
        applyHeaders(&req, isJSONPost: true)
        do {
            req.httpBody = try JSONEncoder().encode(payload)
            let (data, resp) = try await URLSession.shared.data(for: req)
            guard let http = resp as? HTTPURLResponse, (200..<300).contains(http.statusCode) else {
                return BridgeDispatchResult(ok: false, message: decodeErrorMessage(data: data, fallback: "ブリッジ応答エラー"))
            }
            return try JSONDecoder().decode(BridgeDispatchResult.self, from: data)
        } catch {
            return BridgeDispatchResult(ok: false, message: "ブリッジ未接続（ローカル待機）")
        }
    }

    func postSimple<T: Encodable>(path: String, payload: T) async -> Bool {
        let url = baseURL.appendingPathComponent(path)
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.timeoutInterval = 4.0
        applyHeaders(&req, isJSONPost: true)
        do {
            req.httpBody = try JSONEncoder().encode(payload)
            let (data, resp) = try await URLSession.shared.data(for: req)
            guard let http = resp as? HTTPURLResponse, (200..<300).contains(http.statusCode) else { return false }
            let decoded = try JSONDecoder().decode(BridgeSimpleResult.self, from: data)
            return decoded.ok
        } catch {
            return false
        }
    }

    func searchMemory(query: String, topicSlug: String? = nil, actorType: String? = nil) async -> MemorySearchResponse? {
        var comps = URLComponents(url: baseURL.appendingPathComponent("api/memory/search"), resolvingAgainstBaseURL: false)
        var items = [URLQueryItem(name: "q", value: query)]
        if let slug = topicSlug, !slug.isEmpty {
            items.append(URLQueryItem(name: "topic", value: slug))
        }
        if let at = actorType, !at.isEmpty, at != "all" {
            items.append(URLQueryItem(name: "actor_type", value: at))
        }
        comps?.queryItems = items
        if let rawQ = comps?.percentEncodedQuery {
            comps?.percentEncodedQuery = rawQ.replacingOccurrences(of: "+", with: "%2B")
        }
        guard let url = comps?.url else { return nil }
        var req = URLRequest(url: url)
        req.timeoutInterval = 3.0
        applyHeaders(&req)
        do {
            let (data, resp) = try await URLSession.shared.data(for: req)
            guard let http = resp as? HTTPURLResponse, http.statusCode == 200 else { return nil }
            return try JSONDecoder().decode(MemorySearchResponse.self, from: data)
        } catch {
            return nil
        }
    }

    func evaluateConsensus(_ payload: BridgeConsensusEvaluatePayload) async -> ConsensusSummaryItem? {
        let url = baseURL.appendingPathComponent("api/consensus/evaluate")
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.timeoutInterval = 4.0
        applyHeaders(&req, isJSONPost: true)
        do {
            req.httpBody = try JSONEncoder().encode(payload)
            let (data, resp) = try await URLSession.shared.data(for: req)
            guard let http = resp as? HTTPURLResponse, (200..<300).contains(http.statusCode) else { return nil }
            return try JSONDecoder().decode(BridgeConsensusEvaluateResponse.self, from: data).consensus
        } catch {
            return nil
        }
    }

    func postHandoffImpl(_ payload: BridgeHandoffPayload) async -> BridgeHandoffResponse? {
        let url = baseURL.appendingPathComponent("api/handoff-impl")
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.timeoutInterval = 4.0
        applyHeaders(&req, isJSONPost: true)
        do {
            req.httpBody = try JSONEncoder().encode(payload)
            let (data, resp) = try await URLSession.shared.data(for: req)
            guard let http = resp as? HTTPURLResponse, (200..<300).contains(http.statusCode) else { return nil }
            return try JSONDecoder().decode(BridgeHandoffResponse.self, from: data)
        } catch {
            return nil
        }
    }

    func postRelayRound(_ payload: BridgeRelayRoundPayload) async -> BridgeRelayRoundResponse? {
        let url = baseURL.appendingPathComponent("api/relay-round")
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.timeoutInterval = 4.0
        applyHeaders(&req, isJSONPost: true)
        do {
            req.httpBody = try JSONEncoder().encode(payload)
            let (data, resp) = try await URLSession.shared.data(for: req)
            guard let http = resp as? HTTPURLResponse, (200..<300).contains(http.statusCode) else { return nil }
            return try JSONDecoder().decode(BridgeRelayRoundResponse.self, from: data)
        } catch {
            return nil
        }
    }

    func postJSON(path: String, object: [String: Any]) async -> [String: Any]? {
        let url = baseURL.appendingPathComponent(path)
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.timeoutInterval = 4.0
        applyHeaders(&req, isJSONPost: true)
        do {
            req.httpBody = try JSONSerialization.data(withJSONObject: object)
            let (data, resp) = try await URLSession.shared.data(for: req)
            guard let http = resp as? HTTPURLResponse, (200..<300).contains(http.statusCode) else { return nil }
            return try JSONSerialization.jsonObject(with: data) as? [String: Any]
        } catch {
            return nil
        }
    }
}
