import SwiftUI

enum AIProvider: String, CaseIterable, Codable, Identifiable, Sendable {
    case antigravity
    case claude
    case codex
    case cursor
    case grok
    case chrome
    case chatgpt

    var id: String { rawValue }

    var displayName: String {
        switch self {
        case .antigravity: return "Antigravity"
        case .claude: return "Claude"
        case .codex: return "Codex"
        case .cursor: return "Cursor"
        case .grok: return "Grok"
        case .chrome: return "Chrome"
        case .chatgpt: return "ChatGPT"
        }
    }

    var shortLabel: String {
        switch self {
        case .antigravity: return "AGY"
        case .claude: return "Claude"
        case .codex: return "Codex"
        case .cursor: return "Cursor"
        case .grok: return "Grok"
        case .chrome: return "Chrome"
        case .chatgpt: return "ChatGPT"
        }
    }

    var sfSymbol: String {
        switch self {
        case .antigravity: return "triangle.fill"
        case .claude: return "sun.max.fill"
        case .codex: return "hurricane"
        case .cursor: return "cube.fill"
        case .grok: return "sparkles"
        case .chrome: return "globe"
        case .chatgpt: return "bubble.left.and.bubble.right.fill"
        }
    }

    var macAppName: String {
        switch self {
        case .antigravity: return "Antigravity"
        case .claude: return "Claude"
        case .codex: return "ChatGPT"
        case .cursor: return "Cursor"
        case .grok: return "Grok Bot"
        case .chrome: return "Google Chrome"
        case .chatgpt: return "ChatGPT"
        }
    }

    var accentColor: Color {
        switch self {
        case .antigravity: return Color(red: 0.42, green: 0.67, blue: 1.0)
        case .claude: return Color(red: 0.92, green: 0.48, blue: 0.30)
        case .codex: return Color(red: 0.35, green: 0.85, blue: 0.68)
        case .cursor: return Color(red: 0.72, green: 0.62, blue: 1.0)
        case .grok: return Color(red: 0.95, green: 0.78, blue: 0.30)
        case .chrome: return Color(red: 0.45, green: 0.82, blue: 0.45)
        case .chatgpt: return Color(red: 0.25, green: 0.78, blue: 0.62)
        }
    }
}

enum PanelWidthMode: String, Codable, Sendable {
    case wide
    case compact

    var targetRatio: CGFloat {
        switch self {
        case .wide: return 0.48
        case .compact: return 0.24
        }
    }

    var fallbackWidth: CGFloat {
        switch self {
        case .wide: return 700
        case .compact: return 344
        }
    }
}

enum PStackMode: String, CaseIterable, Codable, Identifiable, Sendable {
    case design = "設計"
    case research = "調査"
    case implement = "実装"
    case review = "レビュー"

    var id: String { rawValue }
}

enum SeatStatus: String, Codable, Sendable {
    case idle
    case running
    case waitingHuman
    case done
    case error
}

struct SeatThread: Identifiable, Codable, Sendable {
    let id: String
    let provider: AIProvider
    let role: String
    let title: String
    let repoName: String
    let status: SeatStatus
    let updatedAgo: String
    let isSubthread: Bool
    let summary: String
    var windowHint: String? = nil
    var threadRef: String? = nil
}

struct RoundtableSession: Identifiable, Codable, Sendable {
    let id: String
    let slug: String
    let title: String
    let repos: [String]
    let mode: PStackMode
    let phaseLabel: String
    let gateReason: String?
    let threads: [SeatThread]
}

struct ProviderUsage: Identifiable, Codable, Sendable {
    let id: String
    let provider: AIProvider
    let usedPercent: Int
    let remainingLabel: String
    let resetAtLabel: String
}

struct DeckState: Codable, Sendable {
    var selectedProviderFilter: AIProvider?
    var selectedRepoFilter: String
    var activeSessionId: String
    var sessions: [RoundtableSession]
    var usages: [ProviderUsage]
    var usageExpanded: Bool
    var bridgeConnected: Bool
    var magnetStatusText: String

    // v2 UI state (defaults keep backward compatibility with Python bridge JSON)
    var activeRightProvider: AIProvider = .antigravity
    var selectedChromeProfile: String = "Default"
    var widthMode: PanelWidthMode = .wide
    var aelStatusLabel: String = "AEL: 検証待機"

    enum CodingKeys: String, CodingKey {
        case selectedProviderFilter, selectedRepoFilter, activeSessionId, sessions, usages
        case usageExpanded, bridgeConnected, magnetStatusText
        case activeRightProvider, selectedChromeProfile, widthMode, aelStatusLabel
    }

    init(
        selectedProviderFilter: AIProvider?,
        selectedRepoFilter: String,
        activeSessionId: String,
        sessions: [RoundtableSession],
        usages: [ProviderUsage],
        usageExpanded: Bool,
        bridgeConnected: Bool,
        magnetStatusText: String,
        activeRightProvider: AIProvider = .antigravity,
        selectedChromeProfile: String = "Default",
        widthMode: PanelWidthMode = .wide,
        aelStatusLabel: String = "AEL: 検証待機"
    ) {
        self.selectedProviderFilter = selectedProviderFilter
        self.selectedRepoFilter = selectedRepoFilter
        self.activeSessionId = activeSessionId
        self.sessions = sessions
        self.usages = usages
        self.usageExpanded = usageExpanded
        self.bridgeConnected = bridgeConnected
        self.magnetStatusText = magnetStatusText
        self.activeRightProvider = activeRightProvider
        self.selectedChromeProfile = selectedChromeProfile
        self.widthMode = widthMode
        self.aelStatusLabel = aelStatusLabel
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.selectedProviderFilter = try c.decodeIfPresent(AIProvider.self, forKey: .selectedProviderFilter)
        self.selectedRepoFilter = try c.decodeIfPresent(String.self, forKey: .selectedRepoFilter) ?? "すべてのリポジトリ"
        self.activeSessionId = try c.decodeIfPresent(String.self, forKey: .activeSessionId) ?? ""
        self.sessions = try c.decodeIfPresent([RoundtableSession].self, forKey: .sessions) ?? []
        self.usages = try c.decodeIfPresent([ProviderUsage].self, forKey: .usages) ?? []
        self.usageExpanded = try c.decodeIfPresent(Bool.self, forKey: .usageExpanded) ?? false
        self.bridgeConnected = try c.decodeIfPresent(Bool.self, forKey: .bridgeConnected) ?? true
        self.magnetStatusText = try c.decodeIfPresent(String.self, forKey: .magnetStatusText) ?? "右スナップ待機中"
        self.activeRightProvider = try c.decodeIfPresent(AIProvider.self, forKey: .activeRightProvider) ?? .antigravity
        self.selectedChromeProfile = try c.decodeIfPresent(String.self, forKey: .selectedChromeProfile) ?? "Default"
        self.widthMode = try c.decodeIfPresent(PanelWidthMode.self, forKey: .widthMode) ?? .wide
        self.aelStatusLabel = try c.decodeIfPresent(String.self, forKey: .aelStatusLabel) ?? "AEL: 検証待機"
    }

    var activeSession: RoundtableSession? {
        sessions.first(where: { $0.id == activeSessionId }) ?? sessions.first
    }

    static func fixture(_ name: String) -> DeckState {
        let baseUsages: [ProviderUsage] = [
            ProviderUsage(id: "u-agy", provider: .antigravity, usedPercent: 5, remainingLabel: "95% 残", resetAtLabel: "あと 4h 20m"),
            ProviderUsage(id: "u-claude", provider: .claude, usedPercent: 38, remainingLabel: "62% 残", resetAtLabel: "あと 1h 45m"),
            ProviderUsage(id: "u-codex", provider: .codex, usedPercent: 15, remainingLabel: "85% 残", resetAtLabel: "あと 3h 10m"),
            ProviderUsage(id: "u-cursor", provider: .cursor, usedPercent: 22, remainingLabel: "78% 残", resetAtLabel: "今月末"),
            ProviderUsage(id: "u-grok", provider: .grok, usedPercent: 12, remainingLabel: "88% 残", resetAtLabel: "あと 52m")
        ]

        let mainThreads: [SeatThread] = [
            SeatThread(id: "t1", provider: .antigravity, role: "司令塔・統合", title: "Roundtable Deck ワイド2カラム＆折り紙タブ設計", repoName: "ai-round-table", status: .running, updatedAgo: "1m", isSubthread: false, summary: "左48%ワークスペース＋右52%仮想タブスタックの座標同期を確認中"),
            SeatThread(id: "t2", provider: .claude, role: "構造設計", title: "1セッション×複数リポのSSOT＆AEL境界設計", repoName: "nexus_ai", status: .done, updatedAgo: "3m", isSubthread: false, summary: "採用 Spec vN を .ael/ 制約へ落とし ael check で決定論検証する構成を提案"),
            SeatThread(id: "t3", provider: .codex, role: "並列実装", title: "常駐HTTPブリッジ＆neku_modeロール展開実装", repoName: "ai-round-table", status: .running, updatedAgo: "2m", isSubthread: false, summary: "worktree/deck-mvp にてヘッドレス E2E テストを実行中"),
            SeatThread(id: "t4", provider: .cursor, role: "UI・リファクタ", title: "↳ btw: Chrome プロファイル切替とキーボード操作", repoName: "ai-round-table", status: .waitingHuman, updatedAgo: "5m", isSubthread: true, summary: "Profile 1 / Profile 2 の右側スナップ挙動の採否待ち"),
            SeatThread(id: "t5", provider: .grok, role: "逆張りレビュー", title: "AX権限なし縮退と送達不明時の安全停止チェック", repoName: "nexus_ai", status: .done, updatedAgo: "6m", isSubthread: false, summary: "delivery-unknown での自動再送禁止ルールを確認済み")
        ]

        let gateReason: String? = (name == "decision_gate")
            ? "Claude（.ael/ 静的制約必須）と Cursor（軽量 JSON Schema のみ）で設計が分岐しています。採用案を選んでください。"
            : nil

        let session1 = RoundtableSession(
            id: "sess-1",
            slug: "roundtable-deck-mvp",
            title: "AI Round Table 統合開発",
            repos: ["ai-round-table", "nexus_ai"],
            mode: name == "parallel_running" ? .implement : .design,
            phaseLabel: name == "decision_gate" ? "判断ゲート待ち" : "合議・並列進行中",
            gateReason: gateReason,
            threads: mainThreads
        )

        let session2 = RoundtableSession(
            id: "sess-2",
            slug: "kindle-markdown",
            title: "Kindle→Markdown 自動化",
            repos: ["kindle_to_markdown"],
            mode: .implement,
            phaseLabel: "撮影ジョブ稼働中",
            gateReason: nil,
            threads: [
                SeatThread(id: "t6", provider: .codex, role: "実装", title: "OCR 出力の章見出し補正", repoName: "kindle_to_markdown", status: .running, updatedAgo: "4m", isSubthread: false, summary: "ページ境界の結合ルールを検証中")
            ]
        )

        let session3 = RoundtableSession(
            id: "sess-3",
            slug: "memory-graph-mcp",
            title: "nexus-memory-graph 連携",
            repos: ["ai-round-table", "nexus-memory-graph"],
            mode: .research,
            phaseLabel: "調査完了",
            gateReason: nil,
            threads: [
                SeatThread(id: "t7", provider: .antigravity, role: "調査", title: "MCP 3秒 Fail-Open 読取り契約", repoName: "nexus-memory-graph", status: .done, updatedAgo: "18m", isSubthread: false, summary: "未起動時も円卓コア継続を確認")
            ]
        )

        return DeckState(
            selectedProviderFilter: nil,
            selectedRepoFilter: "すべてのリポジトリ",
            activeSessionId: "sess-1",
            sessions: [session1, session2, session3],
            usages: baseUsages,
            usageExpanded: (name == "usage_expanded"),
            bridgeConnected: true,
            magnetStatusText: "右スナップ待機中",
            activeRightProvider: .antigravity,
            selectedChromeProfile: "Default",
            widthMode: (name == "compact") ? .compact : .wide,
            aelStatusLabel: "AEL: check 準備済"
        )
    }
}
