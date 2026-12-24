import Combine
import SwiftUI

@MainActor
final class DeckViewModel: ObservableObject {
    @Published var state: DeckState
    @Published var promptText: String = ""
    @Published var selectedMode: PStackMode = .design
    @Published var chromeProfiles: [ChromeProfileInfo]
    @Published var showNewTopicSheet: Bool = false
    @Published var newTopicTitle: String = ""
    @Published var newTopicRepos: String = "ai-round-table, nexus_ai"
    @Published var showAdoptForm: Bool = false
    @Published var adoptSpecText: String = ""
    @Published var adoptReasonText: String = ""

    init(state: DeckState, chromeProfiles: [ChromeProfileInfo] = ChromeProfileDiscovery.loadLocalProfiles()) {
        self.state = state
        self.chromeProfiles = chromeProfiles
    }
}

struct DeckRootView: View {
    @ObservedObject var viewModel: DeckViewModel
    var onSnapProvider: ((AIProvider) -> Void)?
    var onSnapChromeProfile: ((String) -> Void)?
    var onToggleWidthMode: ((PanelWidthMode) -> Void)?
    var onDispatchPrompt: ((String, PStackMode) -> Void)?
    var onCreateTopic: ((String, [String]) -> Void)?
    var onAdoptSpec: ((String, String) -> Void)?
    var onRelayRound: ((String) -> Void)?

    private var state: DeckState { viewModel.state }

    private let bgRail = Color(red: 0.09, green: 0.095, blue: 0.11)
    private let bgMain = Color(red: 0.115, green: 0.12, blue: 0.138)
    private let bgCard = Color(red: 0.16, green: 0.168, blue: 0.19)
    private let borderSubtle = Color.white.opacity(0.08)

    private var activeTopicProviders: [AIProvider] {
        guard let session = state.activeSession else { return [] }
        var seen: Set<AIProvider> = []
        var ordered: [AIProvider] = []
        for thread in session.threads {
            if !seen.contains(thread.provider) {
                seen.insert(thread.provider)
                ordered.append(thread.provider)
            }
        }
        return ordered
    }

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

    var body: some View {
        VStack(spacing: 0) {
            topHeaderBar
            Divider().background(borderSubtle)

            if state.widthMode == .wide {
                HStack(spacing: 0) {
                    topicsSidebarRail
                        .frame(width: 215)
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
        HStack(spacing: 8) {
            Image(systemName: "circle.hexagongrid.fill")
                .foregroundColor(Color(red: 0.42, green: 0.67, blue: 1.0))
                .font(.system(size: 13))
            Text("Roundtable Deck")
                .font(.system(size: 13, weight: .semibold))

            Text(state.aelStatusLabel)
                .font(.system(size: 9.5, weight: .medium, design: .monospaced))
                .padding(.horizontal, 6)
                .padding(.vertical, 2.5)
                .background(Color.purple.opacity(0.22))
                .foregroundColor(Color(red: 0.82, green: 0.72, blue: 1.0))
                .clipShape(Capsule())

            Spacer()

            HStack(spacing: 4) {
                Circle()
                    .fill(state.bridgeConnected ? Color.green : Color.orange)
                    .frame(width: 6, height: 6)
                Text(state.bridgeConnected ? "SSOT同期" : "オフライン")
                    .font(.system(size: 10, weight: .medium))
                    .foregroundColor(.white.opacity(0.68))
            }
            .padding(.horizontal, 6)
            .padding(.vertical, 3)
            .background(Color.white.opacity(0.06))
            .clipShape(Capsule())

            Button {
                let next: PanelWidthMode = (state.widthMode == .wide) ? .compact : .wide
                viewModel.state.widthMode = next
                onToggleWidthMode?(next)
            } label: {
                HStack(spacing: 3) {
                    Image(systemName: state.widthMode == .wide ? "sidebar.leading" : "rectangle.split.2x1.fill")
                        .font(.system(size: 10.5))
                    Text(state.widthMode == .wide ? "50%" : "細身")
                        .font(.system(size: 9.5, weight: .semibold))
                }
                .foregroundColor(.white.opacity(0.82))
                .padding(.horizontal, 6)
                .padding(.vertical, 3.5)
                .background(Color.white.opacity(0.08))
                .clipShape(RoundedRectangle(cornerRadius: 6))
            }
            .buttonStyle(.plain)
            .help("左パネル幅を 50%（ワイド）⇄ コンパクトで切替")
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .background(bgRail)
    }

    private var topicsSidebarRail: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text("話題・ワークスペース")
                    .font(.system(size: 10.5, weight: .semibold))
                    .foregroundColor(.white.opacity(0.55))
                Spacer()
                Button {
                    viewModel.showNewTopicSheet.toggle()
                } label: {
                    Image(systemName: "plus")
                        .font(.system(size: 10, weight: .bold))
                        .foregroundColor(.white.opacity(0.8))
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
                    HStack {
                        Button("作成") {
                            let t = viewModel.newTopicTitle.trimmingCharacters(in: .whitespacesAndNewlines)
                            guard !t.isEmpty else { return }
                            let repos = viewModel.newTopicRepos.split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
                            onCreateTopic?(t, repos)
                            viewModel.newTopicTitle = ""
                            viewModel.showNewTopicSheet = false
                        }
                        .buttonStyle(.borderedProminent)
                        .controlSize(.mini)
                        Button("閉じる") { viewModel.showNewTopicSheet = false }
                            .buttonStyle(.bordered)
                            .controlSize(.mini)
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
                        let runningCount = sess.threads.filter { $0.status == .running }.count
                        VStack(alignment: .leading, spacing: 4) {
                            HStack(spacing: 5) {
                                Image(systemName: isActive ? "chevron.down" : "chevron.right")
                                    .font(.system(size: 9, weight: .bold))
                                    .foregroundColor(.white.opacity(0.5))
                                Text(sess.title)
                                    .font(.system(size: 11.5, weight: isActive ? .semibold : .medium))
                                    .lineLimit(1)
                                Spacer(minLength: 2)
                                if sess.gateReason != nil {
                                    Circle().fill(Color.orange).frame(width: 6, height: 6)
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
                                Text(sess.mode.rawValue)
                                    .font(.system(size: 9))
                                    .foregroundColor(.white.opacity(0.5))
                            }

                            if isActive {
                                HStack(spacing: 4) {
                                    ForEach(sess.threads.prefix(5)) { t in
                                        Image(systemName: t.provider.sfSymbol)
                                            .font(.system(size: 9))
                                            .foregroundColor(t.provider.accentColor)
                                            .padding(3)
                                            .background(t.provider.accentColor.opacity(0.14))
                                            .clipShape(RoundedRectangle(cornerRadius: 4))
                                    }
                                }
                                .padding(.top, 2)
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
                            viewModel.state.activeSessionId = sess.id
                            if let firstProv = sess.threads.first?.provider {
                                viewModel.state.activeRightProvider = firstProv
                                onSnapProvider?(firstProv)
                            }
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
            origamiTabStrip
            Divider().background(borderSubtle)
            sessionControlBar
            Divider().background(borderSubtle)

            ScrollView {
                VStack(alignment: .leading, spacing: 10) {
                    if let session = state.activeSession {
                        activeSessionBanner(session)
                        if let gate = session.gateReason {
                            decisionGateCard(gate)
                        }
                    }

                    sectionHeader("この話題の参加席（クリックで右側GUI＆該当チャットへ切替）", count: filteredThreads.count)

                    VStack(spacing: 5) {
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

    private var origamiTabStrip: some View {
        HStack(spacing: 6) {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 5) {
                    ForEach(activeTopicProviders, id: \.self) { provider in
                        let isRightActive = state.activeRightProvider == provider
                        let isRunning = state.activeSession?.threads.contains(where: { $0.provider == provider && $0.status == .running }) ?? false
                        Button {
                            viewModel.state.activeRightProvider = provider
                            onSnapProvider?(provider)
                        } label: {
                            HStack(spacing: 4) {
                                Image(systemName: provider.sfSymbol)
                                    .font(.system(size: 10))
                                    .foregroundColor(provider.accentColor)
                                Text(provider.shortLabel)
                                    .font(.system(size: 10.5, weight: isRightActive ? .semibold : .medium))
                                    .foregroundColor(isRightActive ? .white : .white.opacity(0.78))
                                    .lineLimit(1)
                                    .fixedSize(horizontal: true, vertical: false)
                                if isRunning {
                                    Circle().fill(Color.cyan).frame(width: 5, height: 5)
                                }
                            }
                            .padding(.horizontal, 8)
                            .padding(.vertical, 5)
                            .background(isRightActive ? provider.accentColor.opacity(0.24) : Color.white.opacity(0.04))
                            .overlay(
                                RoundedRectangle(cornerRadius: 6)
                                    .stroke(isRightActive ? provider.accentColor.opacity(0.75) : Color.white.opacity(0.06), lineWidth: 1)
                            )
                            .clipShape(RoundedRectangle(cornerRadius: 6))
                        }
                        .buttonStyle(.plain)
                    }
                }
            }

            Menu {
                ForEach(viewModel.chromeProfiles) { prof in
                    Button("Chrome: \(prof.displayName)") {
                        viewModel.state.selectedChromeProfile = prof.directory
                        viewModel.state.activeRightProvider = .chrome
                        onSnapChromeProfile?(prof.directory)
                    }
                }
            } label: {
                let currentName = viewModel.chromeProfiles.first(where: { $0.directory == state.selectedChromeProfile })?.displayName ?? state.selectedChromeProfile
                HStack(spacing: 3) {
                    Image(systemName: "person.crop.circle")
                        .font(.system(size: 10))
                    Text(currentName)
                        .font(.system(size: 10, weight: .medium))
                        .lineLimit(1)
                        .fixedSize(horizontal: true, vertical: false)
                }
                .foregroundColor(.white.opacity(0.8))
                .padding(.horizontal, 7)
                .padding(.vertical, 4.5)
                .background(Color.white.opacity(0.07))
                .clipShape(RoundedRectangle(cornerRadius: 6))
            }
            .menuStyle(.borderlessButton)
            .fixedSize()
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 6)
        .background(Color.black.opacity(0.18))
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
                        .font(.system(size: 10.5))
                    Text(state.selectedRepoFilter)
                        .font(.system(size: 11, weight: .medium))
                        .lineLimit(1)
                    Image(systemName: "chevron.down")
                        .font(.system(size: 9))
                }
                .foregroundColor(.white.opacity(0.82))
            }
            .menuStyle(.borderlessButton)

            Spacer()

            Text("pstack:")
                .font(.system(size: 10))
                .foregroundColor(.white.opacity(0.5))

            Picker("", selection: $viewModel.selectedMode) {
                ForEach(PStackMode.allCases) { mode in
                    Text(mode.rawValue).tag(mode)
                }
            }
            .pickerStyle(.menu)
            .labelsHidden()
            .frame(width: 82)
            .controlSize(.small)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 5)
        .background(Color.white.opacity(0.02))
    }

    private func activeSessionBanner(_ session: RoundtableSession) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .top) {
                Text(session.title)
                    .font(.system(size: 13.5, weight: .semibold))
                Spacer()
                Text(session.phaseLabel)
                    .font(.system(size: 10, weight: .semibold))
                    .padding(.horizontal, 7)
                    .padding(.vertical, 3)
                    .background(session.gateReason != nil ? Color.orange.opacity(0.25) : Color.blue.opacity(0.22))
                    .foregroundColor(session.gateReason != nil ? Color.orange : Color(red: 0.55, green: 0.78, blue: 1.0))
                    .clipShape(Capsule())
            }

            HStack(spacing: 5) {
                ForEach(session.repos, id: \.self) { repo in
                    Text(repo)
                        .font(.system(size: 10, weight: .medium, design: .monospaced))
                        .padding(.horizontal, 6)
                        .padding(.vertical, 2)
                        .background(Color.white.opacity(0.07))
                        .foregroundColor(.white.opacity(0.78))
                        .clipShape(RoundedRectangle(cornerRadius: 4))
                }
                Spacer()
                Text("右表示中: \(state.activeRightProvider.displayName)")
                    .font(.system(size: 10, weight: .medium))
                    .foregroundColor(state.activeRightProvider.accentColor)
            }
        }
        .padding(11)
        .background(bgCard)
        .overlay(
            RoundedRectangle(cornerRadius: 9)
                .stroke(borderSubtle, lineWidth: 1)
        )
        .clipShape(RoundedRectangle(cornerRadius: 9))
    }

    private func decisionGateCard(_ reason: String) -> some View {
        VStack(alignment: .leading, spacing: 7) {
            HStack(spacing: 5) {
                Image(systemName: "hand.raised.fill")
                    .font(.system(size: 11))
                    .foregroundColor(.orange)
                Text("人間判断ゲート（停止中）")
                    .font(.system(size: 11.5, weight: .bold))
                    .foregroundColor(.orange)
            }
            Text(reason)
                .font(.system(size: 11))
                .foregroundColor(.white.opacity(0.9))
                .fixedSize(horizontal: false, vertical: true)

            HStack(spacing: 8) {
                Button("案を比較・採用 → Spec vN 確定") {
                    viewModel.showAdoptForm.toggle()
                }
                .buttonStyle(.borderedProminent)
                .tint(.orange)
                .controlSize(.small)
                Button("追加で詰める（引用リレー）") {
                    onRelayRound?(reason)
                }
                .buttonStyle(.bordered)
                .controlSize(.small)
            }

            if viewModel.showAdoptForm {
                VStack(alignment: .leading, spacing: 6) {
                    TextField("採用する設計仕様（Spec）の要点...", text: $viewModel.adoptSpecText)
                        .textFieldStyle(.plain)
                        .font(.system(size: 11))
                        .padding(6)
                        .background(Color.black.opacity(0.28))
                        .clipShape(RoundedRectangle(cornerRadius: 6))
                    TextField("人間が採用する理由（ADR記録用）...", text: $viewModel.adoptReasonText)
                        .textFieldStyle(.plain)
                        .font(.system(size: 11))
                        .padding(6)
                        .background(Color.black.opacity(0.28))
                        .clipShape(RoundedRectangle(cornerRadius: 6))
                    HStack {
                        Button("裁定を確定して保存") {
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
                .padding(.top, 4)
            }
        }
        .padding(11)
        .background(Color.orange.opacity(0.11))
        .overlay(
            RoundedRectangle(cornerRadius: 9)
                .stroke(Color.orange.opacity(0.45), lineWidth: 1)
        )
        .clipShape(RoundedRectangle(cornerRadius: 9))
    }

    private func sectionHeader(_ title: String, count: Int) -> some View {
        HStack {
            Text(title)
                .font(.system(size: 10.5, weight: .semibold))
                .foregroundColor(.white.opacity(0.52))
            Spacer()
            Text("\(count)")
                .font(.system(size: 10, weight: .medium, design: .monospaced))
                .foregroundColor(.white.opacity(0.42))
        }
        .padding(.horizontal, 2)
    }

    private func threadRow(_ thread: SeatThread) -> some View {
        let isFocused = state.activeRightProvider == thread.provider
        return HStack(alignment: .top, spacing: 9) {
            if thread.isSubthread {
                Rectangle()
                    .fill(Color.white.opacity(0.18))
                    .frame(width: 1.5, height: 36)
                    .padding(.leading, 8)
            }

            Image(systemName: thread.provider.sfSymbol)
                .font(.system(size: 13))
                .foregroundColor(thread.provider.accentColor)
                .frame(width: 20, height: 20)
                .padding(.top, 2)

            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 6) {
                    Text(thread.title)
                        .font(.system(size: 12, weight: .medium))
                        .lineLimit(1)
                    Spacer(minLength: 4)
                    statusBadge(thread.status)
                    Text(thread.updatedAgo)
                        .font(.system(size: 10))
                        .foregroundColor(.white.opacity(0.45))
                }

                HStack(spacing: 6) {
                    Text(thread.role)
                        .font(.system(size: 9.5, weight: .semibold))
                        .padding(.horizontal, 5)
                        .padding(.vertical, 1.5)
                        .background(thread.provider.accentColor.opacity(0.16))
                        .foregroundColor(thread.provider.accentColor)
                        .clipShape(RoundedRectangle(cornerRadius: 4))

                    Text(thread.repoName)
                        .font(.system(size: 9.5, design: .monospaced))
                        .foregroundColor(.white.opacity(0.48))
                }

                Text(thread.summary)
                    .font(.system(size: 11))
                    .foregroundColor(.white.opacity(0.75))
                    .lineLimit(2)
            }
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 8)
        .background(isFocused ? thread.provider.accentColor.opacity(0.09) : Color.white.opacity(0.035))
        .overlay(
            RoundedRectangle(cornerRadius: 8)
                .stroke(isFocused ? thread.provider.accentColor.opacity(0.45) : Color.white.opacity(0.05), lineWidth: 1)
        )
        .clipShape(RoundedRectangle(cornerRadius: 8))
        .contentShape(Rectangle())
        .onTapGesture {
            viewModel.state.activeRightProvider = thread.provider
            onSnapProvider?(thread.provider)
        }
    }

    @ViewBuilder
    private func statusBadge(_ status: SeatStatus) -> some View {
        switch status {
        case .running:
            HStack(spacing: 3) {
                Circle().fill(Color.cyan).frame(width: 6, height: 6)
                Text("稼働").font(.system(size: 9.5, weight: .semibold)).foregroundColor(.cyan)
            }
        case .waitingHuman:
            Text("承認待")
                .font(.system(size: 9.5, weight: .bold))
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
            EmptyView()
        }
    }

    private var composerSection: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text("1セッション統合対話 → 全席へ pstack(\(viewModel.selectedMode.rawValue)) 役割分散")
                    .font(.system(size: 10.5, weight: .semibold))
                    .foregroundColor(.white.opacity(0.62))
                Spacer()
                Text(state.magnetStatusText)
                    .font(.system(size: 10))
                    .foregroundColor(.white.opacity(0.48))
                    .lineLimit(1)
            }

            HStack(spacing: 8) {
                TextField("この話題への指示・合議テーマ・並列実装タスクを入力...", text: $viewModel.promptText)
                    .textFieldStyle(.plain)
                    .font(.system(size: 12))
                    .padding(.horizontal, 10)
                    .padding(.vertical, 7)
                    .background(Color.white.opacity(0.07))
                    .clipShape(RoundedRectangle(cornerRadius: 8))

                Button {
                    let text = viewModel.promptText.trimmingCharacters(in: .whitespacesAndNewlines)
                    guard !text.isEmpty else { return }
                    onDispatchPrompt?(text, viewModel.selectedMode)
                    viewModel.promptText = ""
                } label: {
                    HStack(spacing: 4) {
                        Image(systemName: "paperplane.fill")
                            .font(.system(size: 11))
                        Text("分散送信")
                            .font(.system(size: 11, weight: .semibold))
                    }
                    .foregroundColor(.white)
                    .padding(.horizontal, 10)
                    .padding(.vertical, 7)
                    .background(Color(red: 0.25, green: 0.52, blue: 0.96))
                    .clipShape(RoundedRectangle(cornerRadius: 8))
                }
                .buttonStyle(.plain)
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 9)
        .background(Color.white.opacity(0.02))
    }

    private var usageFooterSection: some View {
        VStack(spacing: 0) {
            if state.usageExpanded {
                VStack(spacing: 6) {
                    ForEach(state.usages) { u in
                        HStack(spacing: 8) {
                            Image(systemName: u.provider.sfSymbol)
                                .font(.system(size: 10.5))
                                .foregroundColor(u.provider.accentColor)
                                .frame(width: 16)
                            Text(u.provider.displayName)
                                .font(.system(size: 11, weight: .medium))
                                .frame(width: 78, alignment: .leading)
                            GeometryReader { geo in
                                ZStack(alignment: .leading) {
                                    RoundedRectangle(cornerRadius: 3)
                                        .fill(Color.white.opacity(0.1))
                                    RoundedRectangle(cornerRadius: 3)
                                        .fill(u.usedPercent >= 80 ? Color.orange : u.provider.accentColor)
                                        .frame(width: geo.size.width * CGFloat(min(100, max(0, u.usedPercent))) / 100.0)
                                }
                            }
                            .frame(height: 6)
                            Text("\(u.usedPercent)%")
                                .font(.system(size: 10.5, design: .monospaced))
                                .frame(width: 32, alignment: .trailing)
                            Text(u.resetAtLabel)
                                .font(.system(size: 10))
                                .foregroundColor(.white.opacity(0.55))
                                .frame(width: 72, alignment: .trailing)
                        }
                    }
                }
                .padding(.horizontal, 14)
                .padding(.vertical, 9)
                .background(Color.black.opacity(0.28))
                Divider().background(borderSubtle)
            }

            Button {
                withAnimation(.easeInOut(duration: 0.15)) {
                    viewModel.state.usageExpanded.toggle()
                }
            } label: {
                HStack(spacing: 10) {
                    Text("利用上限")
                        .font(.system(size: 10.5, weight: .medium))
                        .foregroundColor(.white.opacity(0.6))

                    ForEach(state.usages.prefix(5)) { u in
                        HStack(spacing: 3) {
                            Image(systemName: u.provider.sfSymbol)
                                .font(.system(size: 9.5))
                                .foregroundColor(u.provider.accentColor)
                            Text("\(u.usedPercent)%")
                                .font(.system(size: 10.5, weight: .medium, design: .monospaced))
                                .foregroundColor(.white.opacity(0.86))
                        }
                    }

                    Spacer()

                    Image(systemName: state.usageExpanded ? "chevron.down" : "chevron.up")
                        .font(.system(size: 10, weight: .semibold))
                        .foregroundColor(.white.opacity(0.55))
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
