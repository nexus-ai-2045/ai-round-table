import Combine
import SwiftUI

enum DetailTab: String, CaseIterable, Identifiable, Sendable {
    case spec = "Spec"
    case memory = "記憶・来歴"
    case conflicts = "対立・質問"
    case ideas = "アイデア"
    case handoff = "受渡・学習"
    var id: String { rawValue }
}

@MainActor
final class DeckViewModel: ObservableObject {
    @Published var state: DeckState
    @Published var promptText: String = ""
    @Published var selectedMode: PStackMode = .design
    @Published var dispatchDryRun: Bool = true
    @Published var isDispatching: Bool = false
    @Published var chromeProfiles: [ChromeProfileInfo]
    @Published var discoveredSessions: [DiscoveredSession] = []
    @Published var excludedSeatIds: Set<String> = []
    @Published var showNewTopicSheet: Bool = false
    @Published var newTopicTitle: String = ""
    @Published var newTopicRepos: String = "ai-round-table, nexus_ai"
    @Published var newTopicRepoSpecs: [RepoSpecItem] = []
    @Published var showAdoptForm: Bool = false
    @Published var adoptSpecText: String = ""
    @Published var adoptReasonText: String = ""
    @Published var showDetailDrawer: Bool = false
    @Published var detailTab: DetailTab = .spec
    @Published var topicDetail: TopicDetailResponse? = nil
    @Published var handoffProvider: String = "codex"
    @Published var handoffBranch: String = ""
    @Published var handoffScope: String = "roundtable/**"
    @Published var lastCopiedHandoffPrompt: String = ""
    @Published var showImplReturnForm: Bool = false
    @Published var implResultHandoffId: String = ""
    @Published var implResultSummary: String = ""
    @Published var implResultEvidence: String = ""
    @Published var implResultCommit: String = ""
    @Published var leftRailHidden: Bool = false
    @Published var learningTitle: String = ""
    @Published var learningMemo: String = ""
    @Published var memoryQuery: String = ""
    @Published var memoryActorFilter: String = "all"
    @Published var memorySearchResults: [MemoryEventItem]? = nil
    @Published var newQuestionTarget: String = "codex"
    @Published var newQuestionText: String = ""
    @Published var newQuestionBlocking: Bool = true
    @Published var answerDrafts: [String: String] = [:]

    init(state: DeckState, chromeProfiles: [ChromeProfileInfo] = ChromeProfileDiscovery.loadLocalProfiles()) {
        self.state = state
        self.chromeProfiles = chromeProfiles
    }

    func toggleSeatSelection(_ seatId: String) {
        if excludedSeatIds.contains(seatId) {
            excludedSeatIds.remove(seatId)
        } else {
            excludedSeatIds.insert(seatId)
        }
    }

    func resetDraftsForTopicSwitch() {
        topicDetail = nil
        memorySearchResults = nil
        implResultHandoffId = ""
        implResultSummary = ""
        implResultEvidence = ""
        implResultCommit = ""
        handoffBranch = ""
        lastCopiedHandoffPrompt = ""
        showImplReturnForm = false
        showAdoptForm = false
        adoptSpecText = ""
        adoptReasonText = ""
    }

    func selectedTargetProviders() -> [String] {
        guard let session = state.activeSession else { return [] }
        let chosen = session.threads
            .filter { !excludedSeatIds.contains($0.id) && $0.provider != .chrome }
            .map { $0.provider.rawValue }
        return Array(Set(chosen)).sorted()
    }
}

struct DeckRootView: View {
    @ObservedObject var viewModel: DeckViewModel
    var onSnapThread: ((SeatThread) -> Void)?
    var onSnapChromeProfile: ((String) -> Void)?
    var onToggleWidthMode: ((PanelWidthMode) -> Void)?
    var onToggleRightSidebar: (() -> Void)?
    var onDispatchPrompt: ((String, PStackMode, [String], Bool, @escaping @MainActor (Bool) -> Void) -> Void)?
    var onCreateTopic: ((String, [RepoSpecItem]) -> Void)?
    var onAdoptSpec: ((String, String) -> Void)?
    var onRelayRound: ((String, [String]) -> Void)?
    var onCollectResponses: (() -> Void)?
    var onDiscoverSessions: (() -> Void)?
    var onBindSession: ((SeatThread, DiscoveredSession) -> Void)?
    var onLoadTopicDetail: ((String) -> Void)?
    var onHandoffImpl: ((String, String, String, @escaping @MainActor (Bool) -> Void) -> Void)?
    var onRecordImplResult: ((String, String, String, String, @escaping @MainActor (Bool) -> Void) -> Void)?
    var onRecordLearning: ((String, String, String) -> Void)?
    var onCopyPrompt: ((String) -> Void)?
    var onPickRepoFolder: (() -> RepoSpecItem?)?
    var onEvaluateConsensus: ((Bool) -> Void)?
    var onSearchMemory: ((String, String) -> Void)?
    var onConsolidateMemory: (() -> Void)?
    var onAskQuestion: ((String, String, Bool) -> Void)?
    var onAnswerQuestion: ((String, String, String) -> Void)?
    var onResolveConflict: ((String, String, String) -> Void)?
    var onPromoteIdea: ((ImprovementIdeaItem) -> Void)?

    private var state: DeckState { viewModel.state }

    private let bgRail = Color(red: 0.088, green: 0.094, blue: 0.112)
    private let bgMain = Color(red: 0.112, green: 0.118, blue: 0.138)
    private let bgCard = Color(red: 0.155, green: 0.163, blue: 0.186)
    private let borderSubtle = Color.white.opacity(0.08)

    var filteredThreads: [SeatThread] {
        guard let session = state.activeSession else { return [] }
        return session.threads.filter { thread in
            if let filter = state.selectedProviderFilter, thread.provider != filter {
                return false
            }
            if state.selectedRepoFilter != "すべてのリポジトリ", thread.repoName != state.selectedRepoFilter {
                return false
            }
            return true
        }
    }

    private var aelBadgeColor: Color {
        let label = state.aelStatusLabel.lowercased()
        if label.contains("failed") || label.contains("error") { return .red }
        if label.contains("passed_dirty") || label.contains("incomplete") { return .orange }
        if label.contains("passed") { return .green }
        return Color(red: 0.80, green: 0.72, blue: 1.0)
    }

    private var highUsageWarning: ProviderUsage? {
        state.usages.first { ($0.usedPercent ?? 0) >= 80 }
    }

    var body: some View {
        VStack(spacing: 0) {
            topHeaderBar
            Divider().background(borderSubtle)

            if state.widthMode == .wide && !viewModel.leftRailHidden {
                HStack(spacing: 0) {
                    topicsSidebarRail
                        .frame(width: 205)
                    Divider().background(borderSubtle)
                    activeWorkspacePane
                }
            } else {
                activeWorkspacePane
            }

            Divider().background(borderSubtle)
            usageFooterSection
        }
        .background(bgMain)
        .foregroundColor(.white)
        .preferredColorScheme(.dark)
    }

    private var topHeaderBar: some View {
        let isWide = (state.widthMode == .wide)
        return HStack(spacing: isWide ? 7 : 5) {
            Image(systemName: "circle.hexagongrid.fill")
                .foregroundColor(Color(red: 0.42, green: 0.67, blue: 1.0))
                .font(.system(size: 13))
            Text(isWide ? "Roundtable Deck" : "Deck")
                .font(.system(size: 13, weight: .semibold))
                .lineLimit(1)
                .fixedSize(horizontal: true, vertical: false)

            if isWide {
                Text(state.aelStatusLabel)
                    .font(.system(size: 9.5, weight: .medium, design: .monospaced))
                    .lineLimit(1)
                    .fixedSize(horizontal: true, vertical: false)
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2.5)
                    .background(aelBadgeColor.opacity(0.18))
                    .foregroundColor(aelBadgeColor)
                    .clipShape(Capsule())
            } else {
                Circle()
                    .fill(aelBadgeColor)
                    .frame(width: 7, height: 7)
                    .help(state.aelStatusLabel)
            }

            Spacer(minLength: 4)

            Menu {
                ForEach(viewModel.chromeProfiles) { prof in
                    Button("Chrome: \(prof.displayName)") {
                        viewModel.state.selectedChromeProfile = prof.directory
                        viewModel.state.activeRightProvider = .chrome
                        onSnapChromeProfile?(prof.directory)
                    }
                }
            } label: {
                HStack(spacing: 3) {
                    Image(systemName: "globe")
                        .font(.system(size: 10))
                    if isWide {
                        Text("Chrome")
                            .font(.system(size: 9.5, weight: .medium))
                            .lineLimit(1)
                            .fixedSize(horizontal: true, vertical: false)
                    }
                }
                .foregroundColor(.white.opacity(0.75))
                .padding(.horizontal, 6)
                .padding(.vertical, 3.5)
                .background(Color.white.opacity(0.06))
                .clipShape(RoundedRectangle(cornerRadius: 6))
            }
            .menuStyle(.borderlessButton)
            .fixedSize()
            .help("Chrome プロファイルを選択して右側へ開く")

            HStack(spacing: 4) {
                Circle()
                    .fill(state.bridgeConnected ? Color.green : Color.orange)
                    .frame(width: 6, height: 6)
                Text(state.bridgeConnected ? "SSOT" : "未接続")
                    .font(.system(size: 9.5, weight: .medium))
                    .lineLimit(1)
                    .fixedSize(horizontal: true, vertical: false)
                    .foregroundColor(.white.opacity(0.7))
            }
            .padding(.horizontal, 6)
            .padding(.vertical, 3)
            .background(Color.white.opacity(0.06))
            .clipShape(Capsule())
            .fixedSize(horizontal: true, vertical: false)

            if isWide {
                Button {
                    viewModel.leftRailHidden.toggle()
                } label: {
                    Image(systemName: "sidebar.left")
                        .font(.system(size: 10.5))
                        .foregroundColor(viewModel.leftRailHidden ? .white.opacity(0.55) : .cyan)
                        .padding(.horizontal, 5)
                        .padding(.vertical, 3.5)
                        .background(Color.white.opacity(0.06))
                        .clipShape(RoundedRectangle(cornerRadius: 6))
                }
                .buttonStyle(.plain)
                .help("左の話題レールを表示/非表示（本文領域を広げる）")
            }

            Button {
                onToggleRightSidebar?()
            } label: {
                Image(systemName: "sidebar.right")
                    .font(.system(size: 10.5))
                    .foregroundColor(.white.opacity(0.75))
                    .padding(.horizontal, 5)
                    .padding(.vertical, 3.5)
                    .background(Color.white.opacity(0.06))
                    .clipShape(RoundedRectangle(cornerRadius: 6))
            }
            .buttonStyle(.plain)
            .help("右アプリのサイドバー切替メニューを試行（非対応アプリは手動切替）")

            Button {
                let next: PanelWidthMode = isWide ? .compact : .wide
                viewModel.state.widthMode = next
                onToggleWidthMode?(next)
            } label: {
                HStack(spacing: 3) {
                    Image(systemName: isWide ? "sidebar.leading" : "rectangle.split.2x1.fill")
                        .font(.system(size: 10))
                    Text(isWide ? "50%" : "広")
                        .font(.system(size: 9.5, weight: .semibold))
                        .lineLimit(1)
                        .fixedSize(horizontal: true, vertical: false)
                }
                .foregroundColor(.white.opacity(0.84))
                .padding(.horizontal, 6)
                .padding(.vertical, 3.5)
                .background(Color.white.opacity(0.08))
                .clipShape(RoundedRectangle(cornerRadius: 6))
            }
            .buttonStyle(.plain)
            .fixedSize(horizontal: true, vertical: false)
            .help("左パネル幅を 50%（ワイド）⇄ コンパクトで切替")
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .background(bgRail)
    }

    private var topicsSidebarRail: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text("話題")
                    .font(.system(size: 10.5, weight: .semibold))
                    .foregroundColor(.white.opacity(0.58))
                Spacer()
                Button {
                    viewModel.showNewTopicSheet.toggle()
                } label: {
                    Image(systemName: "plus")
                        .font(.system(size: 10, weight: .bold))
                        .foregroundColor(.white.opacity(0.82))
                        .frame(width: 20, height: 20)
                        .background(Color.white.opacity(0.08))
                        .clipShape(RoundedRectangle(cornerRadius: 5))
                }
                .buttonStyle(.plain)
                .help("新しい話題セッションを作成")
                Text("\(state.sessions.count)")
                    .font(.system(size: 10, design: .monospaced))
                    .foregroundColor(.white.opacity(0.45))
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 8)

            if viewModel.showNewTopicSheet {
                VStack(alignment: .leading, spacing: 5) {
                    TextField("話題名（例: 認証設計）", text: $viewModel.newTopicTitle)
                        .textFieldStyle(.plain)
                        .font(.system(size: 10.5))
                        .padding(5)
                        .background(Color.white.opacity(0.08))
                        .clipShape(RoundedRectangle(cornerRadius: 5))
                    TextField("対象リポ（カンマ区切り）", text: $viewModel.newTopicRepos)
                        .textFieldStyle(.plain)
                        .font(.system(size: 10))
                        .padding(5)
                        .background(Color.white.opacity(0.06))
                        .clipShape(RoundedRectangle(cornerRadius: 5))
                    HStack(spacing: 4) {
                        Button("フォルダ") {
                            if let picked = onPickRepoFolder?(),
                               !viewModel.newTopicRepoSpecs.contains(where: { $0.path == picked.path }) {
                                viewModel.newTopicRepoSpecs.append(picked)
                            }
                        }
                        .buttonStyle(.bordered)
                        .controlSize(.mini)
                        Button("作成") {
                            let t = viewModel.newTopicTitle.trimmingCharacters(in: .whitespacesAndNewlines)
                            guard !t.isEmpty else { return }
                            var specs = viewModel.newTopicRepoSpecs
                            if specs.isEmpty {
                                specs = viewModel.newTopicRepos
                                    .split(separator: ",")
                                    .map { $0.trimmingCharacters(in: .whitespaces) }
                                    .filter { !$0.isEmpty }
                                    .map { RepoSpecItem(name: $0, path: nil) }
                            }
                            onCreateTopic?(t, specs)
                            viewModel.newTopicTitle = ""
                            viewModel.newTopicRepoSpecs = []
                            viewModel.showNewTopicSheet = false
                        }
                        .buttonStyle(.borderedProminent)
                        .controlSize(.mini)
                        Button("閉じる") { viewModel.showNewTopicSheet = false }
                            .buttonStyle(.bordered)
                            .controlSize(.mini)
                    }
                    if !viewModel.newTopicRepoSpecs.isEmpty {
                        Text(viewModel.newTopicRepoSpecs.map { $0.name }.joined(separator: ", "))
                            .font(.system(size: 9, design: .monospaced))
                            .foregroundColor(.green.opacity(0.85))
                            .lineLimit(1)
                    }
                }
                .padding(8)
                .background(Color.white.opacity(0.04))
            }

            Divider().background(borderSubtle)

            ScrollView {
                VStack(spacing: 5) {
                    ForEach(state.sessions) { sess in
                        let isActive = sess.id == state.activeSessionId
                        let hasDeliveryGate = sess.deliveryGateReason != nil
                        let runningCount = sess.threads.filter { $0.status == .running }.count
                        VStack(alignment: .leading, spacing: 4) {
                            HStack(spacing: 5) {
                                Image(systemName: isActive ? "chevron.down" : "chevron.right")
                                    .font(.system(size: 8.5, weight: .bold))
                                    .foregroundColor(.white.opacity(0.48))
                                Text(sess.title)
                                    .font(.system(size: 11.5, weight: isActive ? .semibold : .medium))
                                    .lineLimit(1)
                                Spacer(minLength: 2)
                                if hasDeliveryGate {
                                    Circle().fill(Color.orange).frame(width: 6, height: 6)
                                } else if sess.adoptGateReady {
                                    Circle().fill(Color.green).frame(width: 6, height: 6)
                                } else if runningCount > 0 {
                                    Circle().fill(Color.cyan).frame(width: 6, height: 6)
                                }
                            }

                            HStack(spacing: 4) {
                                Text(sess.repos.joined(separator: " · "))
                                    .font(.system(size: 9.5, design: .monospaced))
                                    .foregroundColor(.white.opacity(0.48))
                                    .lineLimit(1)
                                Spacer()
                                if let ver = sess.latestSpecVersion {
                                    Text(ver)
                                        .font(.system(size: 9, weight: .semibold, design: .monospaced))
                                        .foregroundColor(Color(red: 0.55, green: 0.85, blue: 0.65))
                                }
                            }
                        }
                        .padding(.horizontal, 9)
                        .padding(.vertical, 8)
                        .background(isActive ? Color.blue.opacity(0.18) : Color.white.opacity(0.025))
                        .overlay(
                            RoundedRectangle(cornerRadius: 8)
                                .stroke(isActive ? Color.blue.opacity(0.55) : Color.clear, lineWidth: 1)
                        )
                        .clipShape(RoundedRectangle(cornerRadius: 8))
                        .contentShape(Rectangle())
                        .onTapGesture {
                            if viewModel.state.activeSessionId != sess.id {
                                viewModel.state.activeSessionId = sess.id
                                viewModel.resetDraftsForTopicSwitch()
                            }
                            if let firstThread = sess.threads.first {
                                viewModel.state.activeRightProvider = firstThread.provider
                            }
                            onLoadTopicDetail?(sess.slug)
                        }
                    }
                }
                .padding(8)
            }
        }
        .background(bgRail)
    }

    private var activeWorkspacePane: some View {
        VStack(spacing: 0) {
            sessionControlBar
            Divider().background(borderSubtle)

            ScrollView {
                VStack(alignment: .leading, spacing: 9) {
                    if let session = state.activeSession {
                        activeSessionBanner(session)
                        if viewModel.showDetailDrawer {
                            detailDrawerCard(session)
                        }
                        if let deliveryGate = session.deliveryGateReason {
                            deliveryGateCard(deliveryGate)
                        }
                        if session.adoptGateReady {
                            adoptionGateCard(session)
                        }
                        if session.latestSpecVersion != nil {
                            implementationHandoffCard(session)
                        }
                    }

                    sectionHeader("参加席（クリックで該当チャット切替 / チェックで送信先指定）", count: filteredThreads.count)

                    VStack(spacing: 6) {
                        ForEach(filteredThreads) { thread in
                            threadRow(thread)
                        }
                    }
                }
                .padding(.horizontal, 12)
                .padding(.vertical, 10)
            }

            Divider().background(borderSubtle)
            composerSection
        }
    }

    private var sessionControlBar: some View {
        HStack(spacing: 8) {
            Menu {
                Button("すべてのリポジトリ") { viewModel.state.selectedRepoFilter = "すべてのリポジトリ" }
                ForEach(state.activeSession?.repos ?? [], id: \.self) { repo in
                    Button(repo) { viewModel.state.selectedRepoFilter = repo }
                }
            } label: {
                HStack(spacing: 4) {
                    Image(systemName: "folder")
                        .font(.system(size: 10))
                    Text(state.selectedRepoFilter)
                        .font(.system(size: 10.5, weight: .medium))
                        .lineLimit(1)
                    Image(systemName: "chevron.down")
                        .font(.system(size: 8.5))
                }
                .foregroundColor(.white.opacity(0.82))
            }
            .menuStyle(.borderlessButton)

            Spacer()

            Button {
                viewModel.showDetailDrawer.toggle()
                if viewModel.showDetailDrawer, let slug = state.activeSession?.slug {
                    onLoadTopicDetail?(slug)
                }
            } label: {
                HStack(spacing: 3) {
                    Image(systemName: viewModel.showDetailDrawer ? "sidebar.right" : "doc.text")
                        .font(.system(size: 9.5))
                    Text("詳細")
                        .font(.system(size: 10, weight: .semibold))
                }
                .foregroundColor(viewModel.showDetailDrawer ? .white : .white.opacity(0.84))
                .padding(.horizontal, 7)
                .padding(.vertical, 4)
                .background(viewModel.showDetailDrawer ? Color.blue.opacity(0.32) : Color.white.opacity(0.08))
                .clipShape(RoundedRectangle(cornerRadius: 6))
            }
            .buttonStyle(.plain)
            .help("採用 Spec・worktree 受渡・学習カード棚を開閉")

            Button {
                onCollectResponses?()
            } label: {
                HStack(spacing: 4) {
                    Image(systemName: "arrow.triangle.2.circlepath")
                        .font(.system(size: 9.5))
                    Text("回答を収集")
                        .font(.system(size: 10, weight: .semibold))
                }
                .foregroundColor(.white.opacity(0.88))
                .padding(.horizontal, 7)
                .padding(.vertical, 4)
                .background(Color.white.opacity(0.08))
                .clipShape(RoundedRectangle(cornerRadius: 6))
            }
            .buttonStyle(.plain)
            .help("紐付け済みローカル JSONL セッションから最新回答要点を収集")

            Picker("", selection: $viewModel.selectedMode) {
                ForEach(PStackMode.allCases) { mode in
                    Text(mode.rawValue).tag(mode)
                }
            }
            .pickerStyle(.menu)
            .labelsHidden()
            .frame(width: 78)
            .controlSize(.small)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 6)
        .background(Color.white.opacity(0.02))
    }

    private func activeSessionBanner(_ session: RoundtableSession) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            HStack(alignment: .center, spacing: 6) {
                Text(session.title)
                    .font(.system(size: 13.5, weight: .semibold))
                    .lineLimit(1)
                Spacer()
                Text(session.phaseLabel)
                    .font(.system(size: 9.5, weight: .semibold))
                    .padding(.horizontal, 7)
                    .padding(.vertical, 2.5)
                    .background(
                        session.deliveryGateReason != nil
                            ? Color.orange.opacity(0.24)
                            : (session.adoptGateReady ? Color.green.opacity(0.22) : Color.blue.opacity(0.22))
                    )
                    .foregroundColor(
                        session.deliveryGateReason != nil
                            ? .orange
                            : (session.adoptGateReady ? Color(red: 0.55, green: 0.90, blue: 0.65) : Color(red: 0.55, green: 0.78, blue: 1.0))
                    )
                    .clipShape(Capsule())
            }

            HStack(spacing: 5) {
                ForEach(session.repos, id: \.self) { repo in
                    Text(repo)
                        .font(.system(size: 9.5, weight: .medium, design: .monospaced))
                        .padding(.horizontal, 6)
                        .padding(.vertical, 1.5)
                        .background(Color.white.opacity(0.07))
                        .foregroundColor(.white.opacity(0.76))
                        .clipShape(RoundedRectangle(cornerRadius: 4))
                }
                Spacer()
                if session.collectedCount > 0 {
                    Text("回収済 \(session.collectedCount)席")
                        .font(.system(size: 9.5, weight: .medium))
                        .foregroundColor(Color(red: 0.55, green: 0.90, blue: 0.65))
                }
            }

            // 合議状態レール（Consensus State Strip）
            if let cons = viewModel.topicDetail?.consensus {
                HStack(spacing: 6) {
                    Text(cons.stageLabel)
                        .font(.system(size: 9, weight: .bold))
                        .padding(.horizontal, 6)
                        .padding(.vertical, 2)
                        .background(cons.autoProceed ? Color.green.opacity(0.24) : (cons.requiresChair ? Color.orange.opacity(0.24) : Color.cyan.opacity(0.20)))
                        .foregroundColor(cons.autoProceed ? Color(red: 0.55, green: 0.92, blue: 0.68) : (cons.requiresChair ? .orange : .cyan))
                        .clipShape(Capsule())
                        .fixedSize()
                    Text(cons.recommendedAction)
                        .font(.system(size: 9.5))
                        .foregroundColor(.white.opacity(0.76))
                        .lineLimit(1)
                    Spacer(minLength: 4)
                    Button("合議判定") {
                        onEvaluateConsensus?(false)
                    }
                    .buttonStyle(.bordered)
                    .controlSize(.mini)
                }
                .padding(.top, 2)
            } else {
                HStack(spacing: 6) {
                    Text("合議ステータス未読込")
                        .font(.system(size: 9.5))
                        .foregroundColor(.white.opacity(0.45))
                    Spacer()
                    Button("合議判定") {
                        onEvaluateConsensus?(false)
                    }
                    .buttonStyle(.bordered)
                    .controlSize(.mini)
                }
                .padding(.top, 1)
            }
        }
        .padding(10)
        .background(bgCard)
        .overlay(
            RoundedRectangle(cornerRadius: 9)
                .stroke(borderSubtle, lineWidth: 1)
        )
        .clipShape(RoundedRectangle(cornerRadius: 9))
    }

    private func detailDrawerCard(_ session: RoundtableSession) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 4) {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 4) {
                        ForEach(DetailTab.allCases) { tab in
                            let active = (viewModel.detailTab == tab)
                            Button {
                                viewModel.detailTab = tab
                            } label: {
                                Text(tab.rawValue)
                                    .font(.system(size: 9.5, weight: active ? .bold : .medium))
                                    .foregroundColor(active ? .white : .white.opacity(0.72))
                                    .lineLimit(1)
                                    .fixedSize()
                                    .padding(.horizontal, 7)
                                    .padding(.vertical, 3.5)
                                    .background(active ? Color.blue.opacity(0.38) : Color.white.opacity(0.06))
                                    .clipShape(RoundedRectangle(cornerRadius: 5))
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }
                if let stale = viewModel.topicDetail?.staleCount, stale > 0 {
                    Text("版ズレ\(stale)")
                        .font(.system(size: 8.5, weight: .bold))
                        .fixedSize()
                        .padding(.horizontal, 5)
                        .padding(.vertical, 2)
                        .background(Color.orange.opacity(0.24))
                        .foregroundColor(.orange)
                        .clipShape(Capsule())
                }
            }

            if let detail = viewModel.topicDetail {
                switch viewModel.detailTab {
                case .spec:
                    if let ver = detail.latestSpecVersion {
                        Text("最新採用版: \(ver)")
                            .font(.system(size: 10, weight: .semibold, design: .monospaced))
                            .foregroundColor(Color(red: 0.55, green: 0.90, blue: 0.65))
                        Text(detail.latestSpecMarkdown.isEmpty ? "（本文なし）" : detail.latestSpecMarkdown)
                            .font(.system(size: 10, design: .monospaced))
                            .foregroundColor(.white.opacity(0.86))
                            .lineLimit(8)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .padding(7)
                            .background(Color.black.opacity(0.22))
                            .clipShape(RoundedRectangle(cornerRadius: 6))
                    } else {
                        Text("まだ採用された Spec はありません。")
                            .font(.system(size: 10))
                            .foregroundColor(.white.opacity(0.55))
                    }

                case .memory:
                    memoryTabContent(detail)

                case .conflicts:
                    conflictsAndQuestionsTabContent(session, detail: detail)

                case .ideas:
                    ideasTabContent(detail)

                case .handoff:
                    ForEach(detail.handoffs.prefix(3)) { h in
                        HStack {
                            Text("\(h.worktreeBranch) (\(h.specVersion))")
                                .font(.system(size: 10, design: .monospaced))
                                .lineLimit(1)
                            Spacer()
                            if h.stale {
                                Text("stale")
                                    .font(.system(size: 8.5, weight: .bold))
                                    .foregroundColor(.orange)
                            }
                            Text(h.provider)
                                .font(.system(size: 9.5))
                                .foregroundColor(.white.opacity(0.6))
                        }
                    }
                    HStack(spacing: 5) {
                        Picker("", selection: $viewModel.handoffProvider) {
                            ForEach(["codex", "claude", "devin", "cursor", "antigravity", "muse", "hermes", "q", "grok"], id: \.self) { p in
                                Text(AIProvider(rawValue: p)?.displayName ?? p).tag(p)
                            }
                        }
                        .labelsHidden()
                        .frame(width: 82)
                        .controlSize(.mini)
                        TextField("ブランチ名 (例: feat/\(session.slug))", text: $viewModel.handoffBranch)
                            .textFieldStyle(.plain)
                            .font(.system(size: 10))
                            .padding(5)
                            .background(Color.black.opacity(0.25))
                            .clipShape(RoundedRectangle(cornerRadius: 5))
                        Button("作成＆コピー") {
                            let br = viewModel.handoffBranch.trimmingCharacters(in: .whitespacesAndNewlines)
                            onHandoffImpl?(viewModel.handoffProvider, br.isEmpty ? "feat/\(session.slug)" : br, viewModel.handoffScope) { ok in
                                if ok {
                                    viewModel.handoffBranch = ""
                                }
                            }
                        }
                        .buttonStyle(.bordered)
                        .controlSize(.mini)
                    }
                    if let results = detail.implResults, !results.isEmpty {
                        Divider().background(borderSubtle)
                        ForEach(results.prefix(3)) { r in
                            HStack(spacing: 5) {
                                Image(systemName: r.stale ? "exclamationmark.triangle.fill" : "checkmark.seal.fill")
                                    .font(.system(size: 9))
                                    .foregroundColor(r.stale ? .orange : .green)
                                Text(r.summary)
                                    .font(.system(size: 9.5))
                                    .lineLimit(1)
                                Spacer()
                                Text(r.commitSha.isEmpty ? r.implementedSpecVersion : String(r.commitSha.prefix(7)))
                                    .font(.system(size: 8.5, design: .monospaced))
                                    .foregroundColor(.white.opacity(0.55))
                            }
                        }
                    }
                    Divider().background(borderSubtle)
                    ForEach(detail.learningCards.prefix(4)) { c in
                        HStack(spacing: 6) {
                            Image(systemName: c.status == "understood" ? "checkmark.circle.fill" : "bookmark.fill")
                                .font(.system(size: 9.5))
                                .foregroundColor(c.status == "understood" ? .green : .yellow)
                            Text(c.title)
                                .font(.system(size: 10))
                                .lineLimit(1)
                            Spacer()
                            Text(c.status == "understood" ? "理解済" : "後で")
                                .font(.system(size: 9))
                                .foregroundColor(.white.opacity(0.55))
                        }
                    }
                    HStack(spacing: 6) {
                        TextField("学びのタイトル...", text: $viewModel.learningTitle)
                            .textFieldStyle(.plain)
                            .font(.system(size: 10))
                            .padding(5)
                            .background(Color.black.opacity(0.25))
                            .clipShape(RoundedRectangle(cornerRadius: 5))
                        Button("理解済") {
                            let t = viewModel.learningTitle.trimmingCharacters(in: .whitespacesAndNewlines)
                            guard !t.isEmpty else { return }
                            onRecordLearning?(t, "understood", viewModel.learningMemo)
                            viewModel.learningTitle = ""
                            viewModel.learningMemo = ""
                        }
                        .buttonStyle(.bordered)
                        .controlSize(.mini)
                    }
                }
            } else {
                Text("詳細データを読み込み中...")
                    .font(.system(size: 10))
                    .foregroundColor(.white.opacity(0.55))
            }
        }
        .padding(10)
        .background(Color.blue.opacity(0.08))
        .overlay(
            RoundedRectangle(cornerRadius: 9)
                .stroke(Color.blue.opacity(0.32), lineWidth: 1)
        )
        .clipShape(RoundedRectangle(cornerRadius: 9))
    }

    @ViewBuilder
    private func memoryTabContent(_ detail: TopicDetailResponse) -> some View {
        let counts = detail.memory?.actorCounts ?? [:]
        HStack(spacing: 6) {
            TextField("記憶を横断検索（日本語OK）...", text: $viewModel.memoryQuery)
                .textFieldStyle(.plain)
                .font(.system(size: 10))
                .padding(5)
                .background(Color.black.opacity(0.25))
                .clipShape(RoundedRectangle(cornerRadius: 5))
            Button("検索") {
                onSearchMemory?(viewModel.memoryQuery, viewModel.memoryActorFilter)
            }
            .buttonStyle(.bordered)
            .controlSize(.mini)
            Button("Sleep統合") {
                onConsolidateMemory?()
            }
            .buttonStyle(.bordered)
            .controlSize(.mini)
        }
        HStack(spacing: 5) {
            ForEach([("all", "すべて"), ("human", "人間(\(counts["human"] ?? 0))"), ("ai", "AI(\(counts["ai"] ?? 0))"), ("system", "自動(\(counts["system"] ?? 0))")], id: \.0) { key, label in
                let sel = viewModel.memoryActorFilter == key
                Button(label) {
                    viewModel.memoryActorFilter = key
                    if !viewModel.memoryQuery.isEmpty {
                        onSearchMemory?(viewModel.memoryQuery, key)
                    }
                }
                .font(.system(size: 9, weight: sel ? .bold : .regular))
                .padding(.horizontal, 6)
                .padding(.vertical, 2)
                .background(sel ? Color.cyan.opacity(0.28) : Color.white.opacity(0.06))
                .foregroundColor(sel ? .white : .white.opacity(0.7))
                .clipShape(Capsule())
                .buttonStyle(.plain)
            }
        }
        let baseEvents = viewModel.memorySearchResults ?? (detail.memory?.events ?? [])
        let filtered = baseEvents.filter { viewModel.memoryActorFilter == "all" || $0.actorType == viewModel.memoryActorFilter }
        VStack(alignment: .leading, spacing: 4) {
            ForEach(filtered.prefix(4)) { ev in
                VStack(alignment: .leading, spacing: 2) {
                    HStack(spacing: 4) {
                        Text(ev.actorType == "human" ? "人間" : (ev.actorType == "ai" ? "AI:\(ev.provider.isEmpty ? ev.actorId : ev.provider)" : "自動"))
                            .font(.system(size: 8.5, weight: .bold))
                            .padding(.horizontal, 4)
                            .padding(.vertical, 1)
                            .background(ev.actorType == "human" ? Color.orange.opacity(0.24) : (ev.actorType == "ai" ? Color.blue.opacity(0.25) : Color.green.opacity(0.24)))
                            .foregroundColor(ev.actorType == "human" ? .orange : (ev.actorType == "ai" ? .cyan : Color(red: 0.55, green: 0.92, blue: 0.68)))
                            .clipShape(RoundedRectangle(cornerRadius: 3))
                        Text(ev.title)
                            .font(.system(size: 10, weight: .semibold))
                            .lineLimit(1)
                    }
                    Text(ev.content)
                        .font(.system(size: 9.5))
                        .foregroundColor(.white.opacity(0.75))
                        .lineLimit(1)
                    Text(ev.sourceUri)
                        .font(.system(size: 8.5, design: .monospaced))
                        .foregroundColor(.white.opacity(0.45))
                        .lineLimit(1)
                }
                .padding(5)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(Color.black.opacity(0.20))
                .clipShape(RoundedRectangle(cornerRadius: 5))
            }
        }
    }

    @ViewBuilder
    private func conflictsAndQuestionsTabContent(_ session: RoundtableSession, detail: TopicDetailResponse) -> some View {
        let conflicts = detail.memory?.conflicts ?? []
        let questions = detail.memory?.questions ?? []
        if !conflicts.isEmpty {
            ForEach(conflicts.prefix(2)) { conf in
                VStack(alignment: .leading, spacing: 3) {
                    HStack {
                        Text("対立: \(conf.title)")
                            .font(.system(size: 10, weight: .bold))
                            .foregroundColor(.orange)
                            .lineLimit(1)
                        Spacer()
                        Text(conf.status)
                            .font(.system(size: 8.5, weight: .semibold))
                            .foregroundColor(.white.opacity(0.65))
                    }
                    ForEach(conf.prototypes.prefix(3)) { p in
                        HStack(spacing: 5) {
                            Image(systemName: p.passed ? "checkmark.circle.fill" : "xmark.circle.fill")
                                .font(.system(size: 9))
                                .foregroundColor(p.passed ? .green : .red)
                            Text("\(p.label) (\(p.owner))")
                                .font(.system(size: 9.5))
                                .lineLimit(1)
                            Spacer()
                            Text(String(format: "%.0f点", p.score))
                                .font(.system(size: 9.5, weight: .bold, design: .monospaced))
                            if let ms = p.latencyMs {
                                Text(String(format: "%.0fms", ms))
                                    .font(.system(size: 8.5, design: .monospaced))
                                    .foregroundColor(.white.opacity(0.55))
                            }
                        }
                    }
                    if conf.status != "resolved",
                       let winner = conf.prototypes
                        .filter(\.passed)
                        .min(by: { a, b in
                            if a.score != b.score { return a.score > b.score }
                            let la = a.latencyMs ?? .infinity
                            let lb = b.latencyMs ?? .infinity
                            if la != lb { return la < lb }
                            return a.id < b.id
                        }) {
                        Button("勝案(\(winner.label))で確定") {
                            onResolveConflict?(conf.conflictId, winner.id, "実測比較スコア \(winner.score) 点で採用")
                        }
                        .buttonStyle(.borderedProminent)
                        .tint(.orange)
                        .controlSize(.mini)
                    }
                }
                .padding(6)
                .background(Color.orange.opacity(0.08))
                .clipShape(RoundedRectangle(cornerRadius: 6))
            }
        }
        VStack(alignment: .leading, spacing: 4) {
            ForEach(questions.prefix(3)) { q in
                VStack(alignment: .leading, spacing: 2) {
                    HStack(spacing: 4) {
                        if q.blocking && q.status == "open" {
                            Text("BLOCKING")
                                .font(.system(size: 8, weight: .bold))
                                .padding(.horizontal, 4)
                                .padding(.vertical, 1)
                                .background(Color.red.opacity(0.3))
                                .foregroundColor(Color(red: 1.0, green: 0.65, blue: 0.65))
                                .clipShape(RoundedRectangle(cornerRadius: 3))
                        }
                        Text("\(q.fromActorId) → @\(q.toActorId)")
                            .font(.system(size: 9, weight: .semibold, design: .monospaced))
                            .foregroundColor(.cyan)
                        Spacer()
                        Text(q.status == "open" ? "未回答" : "回答済")
                            .font(.system(size: 8.5))
                            .foregroundColor(q.status == "open" ? .orange : .green)
                    }
                    Text(q.questionText)
                        .font(.system(size: 9.5))
                        .lineLimit(2)
                    if q.status == "open" {
                        HStack(spacing: 4) {
                            TextField("回答を入力...", text: Binding(
                                get: { viewModel.answerDrafts[q.questionId] ?? "" },
                                set: { viewModel.answerDrafts[q.questionId] = $0 }
                            ))
                            .textFieldStyle(.plain)
                            .font(.system(size: 9.5))
                            .padding(4)
                            .background(Color.black.opacity(0.25))
                            .clipShape(RoundedRectangle(cornerRadius: 4))
                            Button("回答") {
                                let txt = (viewModel.answerDrafts[q.questionId] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
                                guard !txt.isEmpty else { return }
                                onAnswerQuestion?(q.questionId, txt, q.toActorId)
                                viewModel.answerDrafts[q.questionId] = ""
                            }
                            .buttonStyle(.bordered)
                            .controlSize(.mini)
                        }
                    }
                }
                .padding(5)
                .background(Color.black.opacity(0.2))
                .clipShape(RoundedRectangle(cornerRadius: 5))
            }
            HStack(spacing: 4) {
                Picker("", selection: $viewModel.newQuestionTarget) {
                    ForEach(["antigravity", "claude", "codex", "gemini", "grok", "devin", "muse", "hermes", "q", "chatgpt", "cursor"], id: \.self) { p in
                        Text("@\(AIProvider(rawValue: p)?.shortLabel ?? p)").tag(p)
                    }
                }
                .labelsHidden()
                .frame(width: 84)
                .controlSize(.mini)
                TextField("名指し質問を追加...", text: $viewModel.newQuestionText)
                    .textFieldStyle(.plain)
                    .font(.system(size: 9.5))
                    .padding(4)
                    .background(Color.black.opacity(0.25))
                    .clipShape(RoundedRectangle(cornerRadius: 4))
                Button("質問") {
                    let qt = viewModel.newQuestionText.trimmingCharacters(in: .whitespacesAndNewlines)
                    guard !qt.isEmpty else { return }
                    onAskQuestion?(viewModel.newQuestionTarget, qt, viewModel.newQuestionBlocking)
                    viewModel.newQuestionText = ""
                }
                .buttonStyle(.bordered)
                .controlSize(.mini)
            }
        }
    }

    @ViewBuilder
    private func ideasTabContent(_ detail: TopicDetailResponse) -> some View {
        let ideas = detail.memory?.ideas ?? []
        if ideas.isEmpty {
            Text("抽出された改善アイデアはまだありません。")
                .font(.system(size: 10))
                .foregroundColor(.white.opacity(0.55))
        } else {
            ForEach(ideas.prefix(4)) { idea in
                HStack(alignment: .top, spacing: 6) {
                    VStack(alignment: .leading, spacing: 2) {
                        HStack(spacing: 4) {
                            Text("★\(idea.impactScore)")
                                .font(.system(size: 8.5, weight: .bold, design: .monospaced))
                                .foregroundColor(.yellow)
                            Text(idea.provider.isEmpty ? idea.actorId : idea.provider)
                                .font(.system(size: 8.5))
                                .foregroundColor(.white.opacity(0.55))
                            Text(idea.title)
                                .font(.system(size: 10, weight: .semibold))
                                .lineLimit(1)
                        }
                        Text(idea.detail)
                            .font(.system(size: 9.5))
                            .foregroundColor(.white.opacity(0.75))
                            .lineLimit(2)
                    }
                    Spacer(minLength: 4)
                    if idea.status == "open" {
                        Button("次議題へ昇格") {
                            onPromoteIdea?(idea)
                        }
                        .buttonStyle(.borderedProminent)
                        .tint(.purple)
                        .controlSize(.mini)
                        .fixedSize()
                    } else {
                        Text("昇格済")
                            .font(.system(size: 8.5, weight: .bold))
                            .foregroundColor(.purple.opacity(0.9))
                            .fixedSize()
                    }
                }
                .padding(5)
                .background(Color.black.opacity(0.20))
                .clipShape(RoundedRectangle(cornerRadius: 5))
            }
        }
    }

    private func deliveryGateCard(_ reason: String) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 5) {
                Image(systemName: "exclamationmark.shield.fill")
                    .font(.system(size: 11))
                    .foregroundColor(.orange)
                Text("送達確認ゲート（自動再送停止中）")
                    .font(.system(size: 11, weight: .bold))
                    .foregroundColor(.orange)
            }
            Text(reason)
                .font(.system(size: 10.5))
                .foregroundColor(.white.opacity(0.9))
                .fixedSize(horizontal: false, vertical: true)

            Button {
                onCollectResponses?()
            } label: {
                HStack(spacing: 4) {
                    Image(systemName: "arrow.triangle.2.circlepath")
                        .font(.system(size: 10))
                    Text("回答を再収集して照合")
                        .font(.system(size: 10.5, weight: .semibold))
                }
            }
            .buttonStyle(.borderedProminent)
            .tint(.orange)
            .controlSize(.small)
        }
        .padding(10)
        .background(Color.orange.opacity(0.11))
        .overlay(
            RoundedRectangle(cornerRadius: 9)
                .stroke(Color.orange.opacity(0.45), lineWidth: 1)
        )
        .clipShape(RoundedRectangle(cornerRadius: 9))
    }

    private func adoptionGateCard(_ session: RoundtableSession) -> some View {
        let targets = viewModel.selectedTargetProviders()
        let targetLabels = targets.compactMap { AIProvider(rawValue: $0)?.displayName ?? $0 }.joined(separator: ", ")

        return VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 5) {
                Image(systemName: "checkmark.seal.fill")
                    .font(.system(size: 11))
                    .foregroundColor(Color(red: 0.45, green: 0.88, blue: 0.62))
                Text("採用判断ゲート")
                    .font(.system(size: 11, weight: .bold))
                    .foregroundColor(Color(red: 0.55, green: 0.92, blue: 0.68))
                Spacer()
                if let ver = session.latestSpecVersion {
                    Text("現行: \(ver)")
                        .font(.system(size: 9, weight: .semibold, design: .monospaced))
                        .foregroundColor(.white.opacity(0.65))
                }
            }
            if let summary = session.adoptGateSummary {
                Text(summary)
                    .font(.system(size: 10.5))
                    .foregroundColor(.white.opacity(0.9))
                    .fixedSize(horizontal: false, vertical: true)
            }

            if !session.comparisonNotes.isEmpty {
                VStack(alignment: .leading, spacing: 3) {
                    ForEach(session.comparisonNotes, id: \.self) { note in
                        Text("• \(note)")
                            .font(.system(size: 10))
                            .foregroundColor(.white.opacity(0.82))
                            .lineLimit(2)
                    }
                }
                .padding(7)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(Color.black.opacity(0.22))
                .clipShape(RoundedRectangle(cornerRadius: 6))
            }

            HStack(spacing: 8) {
                Button("全席の回答を統合して採用案を作成") {
                    if viewModel.adoptSpecText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                        viewModel.adoptSpecText = session.suggestedSpecDraft.isEmpty
                            ? session.comparisonNotes.map { "- \($0)" }.joined(separator: "\n")
                            : session.suggestedSpecDraft
                    }
                    if viewModel.adoptReasonText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                        viewModel.adoptReasonText = session.suggestedReasonDraft.isEmpty
                            ? "各席の提案要点を統合採用"
                            : session.suggestedReasonDraft
                    }
                    viewModel.showAdoptForm = true
                }
                .buttonStyle(.borderedProminent)
                .tint(Color(red: 0.20, green: 0.66, blue: 0.44))
                .controlSize(.small)

                Button("引用リレー作成＆コピー") {
                    onRelayRound?(session.adoptGateSummary ?? "差分を1案に統合して", targets)
                }
                .buttonStyle(.bordered)
                .controlSize(.small)
                .disabled(targets.isEmpty)
            }

            Text(targets.isEmpty ? "引用リレー送信先: 席のチェックを入れてください" : "引用リレー対象: \(targetLabels)（クリップボードにコピーされます）")
                .font(.system(size: 9))
                .foregroundColor(.white.opacity(0.58))

            if viewModel.showAdoptForm {
                VStack(alignment: .leading, spacing: 6) {
                    Text("採用 Spec（編集可）")
                        .font(.system(size: 9.5, weight: .semibold))
                        .foregroundColor(.white.opacity(0.75))
                    TextEditor(text: $viewModel.adoptSpecText)
                        .font(.system(size: 10.5))
                        .frame(minHeight: 62, maxHeight: 110)
                        .scrollContentBackground(.hidden)
                        .padding(5)
                        .background(Color.black.opacity(0.28))
                        .clipShape(RoundedRectangle(cornerRadius: 6))
                    Text("採用理由（ADR記録用）")
                        .font(.system(size: 9.5, weight: .semibold))
                        .foregroundColor(.white.opacity(0.75))
                    TextField("人間が採用する理由...", text: $viewModel.adoptReasonText)
                        .textFieldStyle(.plain)
                        .font(.system(size: 10.5))
                        .padding(6)
                        .background(Color.black.opacity(0.28))
                        .clipShape(RoundedRectangle(cornerRadius: 6))
                    HStack {
                        Button("この内容で Spec 確定・保存") {
                            let spec = viewModel.adoptSpecText.trimmingCharacters(in: .whitespacesAndNewlines)
                            let why = viewModel.adoptReasonText.trimmingCharacters(in: .whitespacesAndNewlines)
                            guard !spec.isEmpty, !why.isEmpty else { return }
                            onAdoptSpec?(spec, why)
                            viewModel.adoptSpecText = ""
                            viewModel.adoptReasonText = ""
                            viewModel.showAdoptForm = false
                        }
                        .buttonStyle(.borderedProminent)
                        .tint(.green)
                        .controlSize(.small)
                        Button("キャンセル") { viewModel.showAdoptForm = false }
                            .buttonStyle(.bordered)
                            .controlSize(.small)
                    }
                }
                .padding(.top, 3)
            }
        }
        .padding(10)
        .background(Color.green.opacity(0.09))
        .overlay(
            RoundedRectangle(cornerRadius: 9)
                .stroke(Color.green.opacity(0.38), lineWidth: 1)
        )
        .clipShape(RoundedRectangle(cornerRadius: 9))
    }

    private func implementationHandoffCard(_ session: RoundtableSession) -> some View {
        let handoffs = viewModel.topicDetail?.handoffs ?? []
        let activeHid = viewModel.implResultHandoffId.isEmpty ? (handoffs.first?.id ?? "") : viewModel.implResultHandoffId
        return VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 5) {
                Image(systemName: "arrow.triangle.branch")
                    .font(.system(size: 11))
                    .foregroundColor(.cyan)
                Text("実装への受渡・結果の返却 (\(session.latestSpecVersion ?? ""))")
                    .font(.system(size: 11, weight: .bold))
                    .foregroundColor(.cyan)
                Spacer()
                Button(viewModel.showImplReturnForm ? "返却フォームを閉じる" : "実装結果を戻す") {
                    viewModel.showImplReturnForm.toggle()
                    if viewModel.implResultHandoffId.isEmpty, let first = handoffs.first?.id {
                        viewModel.implResultHandoffId = first
                    }
                }
                .buttonStyle(.bordered)
                .controlSize(.mini)
            }

            if state.widthMode == .wide {
                HStack(spacing: 6) {
                    Picker("", selection: $viewModel.handoffProvider) {
                        ForEach(["codex", "claude", "devin", "cursor", "antigravity", "muse", "hermes", "q", "grok"], id: \.self) { p in
                            Text(AIProvider(rawValue: p)?.displayName ?? p).tag(p)
                        }
                    }
                    .labelsHidden()
                    .frame(width: 92)
                    .controlSize(.small)

                    TextField("ブランチ (feat/\(session.slug))", text: $viewModel.handoffBranch)
                        .textFieldStyle(.plain)
                        .font(.system(size: 10))
                        .padding(5)
                        .background(Color.black.opacity(0.25))
                        .clipShape(RoundedRectangle(cornerRadius: 5))

                    Button("実装依頼を作成＆コピー") {
                        let br = viewModel.handoffBranch.trimmingCharacters(in: .whitespacesAndNewlines)
                        onHandoffImpl?(viewModel.handoffProvider, br.isEmpty ? "feat/\(session.slug)" : br, viewModel.handoffScope) { ok in
                            if ok {
                                viewModel.handoffBranch = ""
                            }
                        }
                    }
                    .buttonStyle(.borderedProminent)
                    .tint(.cyan)
                    .controlSize(.small)
                    .fixedSize()
                }
            } else {
                VStack(alignment: .leading, spacing: 5) {
                    TextField("ブランチ (feat/\(session.slug))", text: $viewModel.handoffBranch)
                        .textFieldStyle(.plain)
                        .font(.system(size: 10))
                        .padding(5)
                        .background(Color.black.opacity(0.25))
                        .clipShape(RoundedRectangle(cornerRadius: 5))
                    HStack(spacing: 6) {
                        Picker("", selection: $viewModel.handoffProvider) {
                            ForEach(["codex", "claude", "devin", "cursor", "antigravity", "muse", "hermes", "q", "grok"], id: \.self) { p in
                                Text(AIProvider(rawValue: p)?.displayName ?? p).tag(p)
                            }
                        }
                        .labelsHidden()
                        .frame(width: 92)
                        .controlSize(.small)
                        Spacer()
                        Button("実装依頼を作成＆コピー") {
                            let br = viewModel.handoffBranch.trimmingCharacters(in: .whitespacesAndNewlines)
                            onHandoffImpl?(viewModel.handoffProvider, br.isEmpty ? "feat/\(session.slug)" : br, viewModel.handoffScope) { ok in
                                if ok {
                                    viewModel.handoffBranch = ""
                                }
                            }
                        }
                        .buttonStyle(.borderedProminent)
                        .tint(.cyan)
                        .controlSize(.small)
                        .fixedSize()
                    }
                }
            }

            if !viewModel.lastCopiedHandoffPrompt.isEmpty {
                HStack(spacing: 5) {
                    Image(systemName: "doc.on.clipboard.fill")
                        .font(.system(size: 9))
                        .foregroundColor(.green)
                    Text("依頼文をコピー済み（担当 AI にそのまま貼付してください）")
                        .font(.system(size: 9))
                        .foregroundColor(.white.opacity(0.75))
                    Spacer()
                    Button("再コピー") {
                        onCopyPrompt?(viewModel.lastCopiedHandoffPrompt)
                    }
                    .buttonStyle(.bordered)
                    .controlSize(.mini)
                }
            }

            if viewModel.showImplReturnForm {
                VStack(alignment: .leading, spacing: 5) {
                    if !handoffs.isEmpty {
                        Picker("対象 Handoff", selection: $viewModel.implResultHandoffId) {
                            ForEach(handoffs.prefix(5)) { h in
                                Text("\(h.provider) / \(h.worktreeBranch) (\(h.specVersion))").tag(h.id)
                            }
                        }
                        .controlSize(.mini)
                    }
                    TextField("実装結果の要約（必須）...", text: $viewModel.implResultSummary)
                        .textFieldStyle(.plain)
                        .font(.system(size: 10))
                        .padding(5)
                        .background(Color.black.opacity(0.25))
                        .clipShape(RoundedRectangle(cornerRadius: 5))
                    HStack(spacing: 5) {
                        TextField("検証証拠（例: pytest 71 passed）", text: $viewModel.implResultEvidence)
                            .textFieldStyle(.plain)
                            .font(.system(size: 10))
                            .padding(5)
                            .background(Color.black.opacity(0.25))
                            .clipShape(RoundedRectangle(cornerRadius: 5))
                        TextField("commit/PR", text: $viewModel.implResultCommit)
                            .textFieldStyle(.plain)
                            .font(.system(size: 10))
                            .frame(width: 90)
                            .padding(5)
                            .background(Color.black.opacity(0.25))
                            .clipShape(RoundedRectangle(cornerRadius: 5))
                    }
                    Button("結果を円卓へ保存") {
                        let sum = viewModel.implResultSummary.trimmingCharacters(in: .whitespacesAndNewlines)
                        guard !activeHid.isEmpty, !sum.isEmpty else { return }
                        onRecordImplResult?(activeHid, sum, viewModel.implResultEvidence, viewModel.implResultCommit) { ok in
                            if ok {
                                viewModel.implResultSummary = ""
                                viewModel.implResultEvidence = ""
                                viewModel.implResultCommit = ""
                                viewModel.showImplReturnForm = false
                            }
                        }
                    }
                    .buttonStyle(.borderedProminent)
                    .tint(.green)
                    .controlSize(.mini)
                    .disabled(activeHid.isEmpty || viewModel.implResultSummary.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
                .padding(.top, 2)
            }
        }
        .padding(10)
        .background(Color.cyan.opacity(0.08))
        .overlay(
            RoundedRectangle(cornerRadius: 9)
                .stroke(Color.cyan.opacity(0.35), lineWidth: 1)
        )
        .clipShape(RoundedRectangle(cornerRadius: 9))
    }

    private func sectionHeader(_ title: String, count: Int) -> some View {
        HStack {
            Text(title)
                .font(.system(size: 10, weight: .semibold))
                .foregroundColor(.white.opacity(0.54))
            Spacer()
            Text("\(count)")
                .font(.system(size: 10, weight: .medium, design: .monospaced))
                .foregroundColor(.white.opacity(0.42))
        }
        .padding(.horizontal, 2)
    }

    private func threadRow(_ thread: SeatThread) -> some View {
        let isFocused = state.activeRightProvider == thread.provider
        let isIncluded = !viewModel.excludedSeatIds.contains(thread.id) && thread.provider != .chrome
        let matchingSessions = viewModel.discoveredSessions.filter { $0.provider == thread.provider.rawValue }

        return HStack(alignment: .top, spacing: 8) {
            if thread.provider != .chrome {
                Button {
                    viewModel.toggleSeatSelection(thread.id)
                } label: {
                    Image(systemName: isIncluded ? "checkmark.square.fill" : "square")
                        .font(.system(size: 12))
                        .foregroundColor(isIncluded ? thread.provider.accentColor : .white.opacity(0.3))
                }
                .buttonStyle(.plain)
                .padding(.top, 3)
                .help("この席を次回送信の対象に含める/外す")
            }

            Image(systemName: thread.provider.sfSymbol)
                .font(.system(size: 12.5))
                .foregroundColor(thread.provider.accentColor)
                .frame(width: 18, height: 18)
                .padding(.top, 2)

            VStack(alignment: .leading, spacing: 3.5) {
                HStack(spacing: 6) {
                    Text(thread.title)
                        .font(.system(size: 11.5, weight: .semibold))
                        .lineLimit(1)
                    Spacer(minLength: 4)
                    statusBadge(thread.status)
                    Text(thread.updatedAgo)
                        .font(.system(size: 9.5, design: .monospaced))
                        .foregroundColor(.white.opacity(0.45))
                }

                HStack(spacing: 5) {
                    Text(thread.role)
                        .font(.system(size: 9, weight: .semibold))
                        .padding(.horizontal, 5)
                        .padding(.vertical, 1.5)
                        .background(thread.provider.accentColor.opacity(0.16))
                        .foregroundColor(thread.provider.accentColor)
                        .clipShape(RoundedRectangle(cornerRadius: 4))

                    if let badge = viewModel.topicDetail?.aiProfiles?.first(where: { $0.provider == thread.provider.rawValue })?.shortBadge {
                        Text(badge)
                            .font(.system(size: 8.5, weight: .medium))
                            .padding(.horizontal, 4.5)
                            .padding(.vertical, 1.5)
                            .background(Color.white.opacity(0.06))
                            .foregroundColor(.white.opacity(0.70))
                            .clipShape(RoundedRectangle(cornerRadius: 4))
                    }

                    if let ref = thread.threadRef, !ref.isEmpty {
                        HStack(spacing: 2.5) {
                            Image(systemName: "link")
                                .font(.system(size: 8))
                            Text(String(ref.prefix(8)))
                                .font(.system(size: 9, design: .monospaced))
                        }
                        .padding(.horizontal, 4.5)
                        .padding(.vertical, 1.5)
                        .background(Color.white.opacity(0.08))
                        .foregroundColor(.white.opacity(0.75))
                        .clipShape(RoundedRectangle(cornerRadius: 4))
                    } else {
                        Menu {
                            if matchingSessions.isEmpty {
                                Button("ローカルセッションを検索") {
                                    onDiscoverSessions?()
                                }
                            } else {
                                ForEach(matchingSessions.prefix(6)) { cand in
                                    Button("\(cand.title) (\(String(cand.threadRef.prefix(6))))") {
                                        onBindSession?(thread, cand)
                                    }
                                }
                            }
                        } label: {
                            Text("未紐付け")
                                .font(.system(size: 9, weight: .medium))
                                .padding(.horizontal, 4.5)
                                .padding(.vertical, 1.5)
                                .background(Color.white.opacity(0.05))
                                .foregroundColor(.white.opacity(0.55))
                                .clipShape(RoundedRectangle(cornerRadius: 4))
                        }
                        .menuStyle(.borderlessButton)
                        .fixedSize()
                    }
                }

                if !thread.tldr.isEmpty {
                    HStack(alignment: .firstTextBaseline, spacing: 4) {
                        Text("一言")
                            .font(.system(size: 8.5, weight: .bold))
                            .padding(.horizontal, 4)
                            .padding(.vertical, 1)
                            .background(thread.provider.accentColor.opacity(0.22))
                            .foregroundColor(thread.provider.accentColor)
                            .clipShape(RoundedRectangle(cornerRadius: 3))
                        Text(thread.tldr)
                            .font(.system(size: 10.5, weight: .bold))
                            .foregroundColor(.white)
                            .lineLimit(1)
                    }
                }

                Text(thread.summary)
                    .font(.system(size: 10))
                    .foregroundColor(thread.hasCollectedAnswer ? .white.opacity(0.80) : .white.opacity(0.55))
                    .lineLimit(2)
                    .fixedSize(horizontal: false, vertical: true)

                if !thread.keyPoints.isEmpty {
                    VStack(alignment: .leading, spacing: 2) {
                        ForEach(thread.keyPoints.prefix(2), id: \.self) { kp in
                            Text("· \(kp)")
                                .font(.system(size: 9.5))
                                .foregroundColor(.white.opacity(0.68))
                                .lineLimit(1)
                        }
                    }
                }
            }
        }
        .padding(.horizontal, 9)
        .padding(.vertical, 8)
        .background(isFocused ? thread.provider.accentColor.opacity(0.10) : Color.white.opacity(0.032))
        .overlay(
            RoundedRectangle(cornerRadius: 8)
                .stroke(isFocused ? thread.provider.accentColor.opacity(0.48) : Color.white.opacity(0.06), lineWidth: 1)
        )
        .clipShape(RoundedRectangle(cornerRadius: 8))
        .contentShape(Rectangle())
        .onTapGesture {
            viewModel.state.activeRightProvider = thread.provider
            onSnapThread?(thread)
        }
    }

    @ViewBuilder
    private func statusBadge(_ status: SeatStatus) -> some View {
        switch status {
        case .running:
            HStack(spacing: 3) {
                Circle().fill(Color.cyan).frame(width: 5.5, height: 5.5)
                Text("稼働").font(.system(size: 9, weight: .semibold)).foregroundColor(.cyan)
            }
        case .waitingHuman:
            Text("要確認")
                .font(.system(size: 9, weight: .bold))
                .padding(.horizontal, 5)
                .padding(.vertical, 1.5)
                .background(Color.orange.opacity(0.25))
                .foregroundColor(.orange)
                .clipShape(RoundedRectangle(cornerRadius: 4))
        case .done:
            Image(systemName: "checkmark.circle.fill")
                .font(.system(size: 10.5))
                .foregroundColor(.green.opacity(0.85))
        case .error:
            Image(systemName: "exclamationmark.triangle.fill")
                .font(.system(size: 10.5))
                .foregroundColor(.red)
        case .idle:
            Text("待機")
                .font(.system(size: 9))
                .foregroundColor(.white.opacity(0.42))
        }
    }

    private var composerSection: some View {
        let targets = viewModel.selectedTargetProviders()
        let isLive = !viewModel.dispatchDryRun
        return VStack(alignment: .leading, spacing: 5) {
            HStack(spacing: 6) {
                Text("送信先: \(targets.count)席 (\(viewModel.selectedMode.rawValue))")
                    .font(.system(size: 10, weight: .semibold))
                    .foregroundColor(targets.isEmpty ? .orange : .white.opacity(0.66))

                Button {
                    viewModel.dispatchDryRun.toggle()
                } label: {
                    Text(isLive ? "実送信" : "準備のみ")
                        .font(.system(size: 9, weight: .bold))
                        .padding(.horizontal, 6)
                        .padding(.vertical, 2)
                        .background(isLive ? Color.red.opacity(0.28) : Color.white.opacity(0.08))
                        .foregroundColor(isLive ? Color(red: 1.0, green: 0.65, blue: 0.65) : .white.opacity(0.78))
                        .clipShape(Capsule())
                }
                .buttonStyle(.plain)
                .disabled(viewModel.isDispatching)
                .help("準備のみ（安全）⇄ 実送信（Tier 1 送信後自動で準備のみへ戻る）")

                Spacer()
                Text(state.magnetStatusText)
                    .font(.system(size: 9.5))
                    .foregroundColor(.white.opacity(0.5))
                    .lineLimit(1)
            }

            HStack(spacing: 6) {
                TextField("この話題への指示・合議テーマを入力...", text: $viewModel.promptText)
                    .textFieldStyle(.plain)
                    .font(.system(size: 11.5))
                    .padding(.horizontal, 10)
                    .padding(.vertical, 7)
                    .background(Color.white.opacity(0.07))
                    .clipShape(RoundedRectangle(cornerRadius: 8))

                Button {
                    let text = viewModel.promptText.trimmingCharacters(in: .whitespacesAndNewlines)
                    guard !text.isEmpty else { return }
                    onCopyPrompt?(text)
                } label: {
                    Image(systemName: "doc.on.doc")
                        .font(.system(size: 10.5))
                        .foregroundColor(.white.opacity(0.8))
                        .padding(7.5)
                        .background(Color.white.opacity(0.08))
                        .clipShape(RoundedRectangle(cornerRadius: 8))
                }
                .buttonStyle(.plain)
                .help("手動貼付用に入力をクリップボードへコピー")

                Button {
                    let text = viewModel.promptText.trimmingCharacters(in: .whitespacesAndNewlines)
                    guard !text.isEmpty, !targets.isEmpty, !viewModel.isDispatching else { return }
                    let currentDryRun = viewModel.dispatchDryRun
                    // 二重実送信を防ぐため、送信開始時点で即ロック＋準備のみへ戻す
                    viewModel.isDispatching = true
                    if !currentDryRun {
                        viewModel.dispatchDryRun = true
                    }
                    if let handler = onDispatchPrompt {
                        handler(text, viewModel.selectedMode, targets, currentDryRun) { ok in
                            viewModel.isDispatching = false
                            if ok {
                                viewModel.promptText = ""
                            }
                        }
                    } else {
                        viewModel.isDispatching = false
                    }
                } label: {
                    HStack(spacing: 4) {
                        Image(systemName: viewModel.isDispatching ? "hourglass" : "paperplane.fill")
                            .font(.system(size: 10.5))
                        Text(viewModel.isDispatching ? "送信中..." : (isLive ? "実送信" : "分散送信"))
                            .font(.system(size: 11, weight: .semibold))
                    }
                    .foregroundColor(.white)
                    .padding(.horizontal, 10)
                    .padding(.vertical, 7)
                    .background(
                        (targets.isEmpty || viewModel.isDispatching)
                            ? Color.gray.opacity(0.4)
                            : (isLive ? Color(red: 0.82, green: 0.30, blue: 0.25) : Color(red: 0.25, green: 0.52, blue: 0.96))
                    )
                    .clipShape(RoundedRectangle(cornerRadius: 8))
                }
                .buttonStyle(.plain)
                .disabled(targets.isEmpty || viewModel.isDispatching)
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .background(Color.white.opacity(0.02))
    }

    private func metricKindLabel(_ kind: String) -> String {
        switch kind {
        case "quota": return "枠"
        case "context": return "文脈"
        default: return "--"
        }
    }

    private var usageFooterSection: some View {
        VStack(spacing: 0) {
            if state.usageExpanded {
                VStack(spacing: 6) {
                    ForEach(state.usages) { u in
                        let pct = u.usedPercent
                        HStack(spacing: 7) {
                            Image(systemName: u.provider.sfSymbol)
                                .font(.system(size: 10))
                                .foregroundColor(u.provider.accentColor)
                                .frame(width: 14)
                            Text(u.provider.displayName)
                                .font(.system(size: 10.5, weight: .medium))
                                .frame(width: 72, alignment: .leading)
                            Text(metricKindLabel(u.metricKind))
                                .font(.system(size: 8.5, weight: .semibold))
                                .padding(.horizontal, 4)
                                .padding(.vertical, 1)
                                .background(Color.white.opacity(0.08))
                                .foregroundColor(.white.opacity(0.72))
                                .clipShape(RoundedRectangle(cornerRadius: 3))
                                .frame(width: 30)
                            GeometryReader { geo in
                                ZStack(alignment: .leading) {
                                    RoundedRectangle(cornerRadius: 3)
                                        .fill(Color.white.opacity(0.1))
                                    if let p = pct {
                                        RoundedRectangle(cornerRadius: 3)
                                            .fill(p >= 80 ? Color.orange : u.provider.accentColor)
                                            .frame(width: geo.size.width * CGFloat(min(100, max(0, p))) / 100.0)
                                    }
                                }
                            }
                            .frame(height: 6)
                            Text(pct.map { "\($0)%" } ?? "--")
                                .font(.system(size: 10, design: .monospaced))
                                .foregroundColor((pct ?? 0) >= 80 ? .orange : .white.opacity(0.86))
                                .frame(width: 32, alignment: .trailing)
                            Text(u.resetAtLabel)
                                .font(.system(size: 9.5))
                                .foregroundColor(.white.opacity(0.55))
                                .frame(width: 68, alignment: .trailing)
                            Text(u.observedAt ?? "--")
                                .font(.system(size: 9, design: .monospaced))
                                .foregroundColor(.white.opacity(0.4))
                                .frame(width: 38, alignment: .trailing)
                        }
                    }
                }
                .padding(.horizontal, 12)
                .padding(.vertical, 9)
                .background(Color.black.opacity(0.28))
                Divider().background(borderSubtle)
            }

            Button {
                withAnimation(.easeInOut(duration: 0.15)) {
                    viewModel.state.usageExpanded.toggle()
                }
            } label: {
                HStack(spacing: 8) {
                    Text("利用状況")
                        .font(.system(size: 10, weight: .medium))
                        .foregroundColor(.white.opacity(0.58))

                    if let warn = highUsageWarning, let wp = warn.usedPercent {
                        HStack(spacing: 3) {
                            Image(systemName: "exclamationmark.triangle.fill")
                                .font(.system(size: 9))
                            Text("\(warn.provider.shortLabel) \(wp)%")
                                .font(.system(size: 9.5, weight: .bold, design: .monospaced))
                        }
                        .padding(.horizontal, 6)
                        .padding(.vertical, 2)
                        .background(Color.orange.opacity(0.22))
                        .foregroundColor(.orange)
                        .clipShape(Capsule())
                    } else {
                        Text("詳細を表示")
                            .font(.system(size: 9.5))
                            .foregroundColor(.white.opacity(0.42))
                    }

                    Spacer()

                    Image(systemName: state.usageExpanded ? "chevron.down" : "chevron.up")
                        .font(.system(size: 9.5, weight: .semibold))
                        .foregroundColor(.white.opacity(0.5))
                }
                .padding(.horizontal, 12)
                .padding(.vertical, 7)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
        }
        .background(bgRail)
    }
}
