import SwiftUI

enum AIProvider: String, CaseIterable, Codable, Identifiable, Sendable {
    case antigravity
    case claude
    case codex
    case cursor
    case grok
    case devin
    case muse
    case hermes
    case q
    case chrome
    case chatgpt

    var id: String { rawValue }

    var displayName: String {
        switch self {
        case .antigravity: return "Antigravity"
        case .claude: return "Claude"
        case .codex: return "Codex"
        case .cursor: return "Cursor"
        case .grok: return "Grok Bot"
        case .devin: return "Devin"
        case .muse: return "Muse"
        case .hermes: return "Hermes"
        case .q: return "Q"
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
        case .grok: return "Grok Bot"
        case .devin: return "Devin"
        case .muse: return "Muse"
        case .hermes: return "Hermes"
        case .q: return "Q"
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
        case .devin: return "hammer.fill"
        case .muse: return "wand.and.stars"
        case .hermes: return "bolt.horizontal.fill"
        case .q: return "q.circle.fill"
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
        case .devin: return "Devin"
        case .muse: return "Muse"
        case .hermes: return "Hermes"
        case .q: return "Q"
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
        case .devin: return Color(red: 0.25, green: 0.74, blue: 0.88)
        case .muse: return Color(red: 0.88, green: 0.50, blue: 0.84)
        case .hermes: return Color(red: 0.98, green: 0.66, blue: 0.32)
        case .q: return Color(red: 0.52, green: 0.64, blue: 1.0)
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

struct RepoSpecItem: Identifiable, Codable, Equatable, Sendable {
    let name: String
    let path: String?
    var id: String { "\(name):\(path ?? "")" }
}

struct HandoffRecord: Identifiable, Codable, Sendable {
    let id: String
    let specVersion: String
    let targetRepo: String
    let worktreeBranch: String
    let provider: String
    var allowedScope: String? = nil
    let stale: Bool
    let at: String
}

struct ImplResultRecord: Identifiable, Codable, Sendable {
    let id: String
    let handoffId: String
    let implementedSpecVersion: String
    let latestSpecVersion: String
    let stale: Bool
    let summary: String
    let evidence: String
    let commitSha: String
    let at: String
}

struct LearningCardRecord: Identifiable, Codable, Sendable {
    let cardId: String
    let title: String
    let status: String
    let memo: String
    let at: String
    var id: String { cardId }
}

struct AIProviderProfileItem: Identifiable, Codable, Sendable {
    let provider: String
    let displayName: String
    let shortBadge: String
    let strengths: [String]
    let preferredRoles: [String]
    let consensusWeight: Double
    let notes: String
    var id: String { provider }
}

struct MemoryEventItem: Identifiable, Codable, Sendable {
    let eventId: String
    let topicSlug: String
    let roundNo: Int
    let memoryTier: String
    let actorType: String
    let actorId: String
    let provider: String
    let eventKind: String
    let title: String
    let content: String
    let sourceUri: String
    let validFrom: String
    let validTo: String?
    let supersededBy: String?
    let salience: Double
    var id: String { eventId }
}

struct DecisionRecordItem: Identifiable, Codable, Sendable {
    let decisionId: String
    let topicSlug: String
    let decisionKind: String
    let decidedByType: String
    let decidedById: String
    let summary: String
    let rationale: String
    let adoptedFromActors: [String]
    let evidenceUris: [String]
    let reversible: Bool
    let createdAt: String
    var id: String { decisionId }
}

struct PrototypeBenchmarkItem: Identifiable, Codable, Sendable {
    let id: String
    let label: String
    let owner: String
    let passed: Bool
    let score: Double
    let latencyMs: Double?
    let notes: String?
}

struct ConflictCardItem: Identifiable, Codable, Sendable {
    let conflictId: String
    let topicSlug: String
    let title: String
    let conflictKind: String
    let status: String
    let prototypes: [PrototypeBenchmarkItem]
    let resolutionStrategy: String
    let winnerId: String?
    let resolutionRationale: String?
    let createdAt: String
    var id: String { conflictId }
}

struct TargetedQuestionItem: Identifiable, Codable, Sendable {
    let questionId: String
    let topicSlug: String
    let fromActorType: String
    let fromActorId: String
    let toActorId: String
    let questionText: String
    let blocking: Bool
    let status: String
    let answerText: String?
    let answeredById: String?
    let createdAt: String
    var id: String { questionId }
}

struct ImprovementIdeaItem: Identifiable, Codable, Sendable {
    let ideaId: String
    let sourceTopicSlug: String
    let actorType: String
    let actorId: String
    let provider: String
    let title: String
    let detail: String
    let impactScore: Int
    let status: String
    let promotedTopicSlug: String?
    let createdAt: String
    var id: String { ideaId }
}

struct ConsensusSummaryItem: Codable, Sendable {
    let stage: String
    let autoProceed: Bool
    let unanimous: Bool
    let agreeActors: [String]
    let dissentActors: [String]
    let recommendedAction: String
    let rationale: String
    let requiresChair: Bool

    var stageLabel: String {
        switch stage {
        case "unanimous_auto_ready": return "自明合意→自動進行可"
        case "awaiting_answers": return "blocking質問待ち"
        case "empirical_tiebreak": return "実験証拠で決着"
        case "prototype_arena": return "対立・3案比較"
        case "chair_escalation": return "座長裁定待ち"
        default: return "意見収集"
        }
    }
}

struct TopicMemoryBundle: Codable, Sendable {
    let events: [MemoryEventItem]
    let decisions: [DecisionRecordItem]
    let conflicts: [ConflictCardItem]
    let questions: [TargetedQuestionItem]
    let ideas: [ImprovementIdeaItem]
    let actorCounts: [String: Int]
}

struct MemorySearchResponse: Codable, Sendable {
    let ok: Bool
    let items: [MemoryEventItem]
    let counts: [String: Int]
}

struct TopicDetailResponse: Codable, Sendable {
    let ok: Bool
    let slug: String
    let latestSpecVersion: String?
    let latestSpecMarkdown: String
    let handoffs: [HandoffRecord]
    var implResults: [ImplResultRecord]? = nil
    let learningCards: [LearningCardRecord]
    let staleCount: Int
    var memory: TopicMemoryBundle? = nil
    var consensus: ConsensusSummaryItem? = nil
    var aiProfiles: [AIProviderProfileItem]? = nil
    var statechartMermaid: String? = nil
}

struct DiscoveredSession: Identifiable, Codable, Sendable {
    let provider: String
    let threadRef: String
    let repoName: String
    let title: String
    let latestSnippet: String
    let updatedAt: String

    var id: String { "\(provider):\(threadRef)" }
}

struct AelRepoResult: Identifiable, Codable, Sendable {
    let repo: String
    let status: String
    let detail: String?
    let dirty: Bool?
    let diagnosticCount: Int?

    var id: String { repo }

    enum CodingKeys: String, CodingKey {
        case repo, status, detail, dirty
        case diagnosticCount = "diagnostic_count"
    }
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
    var tldr: String = ""
    let summary: String
    var keyPoints: [String] = []
    var hasCollectedAnswer: Bool = false
    var answerUpdatedAt: String? = nil
    var windowHint: String? = nil
    var threadRef: String? = nil

    enum CodingKeys: String, CodingKey {
        case id, provider, role, title, repoName, status, updatedAgo, isSubthread, tldr, summary
        case keyPoints, hasCollectedAnswer, answerUpdatedAt, windowHint, threadRef
    }

    init(
        id: String,
        provider: AIProvider,
        role: String,
        title: String,
        repoName: String,
        status: SeatStatus,
        updatedAgo: String,
        isSubthread: Bool,
        tldr: String = "",
        summary: String,
        keyPoints: [String] = [],
        hasCollectedAnswer: Bool = false,
        answerUpdatedAt: String? = nil,
        windowHint: String? = nil,
        threadRef: String? = nil
    ) {
        self.id = id
        self.provider = provider
        self.role = role
        self.title = title
        self.repoName = repoName
        self.status = status
        self.updatedAgo = updatedAgo
        self.isSubthread = isSubthread
        self.tldr = tldr
        self.summary = summary
        self.keyPoints = keyPoints
        self.hasCollectedAnswer = hasCollectedAnswer
        self.answerUpdatedAt = answerUpdatedAt
        self.windowHint = windowHint
        self.threadRef = threadRef
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.id = try c.decode(String.self, forKey: .id)
        self.provider = try c.decode(AIProvider.self, forKey: .provider)
        self.role = try c.decodeIfPresent(String.self, forKey: .role) ?? ""
        self.title = try c.decodeIfPresent(String.self, forKey: .title) ?? ""
        self.repoName = try c.decodeIfPresent(String.self, forKey: .repoName) ?? ""
        self.status = try c.decodeIfPresent(SeatStatus.self, forKey: .status) ?? .idle
        self.updatedAgo = try c.decodeIfPresent(String.self, forKey: .updatedAgo) ?? ""
        self.isSubthread = try c.decodeIfPresent(Bool.self, forKey: .isSubthread) ?? false
        self.tldr = try c.decodeIfPresent(String.self, forKey: .tldr) ?? ""
        self.summary = try c.decodeIfPresent(String.self, forKey: .summary) ?? ""
        self.keyPoints = try c.decodeIfPresent([String].self, forKey: .keyPoints) ?? []
        self.hasCollectedAnswer = try c.decodeIfPresent(Bool.self, forKey: .hasCollectedAnswer) ?? false
        self.answerUpdatedAt = try c.decodeIfPresent(String.self, forKey: .answerUpdatedAt)
        self.windowHint = try c.decodeIfPresent(String.self, forKey: .windowHint)
        self.threadRef = try c.decodeIfPresent(String.self, forKey: .threadRef)
    }
}

struct RoundtableSession: Identifiable, Codable, Sendable {
    let id: String
    let slug: String
    let title: String
    let repos: [String]
    let mode: PStackMode
    let phaseLabel: String
    let gateReason: String?
    var deliveryGateReason: String? = nil
    var adoptGateReady: Bool = false
    var adoptGateSummary: String? = nil
    var suggestedSpecDraft: String = ""
    var suggestedReasonDraft: String = ""
    var comparisonNotes: [String] = []
    var collectedCount: Int = 0
    var latestSpecVersion: String? = nil
    let threads: [SeatThread]

    enum CodingKeys: String, CodingKey {
        case id, slug, title, repos, mode, phaseLabel, gateReason
        case deliveryGateReason, adoptGateReady, adoptGateSummary
        case suggestedSpecDraft, suggestedReasonDraft
        case comparisonNotes, collectedCount, latestSpecVersion, threads
    }

    init(
        id: String,
        slug: String,
        title: String,
        repos: [String],
        mode: PStackMode,
        phaseLabel: String,
        gateReason: String?,
        deliveryGateReason: String? = nil,
        adoptGateReady: Bool = false,
        adoptGateSummary: String? = nil,
        suggestedSpecDraft: String = "",
        suggestedReasonDraft: String = "",
        comparisonNotes: [String] = [],
        collectedCount: Int = 0,
        latestSpecVersion: String? = nil,
        threads: [SeatThread]
    ) {
        self.id = id
        self.slug = slug
        self.title = title
        self.repos = repos
        self.mode = mode
        self.phaseLabel = phaseLabel
        self.gateReason = gateReason
        self.deliveryGateReason = deliveryGateReason ?? gateReason
        self.adoptGateReady = adoptGateReady
        self.adoptGateSummary = adoptGateSummary
        self.suggestedSpecDraft = suggestedSpecDraft
        self.suggestedReasonDraft = suggestedReasonDraft
        self.comparisonNotes = comparisonNotes
        self.collectedCount = collectedCount
        self.latestSpecVersion = latestSpecVersion
        self.threads = threads
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.id = try c.decode(String.self, forKey: .id)
        self.slug = try c.decode(String.self, forKey: .slug)
        self.title = try c.decode(String.self, forKey: .title)
        self.repos = try c.decodeIfPresent([String].self, forKey: .repos) ?? []
        self.mode = try c.decodeIfPresent(PStackMode.self, forKey: .mode) ?? .design
        self.phaseLabel = try c.decodeIfPresent(String.self, forKey: .phaseLabel) ?? ""
        let legacyGate = try c.decodeIfPresent(String.self, forKey: .gateReason)
        let explicitDelivery = try c.decodeIfPresent(String.self, forKey: .deliveryGateReason)
        self.gateReason = legacyGate
        self.deliveryGateReason = explicitDelivery ?? legacyGate
        self.adoptGateReady = try c.decodeIfPresent(Bool.self, forKey: .adoptGateReady) ?? false
        self.adoptGateSummary = try c.decodeIfPresent(String.self, forKey: .adoptGateSummary)
        self.suggestedSpecDraft = try c.decodeIfPresent(String.self, forKey: .suggestedSpecDraft) ?? ""
        self.suggestedReasonDraft = try c.decodeIfPresent(String.self, forKey: .suggestedReasonDraft) ?? ""
        self.comparisonNotes = try c.decodeIfPresent([String].self, forKey: .comparisonNotes) ?? []
        self.collectedCount = try c.decodeIfPresent(Int.self, forKey: .collectedCount) ?? 0
        self.latestSpecVersion = try c.decodeIfPresent(String.self, forKey: .latestSpecVersion)
        self.threads = try c.decodeIfPresent([SeatThread].self, forKey: .threads) ?? []
    }
}

struct ProviderUsage: Identifiable, Codable, Sendable {
    let id: String
    let provider: AIProvider
    let usedPercent: Int?
    let remainingLabel: String
    let resetAtLabel: String
    var metricKind: String = "unknown"
    var observedAt: String? = nil
    var source: String? = nil

    enum CodingKeys: String, CodingKey {
        case id, provider, usedPercent, remainingLabel, resetAtLabel
        case metricKind, observedAt, source
    }

    init(
        id: String,
        provider: AIProvider,
        usedPercent: Int?,
        remainingLabel: String,
        resetAtLabel: String,
        metricKind: String = "unknown",
        observedAt: String? = nil,
        source: String? = nil
    ) {
        self.id = id
        self.provider = provider
        self.usedPercent = usedPercent
        self.remainingLabel = remainingLabel
        self.resetAtLabel = resetAtLabel
        self.metricKind = metricKind
        self.observedAt = observedAt
        self.source = source
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.id = try c.decode(String.self, forKey: .id)
        self.provider = try c.decode(AIProvider.self, forKey: .provider)
        self.usedPercent = try c.decodeIfPresent(Int.self, forKey: .usedPercent)
        self.remainingLabel = try c.decodeIfPresent(String.self, forKey: .remainingLabel) ?? "未取得"
        self.resetAtLabel = try c.decodeIfPresent(String.self, forKey: .resetAtLabel) ?? "--"
        self.metricKind = try c.decodeIfPresent(String.self, forKey: .metricKind) ?? "unknown"
        self.observedAt = try c.decodeIfPresent(String.self, forKey: .observedAt)
        self.source = try c.decodeIfPresent(String.self, forKey: .source)
    }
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

    var activeRightProvider: AIProvider = .antigravity
    var selectedChromeProfile: String = "Default"
    var widthMode: PanelWidthMode = .wide
    var aelStatusLabel: String = "AEL: 検証待機"
    var aelRepoResults: [AelRepoResult] = []

    enum CodingKeys: String, CodingKey {
        case selectedProviderFilter, selectedRepoFilter, activeSessionId, sessions, usages
        case usageExpanded, bridgeConnected, magnetStatusText
        case activeRightProvider, selectedChromeProfile, widthMode, aelStatusLabel, aelRepoResults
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
        aelStatusLabel: String = "AEL: 検証待機",
        aelRepoResults: [AelRepoResult] = []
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
        self.aelRepoResults = aelRepoResults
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
        self.aelRepoResults = try c.decodeIfPresent([AelRepoResult].self, forKey: .aelRepoResults) ?? []
    }

    var activeSession: RoundtableSession? {
        sessions.first(where: { $0.id == activeSessionId }) ?? sessions.first
    }

    static func fixture(_ name: String) -> DeckState {
        let baseUsages: [ProviderUsage] = [
            ProviderUsage(id: "u-agy", provider: .antigravity, usedPercent: 67, remainingLabel: "残 33% (5h)", resetAtLabel: "あと 2h 10m", metricKind: "quota", observedAt: "06:15"),
            ProviderUsage(id: "u-claude", provider: .claude, usedPercent: nil, remainingLabel: "未取得", resetAtLabel: "--", metricKind: "unknown"),
            ProviderUsage(id: "u-codex", provider: .codex, usedPercent: 84, remainingLabel: "残 16% (週)", resetAtLabel: "あと 2d", metricKind: "quota", observedAt: "06:14"),
            ProviderUsage(id: "u-cursor", provider: .cursor, usedPercent: nil, remainingLabel: "未取得", resetAtLabel: "--", metricKind: "unknown"),
            ProviderUsage(id: "u-grok", provider: .grok, usedPercent: nil, remainingLabel: "未取得", resetAtLabel: "--", metricKind: "unknown")
        ]

        let mainThreads: [SeatThread] = [
            SeatThread(
                id: "rt/deck/antigravity",
                provider: .antigravity,
                role: "司令塔・統合",
                title: "全体統合と複数リポ AEL 集約",
                repoName: "ai-round-table",
                status: .done,
                updatedAgo: "R2",
                isSubthread: false,
                tldr: "複数リポ AEL を並列集約し、未構成と dirty を厳密分離する",
                summary: "複数リポの .ael/ を並列検査し、未構成・失敗・dirty を厳格に区別して集約します。",
                keyPoints: ["未構成リポが1件でもあれば overall は incomplete", "dirty 作業ツリーは passed_dirty で分離"],
                hasCollectedAnswer: true,
                threadRef: "cccccccc-1111-2222-3333-666666666666"
            ),
            SeatThread(
                id: "rt/deck/claude",
                provider: .claude,
                role: "構造設計",
                title: "CSRF 対策・ledger.commit 整合性",
                repoName: "ai-round-table",
                status: .done,
                updatedAgo: "R2",
                isSubthread: false,
                tldr: "Bearer 認証＋Origin 拒否＋ledger.commit 統一を必須化する",
                summary: "ローカル Bearer トークンと Origin 拒否を必須化し、全ての書き込みを ledger.commit 経由へ統一。",
                keyPoints: ["text/plain POST と Origin 付き要求を 403/415 で拒否", "Journal.load で LedgerDirtyError を出さない"],
                hasCollectedAnswer: true,
                threadRef: "aaaaaaaa-1111-2222-3333-444444444444"
            ),
            SeatThread(
                id: "rt/deck/codex",
                provider: .codex,
                role: "並列実装",
                title: "UI 一本化・公式残量プローブ",
                repoName: "ai-round-table",
                status: name == "delivery_gate" ? .waitingHuman : .done,
                updatedAgo: "R2",
                isSubthread: false,
                tldr: "重複タブ廃止と未取得残量の -- 表示へ統一する",
                summary: "上部重複タブを廃止して席リストに集約し、未取得残量は 0% ではなく -- を表示します。",
                keyPoints: ["codex://threads/<uuid> で該当チャットへ切替", "account/rateLimits/read を 60s TTL キャッシュ"],
                hasCollectedAnswer: name != "delivery_gate",
                threadRef: "bbbbbbbb-1111-2222-3333-555555555555"
            ),
            SeatThread(
                id: "rt/deck/grok",
                provider: .grok,
                role: "逆張りレビュー",
                title: "誤窓スナップ禁止と破損キュー停止",
                repoName: "nexus_ai",
                status: .idle,
                updatedAgo: "R2",
                isSubthread: false,
                summary: "未回収（セッション紐付け後に収集）",
                keyPoints: [],
                hasCollectedAnswer: false
            )
        ]

        let isDeliveryGate = (name == "delivery_gate" || name == "decision_gate")
        let isAdoptReady = (name == "adopt_ready" || name == "default" || name == "usage_expanded")
        let deliveryReason: String? = isDeliveryGate
            ? "Codex 席が送達確認待ち（delivery-unknown）です。自動再送は停止中です。回答を再収集して照合してください。"
            : nil
        let comparisonNotes: [String] = isAdoptReady ? [
            "[antigravity] 未構成リポを含む場合は overall=passed にしない",
            "[claude] 全 POST にローカル認証トークン＋ledger.commit 統合",
            "[codex] 重複タブ廃止と未取得残量の -- 表示"
        ] : []

        let session1 = RoundtableSession(
            id: "sess-1",
            slug: "roundtable-deck-v2",
            title: "AI Round Table 統合開発",
            repos: ["ai-round-table", "nexus_ai"],
            mode: .design,
            phaseLabel: isDeliveryGate ? "送達確認待ち" : (isAdoptReady ? "採用判断可能 (v2)" : "合議待機中"),
            gateReason: deliveryReason,
            deliveryGateReason: deliveryReason,
            adoptGateReady: isAdoptReady,
            adoptGateSummary: isAdoptReady ? "3席の回答を回収済み。差分を確認して Spec v3 を確定できます。" : nil,
            suggestedSpecDraft: isAdoptReady ? "## 統合採用案 (roundtable-deck-v2)\n- [antigravity] 複数リポ AEL を並列集約し、未構成と dirty を厳密分離する\n- [claude] Bearer 認証＋Origin 拒否＋ledger.commit 統一を必須化する\n- [codex] 重複タブ廃止と未取得残量の -- 表示へ統一する" : "",
            suggestedReasonDraft: isAdoptReady ? "antigravity, claude, codex の回答要点を統合採用" : "",
            comparisonNotes: comparisonNotes,
            collectedCount: isAdoptReady ? 3 : 2,
            latestSpecVersion: "v2",
            threads: mainThreads
        )

        let session2 = RoundtableSession(
            id: "sess-2",
            slug: "kindle-markdown",
            title: "Kindle→Markdown 自動化",
            repos: ["kindle_to_markdown"],
            mode: .implement,
            phaseLabel: "1席 稼働中",
            gateReason: nil,
            threads: [
                SeatThread(id: "rt/k/codex", provider: .codex, role: "並列実装", title: "OCR 出力の章見出し補正", repoName: "kindle_to_markdown", status: .running, updatedAgo: "R1", isSubthread: false, summary: "ページ境界の結合ルールを検証中")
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
                SeatThread(id: "rt/m/antigravity", provider: .antigravity, role: "司令塔・統合", title: "MCP 3秒 Fail-Open 読取り契約", repoName: "nexus-memory-graph", status: .done, updatedAgo: "R1", isSubthread: false, summary: "未起動時も円卓コア継続を確認", hasCollectedAnswer: true)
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
            activeRightProvider: .claude,
            selectedChromeProfile: "Default",
            widthMode: (name == "compact") ? .compact : .wide,
            aelStatusLabel: "AEL: incomplete",
            aelRepoResults: [
                AelRepoResult(repo: "ai-round-table", status: "passed", detail: "ok", dirty: false, diagnosticCount: 0),
                AelRepoResult(repo: "nexus_ai", status: "not_configured", detail: ".ael/ 未構成", dirty: false, diagnosticCount: nil)
            ]
        )
    }

    static func detailFixture() -> TopicDetailResponse {
        TopicDetailResponse(
            ok: true,
            slug: "roundtable-deck-v3",
            latestSpecVersion: "v2",
            latestSpecMarkdown: "# Adopted Spec v2\n- ローカル Bearer トークン認証を必須化\n- ClaimBeforeSend と AtMostOneSend を形式検証で保証\n- 未取得残量は 0% ではなく -- で表示",
            handoffs: [
                HandoffRecord(
                    id: "handoff-demo1",
                    specVersion: "v1",
                    targetRepo: "ai-round-table",
                    worktreeBranch: "feat/deck-v1",
                    provider: "codex",
                    allowedScope: "roundtable/**",
                    stale: true,
                    at: "2026-12-26T06:00:00Z"
                )
            ],
            implResults: [
                ImplResultRecord(
                    id: "result-demo1",
                    handoffId: "handoff-demo1",
                    implementedSpecVersion: "v1",
                    latestSpecVersion: "v2",
                    stale: true,
                    summary: "CSRF と ledger.commit 統合を反映",
                    evidence: "pytest 71 passed",
                    commitSha: "abc1234",
                    at: "2026-12-26T06:30:00Z"
                )
            ],
            learningCards: [
                LearningCardRecord(
                    cardId: "lc-claim",
                    title: "ClaimBeforeSend（送信前予約）",
                    status: "understood",
                    memo: "クラッシュ時の二重送信を構造で防ぐ",
                    at: "2026-12-26T07:00:00Z"
                ),
                LearningCardRecord(
                    cardId: "lc-ael",
                    title: "複数リポ AEL 厳格集約",
                    status: "queued_for_later",
                    memo: "incomplete と passed_dirty の区別",
                    at: "2026-12-26T07:10:00Z"
                )
            ],
            staleCount: 1,
            memory: TopicMemoryBundle(
                events: [
                    MemoryEventItem(
                        eventId: "evt-h1",
                        topicSlug: "roundtable-deck-v3",
                        roundNo: 2,
                        memoryTier: "episodic",
                        actorType: "human",
                        actorId: "chair",
                        provider: "",
                        eventKind: "prompt",
                        title: "記憶DBと合議ルールの統合方針",
                        content: "SQLite単一ファイル＋Bi-temporalで全決定理由を追跡可能にする",
                        sourceUri: "topic://roundtable-deck-v3/journal.json#p1",
                        validFrom: "2026-12-26T07:00:00Z",
                        validTo: nil,
                        supersededBy: nil,
                        salience: 0.9
                    ),
                    MemoryEventItem(
                        eventId: "evt-a1",
                        topicSlug: "roundtable-deck-v3",
                        roundNo: 2,
                        memoryTier: "semantic",
                        actorType: "ai",
                        actorId: "claude",
                        provider: "claude",
                        eventKind: "opinion",
                        title: "Claude: FTS5 + 日本語部分一致併用",
                        content: "unicode61単独ではCJKが漏れるためLIKEエスケープ併用を推奨",
                        sourceUri: "session://claude/b7d1c2a9",
                        validFrom: "2026-12-26T07:10:00Z",
                        validTo: nil,
                        supersededBy: nil,
                        salience: 0.85
                    ),
                    MemoryEventItem(
                        eventId: "evt-s1",
                        topicSlug: "roundtable-deck-v3",
                        roundNo: 2,
                        memoryTier: "semantic",
                        actorType: "system",
                        actorId: "consensus",
                        provider: "",
                        eventKind: "decision",
                        title: "[unanimous_auto] Spec v2 採用",
                        content: "全席一致・blocking質問0件のため自動採用",
                        sourceUri: "topic://roundtable-deck-v3/specs/spec_v2.md",
                        validFrom: "2026-12-26T07:20:00Z",
                        validTo: nil,
                        supersededBy: nil,
                        salience: 0.95
                    )
                ],
                decisions: [
                    DecisionRecordItem(
                        decisionId: "dec-1",
                        topicSlug: "roundtable-deck-v3",
                        decisionKind: "prototype_win",
                        decidedByType: "system",
                        decidedById: "consensus",
                        summary: "記憶検索エンジンに FTS5+LIKE を採用",
                        rationale: "日本語検索テスト通過が案Bのみ（score=95, 11ms）",
                        adoptedFromActors: ["claude", "codex"],
                        evidenceUris: ["conflict://roundtable-deck-v3/conf-1"],
                        reversible: true,
                        createdAt: "2026-12-26T07:18:00Z"
                    )
                ],
                conflicts: [
                    ConflictCardItem(
                        conflictId: "conf-1",
                        topicSlug: "roundtable-deck-v3",
                        title: "日本語検索方式の選定",
                        conflictKind: "design",
                        status: "prototyping",
                        prototypes: [
                            PrototypeBenchmarkItem(id: "p1", label: "FTS5のみ", owner: "grok", passed: false, score: 62, latencyMs: 5, notes: "CJK部分一致で漏れ"),
                            PrototypeBenchmarkItem(id: "p2", label: "FTS5+LIKE", owner: "claude", passed: true, score: 95, latencyMs: 11, notes: "全テスト合格")
                        ],
                        resolutionStrategy: "",
                        winnerId: nil,
                        resolutionRationale: nil,
                        createdAt: "2026-12-26T07:12:00Z"
                    )
                ],
                questions: [
                    TargetedQuestionItem(
                        questionId: "q-1",
                        topicSlug: "roundtable-deck-v3",
                        fromActorType: "ai",
                        fromActorId: "claude",
                        toActorId: "codex",
                        questionText: "FileLock の粒度と LockTimeout 時 409 返却を確認済みか？",
                        blocking: true,
                        status: "open",
                        answerText: nil,
                        answeredById: nil,
                        createdAt: "2026-12-26T07:15:00Z"
                    )
                ],
                ideas: [
                    ImprovementIdeaItem(
                        ideaId: "idea-1",
                        sourceTopicSlug: "roundtable-deck-v3",
                        actorType: "ai",
                        actorId: "grok",
                        provider: "grok",
                        title: "3案ベンチマーク表の自動生成",
                        detail: "対立カード作成時に各席の検証用プロトタイプ雛形を自動起票する",
                        impactScore: 5,
                        status: "open",
                        promotedTopicSlug: nil,
                        createdAt: "2026-12-26T07:16:00Z"
                    ),
                    ImprovementIdeaItem(
                        ideaId: "idea-2",
                        sourceTopicSlug: "roundtable-deck-v3",
                        actorType: "ai",
                        actorId: "claude",
                        provider: "claude",
                        title: "Sleep統合サマリを朝の通知に添付",
                        detail: "異分野エッジが見つかった話題を朝レポートで強調表示",
                        impactScore: 4,
                        status: "promoted",
                        promotedTopicSlug: "sleep-digest",
                        createdAt: "2026-12-26T07:17:00Z"
                    )
                ],
                actorCounts: ["human": 1, "ai": 1, "system": 1]
            ),
            consensus: ConsensusSummaryItem(
                stage: "prototype_arena",
                autoProceed: false,
                unanimous: false,
                agreeActors: ["claude", "codex"],
                dissentActors: ["grok"],
                recommendedAction: "設計トレードオフとして最大 3 案を試作し、スコアとレイテンシ実測で比較してください。",
                rationale: "同意(2.3) vs 別案(0.95)。prototype_arena で実測決着を推奨。",
                requiresChair: false
            ),
            aiProfiles: [
                AIProviderProfileItem(provider: "codex", displayName: "Codex", shortBadge: "堅牢実装", strengths: ["原則準拠の実装"], preferredRoles: ["implement"], consensusWeight: 1.15, notes: ""),
                AIProviderProfileItem(provider: "claude", displayName: "Claude", shortBadge: "創造設計", strengths: ["設計・構造化"], preferredRoles: ["design"], consensusWeight: 1.15, notes: ""),
                AIProviderProfileItem(provider: "antigravity", displayName: "Antigravity", shortBadge: "総合統合", strengths: ["統合・検証"], preferredRoles: ["orchestrate"], consensusWeight: 1.0, notes: ""),
                AIProviderProfileItem(provider: "grok", displayName: "Grok", shortBadge: "高速調査", strengths: ["検索・逆張り"], preferredRoles: ["research"], consensusWeight: 0.95, notes: "")
            ],
            statechartMermaid: nil
        )
    }
}
