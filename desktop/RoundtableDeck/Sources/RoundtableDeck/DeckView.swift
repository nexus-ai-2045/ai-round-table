import Combine
import SwiftUI

@MainActor
final class DeckViewModel: ObservableObject {
    @Published var state: DeckState
    @Published var promptText: String = ""
    @Published var selectedMode: PStackMode = .design

    init(state: DeckState) {
        self.state = state
    }
}

struct DeckRootView: View {
    @ObservedObject var viewModel: DeckViewModel
    var onSnapProvider: ((AIProvider) -> Void)?
    var onDispatchPrompt: ((String, PStackMode) -> Void)?

    private var state: DeckState { viewModel.state }

    private let bgMain = Color(red: 0.11, green: 0.115, blue: 0.13)
    private let bgCard = Color(red: 0.155, green: 0.16, blue: 0.18)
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

    var body: some View {
        VStack(spacing: 0) {
            topHeaderBar
            Divider().background(borderSubtle)
            providerIconStrip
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

                    sectionHeader("参加席・並列スレッド", count: filteredThreads.count)

                    VStack(spacing: 4) {
                        ForEach(filteredThreads) { thread in
                            threadRow(thread)
                        }
                    }

                    if state.sessions.count > 1 {
                        sectionHeader("他の議題セッション", count: state.sessions.count - 1)
                        ForEach(state.sessions.filter { $0.id != state.activeSessionId }) { sess in
                            otherSessionRow(sess)
                        }
                    }
                }
                .padding(.horizontal, 10)
                .padding(.vertical, 10)
            }

            Divider().background(borderSubtle)
            composerSection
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
            Spacer()
            HStack(spacing: 4) {
                Circle()
                    .fill(state.bridgeConnected ? Color.green : Color.orange)
                    .frame(width: 6, height: 6)
                Text(state.bridgeConnected ? "SSOT同期" : "オフライン")
                    .font(.system(size: 10, weight: .medium))
                    .foregroundColor(.white.opacity(0.65))
            }
            .padding(.horizontal, 6)
            .padding(.vertical, 3)
            .background(Color.white.opacity(0.06))
            .clipShape(Capsule())
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
    }

    private var providerIconStrip: some View {
        HStack(spacing: 6) {
            Button {
                viewModel.state.selectedProviderFilter = nil
            } label: {
                Text("All")
                    .font(.system(size: 10.5, weight: .semibold))
                    .padding(.horizontal, 7)
                    .padding(.vertical, 4)
                    .background(state.selectedProviderFilter == nil ? Color.white.opacity(0.16) : Color.clear)
                    .clipShape(RoundedRectangle(cornerRadius: 6))
            }
            .buttonStyle(.plain)

            ForEach([AIProvider.antigravity, .claude, .codex, .cursor, .grok], id: \.self) { provider in
                let isSelected = state.selectedProviderFilter == provider
                Button {
                    viewModel.state.selectedProviderFilter = isSelected ? nil : provider
                    onSnapProvider?(provider)
                } label: {
                    Image(systemName: provider.sfSymbol)
                        .font(.system(size: 12))
                        .foregroundColor(isSelected ? provider.accentColor : provider.accentColor.opacity(0.85))
                        .frame(width: 26, height: 24)
                        .background(isSelected ? provider.accentColor.opacity(0.22) : Color.white.opacity(0.04))
                        .overlay(
                            RoundedRectangle(cornerRadius: 6)
                                .stroke(isSelected ? provider.accentColor.opacity(0.7) : Color.clear, lineWidth: 1)
                        )
                        .clipShape(RoundedRectangle(cornerRadius: 6))
                }
                .buttonStyle(.plain)
                .help("\(provider.displayName) をフィルタ＆右側へマグネット表示")
            }

            Spacer()

            Button {
                if let active = state.selectedProviderFilter ?? state.activeSession?.threads.first?.provider {
                    onSnapProvider?(active)
                }
            } label: {
                Image(systemName: "rectangle.split.2x1.fill")
                    .font(.system(size: 11))
                    .foregroundColor(.white.opacity(0.8))
                    .frame(width: 24, height: 24)
                    .background(Color.white.opacity(0.07))
                    .clipShape(RoundedRectangle(cornerRadius: 6))
            }
            .buttonStyle(.plain)
            .help("選択中AIのウィンドウを右隣へマグネット配置")
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 6)
    }

    private var sessionControlBar: some View {
        HStack(spacing: 6) {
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
        .padding(.horizontal, 10)
        .padding(.vertical, 5)
        .background(Color.white.opacity(0.02))
    }

    private func activeSessionBanner(_ session: RoundtableSession) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .top) {
                Text(session.title)
                    .font(.system(size: 12.5, weight: .semibold))
                    .lineLimit(2)
                Spacer()
                Text(session.phaseLabel)
                    .font(.system(size: 9.5, weight: .semibold))
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2.5)
                    .background(session.gateReason != nil ? Color.orange.opacity(0.25) : Color.blue.opacity(0.22))
                    .foregroundColor(session.gateReason != nil ? Color.orange : Color(red: 0.55, green: 0.78, blue: 1.0))
                    .clipShape(Capsule())
            }

            HStack(spacing: 4) {
                ForEach(session.repos, id: \.self) { repo in
                    Text(repo)
                        .font(.system(size: 9.5, weight: .medium, design: .monospaced))
                        .padding(.horizontal, 5)
                        .padding(.vertical, 2)
                        .background(Color.white.opacity(0.07))
                        .foregroundColor(.white.opacity(0.75))
                        .clipShape(RoundedRectangle(cornerRadius: 4))
                }
                Spacer()
                Text("pstack: \(viewModel.selectedMode.rawValue)")
                    .font(.system(size: 9.5))
                    .foregroundColor(.white.opacity(0.5))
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

    private func decisionGateCard(_ reason: String) -> some View {
        VStack(alignment: .leading, spacing: 7) {
            HStack(spacing: 5) {
                Image(systemName: "hand.raised.fill")
                    .font(.system(size: 11))
                    .foregroundColor(.orange)
                Text("人間判断ゲート（停止中）")
                    .font(.system(size: 11, weight: .bold))
                    .foregroundColor(.orange)
            }
            Text(reason)
                .font(.system(size: 10.5))
                .foregroundColor(.white.opacity(0.88))
                .fixedSize(horizontal: false, vertical: true)

            HStack(spacing: 6) {
                Button("案を比較・採用") {}
                    .buttonStyle(.borderedProminent)
                    .tint(.orange)
                    .controlSize(.small)
                Button("追加で詰める") {}
                    .buttonStyle(.bordered)
                    .controlSize(.small)
            }
        }
        .padding(10)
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
                .foregroundColor(.white.opacity(0.5))
            Spacer()
            Text("\(count)")
                .font(.system(size: 10, weight: .medium, design: .monospaced))
                .foregroundColor(.white.opacity(0.4))
        }
        .padding(.horizontal, 2)
        .padding(.top, 2)
    }

    private func threadRow(_ thread: SeatThread) -> some View {
        HStack(alignment: .top, spacing: 8) {
            if thread.isSubthread {
                Rectangle()
                    .fill(Color.white.opacity(0.18))
                    .frame(width: 1.5, height: 34)
                    .padding(.leading, 8)
            }

            Image(systemName: thread.provider.sfSymbol)
                .font(.system(size: 12))
                .foregroundColor(thread.provider.accentColor)
                .frame(width: 18, height: 18)
                .padding(.top, 2)

            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 5) {
                    Text(thread.title)
                        .font(.system(size: 11.5, weight: .medium))
                        .lineLimit(1)
                    Spacer(minLength: 4)
                    statusBadge(thread.status)
                    Text(thread.updatedAgo)
                        .font(.system(size: 10))
                        .foregroundColor(.white.opacity(0.45))
                }

                HStack(spacing: 5) {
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
                        .lineLimit(1)
                }

                Text(thread.summary)
                    .font(.system(size: 10.5))
                    .foregroundColor(.white.opacity(0.68))
                    .lineLimit(1)
            }
        }
        .padding(.horizontal, 8)
        .padding(.vertical, 7)
        .background(Color.white.opacity(0.035))
        .overlay(
            RoundedRectangle(cornerRadius: 8)
                .stroke(Color.white.opacity(0.05), lineWidth: 1)
        )
        .clipShape(RoundedRectangle(cornerRadius: 8))
        .contentShape(Rectangle())
        .onTapGesture {
            onSnapProvider?(thread.provider)
        }
    }

    @ViewBuilder
    private func statusBadge(_ status: SeatStatus) -> some View {
        switch status {
        case .running:
            HStack(spacing: 3) {
                Circle()
                    .fill(Color.cyan)
                    .frame(width: 6, height: 6)
                Text("稼働")
                    .font(.system(size: 9, weight: .semibold))
                    .foregroundColor(.cyan)
            }
        case .waitingHuman:
            Text("承認待")
                .font(.system(size: 9, weight: .bold))
                .padding(.horizontal, 4)
                .padding(.vertical, 1)
                .background(Color.orange.opacity(0.25))
                .foregroundColor(.orange)
                .clipShape(RoundedRectangle(cornerRadius: 3))
        case .done:
            Image(systemName: "checkmark.circle.fill")
                .font(.system(size: 10))
                .foregroundColor(.green.opacity(0.85))
        case .error:
            Image(systemName: "exclamationmark.triangle.fill")
                .font(.system(size: 10))
                .foregroundColor(.red)
        case .idle:
            EmptyView()
        }
    }

    private func otherSessionRow(_ sess: RoundtableSession) -> some View {
        HStack {
            VStack(alignment: .leading, spacing: 2) {
                Text(sess.title)
                    .font(.system(size: 11, weight: .medium))
                    .lineLimit(1)
                Text(sess.repos.joined(separator: " · "))
                    .font(.system(size: 9.5, design: .monospaced))
                    .foregroundColor(.white.opacity(0.45))
            }
            Spacer()
            Text(sess.phaseLabel)
                .font(.system(size: 9.5))
                .foregroundColor(.white.opacity(0.55))
        }
        .padding(.horizontal, 8)
        .padding(.vertical, 6)
        .background(Color.white.opacity(0.025))
        .clipShape(RoundedRectangle(cornerRadius: 7))
        .onTapGesture {
            viewModel.state.activeSessionId = sess.id
        }
    }

    private var composerSection: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text("1セッション対話 → 全席へ役割分散")
                    .font(.system(size: 10, weight: .semibold))
                    .foregroundColor(.white.opacity(0.55))
                Spacer()
                Text(state.magnetStatusText)
                    .font(.system(size: 9.5))
                    .foregroundColor(.white.opacity(0.45))
                    .lineLimit(1)
            }

            HStack(spacing: 6) {
                TextField("議題・設計相談・並列実装の指示を入力...", text: $viewModel.promptText)
                    .textFieldStyle(.plain)
                    .font(.system(size: 11.5))
                    .padding(.horizontal, 8)
                    .padding(.vertical, 6)
                    .background(Color.white.opacity(0.07))
                    .clipShape(RoundedRectangle(cornerRadius: 7))

                Button {
                    let text = viewModel.promptText.trimmingCharacters(in: .whitespacesAndNewlines)
                    guard !text.isEmpty else { return }
                    onDispatchPrompt?(text, viewModel.selectedMode)
                    viewModel.promptText = ""
                } label: {
                    Image(systemName: "paperplane.fill")
                        .font(.system(size: 11))
                        .foregroundColor(.white)
                        .frame(width: 28, height: 26)
                        .background(Color(red: 0.25, green: 0.52, blue: 0.96))
                        .clipShape(RoundedRectangle(cornerRadius: 7))
                }
                .buttonStyle(.plain)
            }
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 8)
        .background(Color.white.opacity(0.02))
    }

    private var usageFooterSection: some View {
        VStack(spacing: 0) {
            if state.usageExpanded {
                VStack(spacing: 6) {
                    ForEach(state.usages) { u in
                        HStack(spacing: 6) {
                            Image(systemName: u.provider.sfSymbol)
                                .font(.system(size: 10))
                                .foregroundColor(u.provider.accentColor)
                                .frame(width: 14)
                            Text(u.provider.displayName)
                                .font(.system(size: 10.5, weight: .medium))
                                .frame(width: 68, alignment: .leading)
                            GeometryReader { geo in
                                ZStack(alignment: .leading) {
                                    RoundedRectangle(cornerRadius: 3)
                                        .fill(Color.white.opacity(0.1))
                                    RoundedRectangle(cornerRadius: 3)
                                        .fill(u.usedPercent >= 80 ? Color.orange : u.provider.accentColor)
                                        .frame(width: geo.size.width * CGFloat(min(100, max(0, u.usedPercent))) / 100.0)
                                }
                            }
                            .frame(height: 5)
                            Text("\(u.usedPercent)%")
                                .font(.system(size: 10, design: .monospaced))
                                .frame(width: 28, alignment: .trailing)
                            Text(u.resetAtLabel)
                                .font(.system(size: 9.5))
                                .foregroundColor(.white.opacity(0.5))
                                .frame(width: 56, alignment: .trailing)
                        }
                    }
                }
                .padding(.horizontal, 10)
                .padding(.vertical, 8)
                .background(Color.black.opacity(0.25))
                Divider().background(borderSubtle)
            }

            Button {
                withAnimation(.easeInOut(duration: 0.15)) {
                    viewModel.state.usageExpanded.toggle()
                }
            } label: {
                HStack(spacing: 8) {
                    Text("利用上限")
                        .font(.system(size: 10.5, weight: .medium))
                        .foregroundColor(.white.opacity(0.58))

                    ForEach(state.usages.prefix(3)) { u in
                        HStack(spacing: 3) {
                            Image(systemName: u.provider.sfSymbol)
                                .font(.system(size: 9.5))
                                .foregroundColor(u.provider.accentColor)
                            Text("\(u.usedPercent)%")
                                .font(.system(size: 10.5, weight: .medium, design: .monospaced))
                                .foregroundColor(.white.opacity(0.85))
                        }
                    }

                    Spacer()

                    Image(systemName: state.usageExpanded ? "chevron.down" : "chevron.up")
                        .font(.system(size: 10, weight: .semibold))
                        .foregroundColor(.white.opacity(0.55))
                }
                .padding(.horizontal, 10)
                .padding(.vertical, 7)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
        }
    }
}
