import SwiftUI

enum AIProvider: String, CaseIterable, Codable, Identifiable, Sendable {
    case antigravity
    case claude
    case codex
    case cursor
    case grok
    case chatgpt

    var id: String { rawValue }

    var displayName: String {
        switch self {
        case .antigravity: return "Antigravity"
        case .claude: return "Claude"
        case .codex: return "Codex"
        case .cursor: return "Cursor"
        case .grok: return "Grok"
        case .chatgpt: return "ChatGPT"
        }
    }

    var shortCode: String {
        switch self {
        case .antigravity: return "A"
        case .claude: return "C"
        case .codex: return "X"
        case .cursor: return "Cu"
        case .grok: return "G"
        case .chatgpt: return "GP"
        }
    }

    var sfSymbol: String {
        switch self {
        case .antigravity: return "triangle.fill"
        case .claude: return "sun.max.fill"
        case .codex: return "hurricane"
        case .cursor: return "cube.fill"
        case .grok: return "sparkles"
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
        case .chatgpt: return Color(red: 0.25, green: 0.78, blue: 0.62)
        }
    }
}

enum PStackMode: String, CaseIterable, Codable, Identifiable, Sendable {
    case design = "設計"
    case research = "調査"
    case implement = "実装"
    case review = "レビュー"

    var id: String { rawValue }

    var pstackHint: String {
        switch self {
        case .design: return "sharpen → architect → interrogate"
        case .research: return "how + why → bro → teach"
        case .implement: return "poteto-mode (worktree) → interrogate"
        case .review: return "interrogate → adversary check"
        }
    }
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
            SeatThread(id: "t1", provider: .antigravity, role: "司令塔・統合", title: "Roundtable Deck 全体構成とマグネット連動", repoName: "ai-round-table", status: .running, updatedAgo: "1m", isSubthread: false, summary: "SwiftUI + AXUIElement の右スナップ設計案を出力中"),
            SeatThread(id: "t2", provider: .claude, role: "構造設計", title: "1セッション×複数リポのSSOT境界設計", repoName: "nexus_ai", status: .done, updatedAgo: "3m", isSubthread: false, summary: "外部 Git ROOT 分離＋Spec vN 不変版管理を提案"),
            SeatThread(id: "t3", provider: .codex, role: "並列実装", title: "ローカルHTTPブリッジ＆残量プローブ実装", repoName: "ai-round-table", status: .running, updatedAgo: "2m", isSubthread: false, summary: "worktree/bridge-api にて pytest 実行中"),
            SeatThread(id: "t4", provider: .cursor, role: "UI・リファクタ", title: "↳ btw: 利用上限バー展開とキーボード操作", repoName: "ai-round-table", status: .waitingHuman, updatedAgo: "5m", isSubthread: true, summary: "ショートカット案2件の採否待ち"),
            SeatThread(id: "t5", provider: .grok, role: "逆張りレビュー", title: "AX権限なし縮退と競合リスク点検", repoName: "nexus_ai", status: .done, updatedAgo: "6m", isSubthread: false, summary: "送達不明時の自動再送禁止ルールを確認済み")
        ]

        let gateReason: String? = (name == "decision_gate")
            ? "Claude（外部Git正本）と Cursor（ローカルSQLiteキャッシュ併用）で設計が分岐しています。採用案を選んでください。"
            : nil

        let phaseLabel: String = {
            switch name {
            case "decision_gate": return "判断ゲート待ち"
            case "parallel_running": return "4席 並列実行中"
            default: return "合議・並列進行中"
            }
        }()

        let session1 = RoundtableSession(
            id: "sess-1",
            slug: "roundtable-deck-mvp",
            title: "Roundtable Deck GUI 統合設計",
            repos: ["ai-round-table", "nexus_ai"],
            mode: name == "parallel_running" ? .implement : .design,
            phaseLabel: phaseLabel,
            gateReason: gateReason,
            threads: mainThreads
        )

        let session2 = RoundtableSession(
            id: "sess-2",
            slug: "memory-graph-mcp",
            title: "nexus-memory-graph MCP 読取り連携",
            repos: ["ai-round-table", "nexus-memory-graph"],
            mode: .research,
            phaseLabel: "調査完了",
            gateReason: nil,
            threads: [
                SeatThread(id: "t6", provider: .antigravity, role: "調査", title: "MCP 3秒タイムアウト Fail-Open 検証", repoName: "nexus-memory-graph", status: .done, updatedAgo: "18m", isSubthread: false, summary: "未起動時も円卓コア継続を確認")
            ]
        )

        return DeckState(
            selectedProviderFilter: nil,
            selectedRepoFilter: "すべてのリポジトリ",
            activeSessionId: "sess-1",
            sessions: [session1, session2],
            usages: baseUsages,
            usageExpanded: (name == "usage_expanded"),
            bridgeConnected: true,
            magnetStatusText: "右スナップ待機中"
        )
    }
}
