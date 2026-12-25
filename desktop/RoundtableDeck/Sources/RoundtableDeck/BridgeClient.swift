import Foundation

struct BridgeDispatchPayload: Codable, Sendable {
    let topicSlug: String
    let mode: String
    let prompt: String
    let providers: [String]
    var dryRun: Bool = true
    var idempotencyKey: String? = nil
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
}
