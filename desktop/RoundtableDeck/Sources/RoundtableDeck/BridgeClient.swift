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

final class BridgeClient: Sendable {
    let baseURL: URL

    init(baseURLString: String = "http://127.0.0.1:8765") {
        self.baseURL = URL(string: baseURLString) ?? URL(string: "http://127.0.0.1:8765")!
    }

    func fetchState() async -> DeckState? {
        let url = baseURL.appendingPathComponent("api/state")
        var req = URLRequest(url: url)
        req.timeoutInterval = 1.5
        do {
            let (data, resp) = try await URLSession.shared.data(for: req)
            guard let http = resp as? HTTPURLResponse, http.statusCode == 200 else { return nil }
            return try JSONDecoder().decode(DeckState.self, from: data)
        } catch {
            return nil
        }
    }

    func dispatch(_ payload: BridgeDispatchPayload) async -> BridgeDispatchResult {
        let url = baseURL.appendingPathComponent("api/dispatch")
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.timeoutInterval = 3.0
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
}
