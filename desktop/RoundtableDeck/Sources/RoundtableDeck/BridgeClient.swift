import Foundation

struct BridgeDispatchPayload: Codable, Sendable {
    let topicSlug: String
    let mode: String
    let prompt: String
    let providers: [String]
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
    let repos: [String]
    let providers: [String]
}

struct BridgeRelayRoundPayload: Codable, Sendable {
    let topicSlug: String
    let focusPrompt: String
    let providers: [String]
    let quotedOpinions: [[String: String]]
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

    init(baseURLString: String = "http://127.0.0.1:8765") {
        self.baseURL = URL(string: baseURLString) ?? URL(string: "http://127.0.0.1:8765")!
    }

    func fetchState() async -> DeckState? {
        let url = baseURL.appendingPathComponent("api/state")
        var req = URLRequest(url: url)
        req.timeoutInterval = 2.0
        do {
            let (data, resp) = try await URLSession.shared.data(for: req)
            guard let http = resp as? HTTPURLResponse, http.statusCode == 200 else { return nil }
            return try JSONDecoder().decode(DeckState.self, from: data)
        } catch {
            return nil
        }
    }

    func fetchAdapters() async -> BridgeAdaptersResponse? {
        let url = baseURL.appendingPathComponent("api/adapters")
        var req = URLRequest(url: url)
        req.timeoutInterval = 2.0
        do {
            let (data, resp) = try await URLSession.shared.data(for: req)
            guard let http = resp as? HTTPURLResponse, http.statusCode == 200 else { return nil }
            return try JSONDecoder().decode(BridgeAdaptersResponse.self, from: data)
        } catch {
            return nil
        }
    }

    func dispatch(_ payload: BridgeDispatchPayload) async -> BridgeDispatchResult {
        let url = baseURL.appendingPathComponent("api/dispatch")
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.timeoutInterval = 4.0
        do {
            req.httpBody = try JSONEncoder().encode(payload)
            let (data, resp) = try await URLSession.shared.data(for: req)
            guard let http = resp as? HTTPURLResponse, (200..<300).contains(http.statusCode) else {
                return BridgeDispatchResult(ok: false, message: "ブリッジ応答エラー")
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
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.timeoutInterval = 4.0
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
