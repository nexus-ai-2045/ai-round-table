import AppKit
import CryptoKit
import SwiftUI

struct CLIConfig {
    var fixtureName: String = "default"
    var snapshotOutPath: String?
    var bridgeURL: String = "http://127.0.0.1:8765"
    var runSelfTest: Bool = false
    var runBridgeE2E: Bool = false

    static func parse(_ args: [String]) -> CLIConfig {
        var cfg = CLIConfig()
        var idx = 1
        while idx < args.count {
            switch args[idx] {
            case "--fixture":
                if idx + 1 < args.count {
                    cfg.fixtureName = args[idx + 1]
                    idx += 1
                }
            case "--snapshot":
                if idx + 1 < args.count {
                    cfg.snapshotOutPath = args[idx + 1]
                    idx += 1
                }
            case "--bridge":
                if idx + 1 < args.count {
                    cfg.bridgeURL = args[idx + 1]
                    idx += 1
                }
            case "--self-test":
                cfg.runSelfTest = true
            case "--bridge-e2e":
                cfg.runBridgeE2E = true
            default:
                break
            }
            idx += 1
        }
        return cfg
    }
}

func normalizeTopicSlug(_ title: String) -> String {
    let raw = title.lowercased().map { ($0.isASCII && ($0.isLetter || $0.isNumber)) ? String($0) : "-" }.joined()
    let collapsed = raw.replacingOccurrences(of: "-+", with: "-", options: .regularExpression)
        .trimmingCharacters(in: CharacterSet(charactersIn: "-"))
    return collapsed.isEmpty ? "topic-\(Int(Date().timeIntervalSince1970))" : collapsed
}

func deterministicDispatchKey(
    slug: String,
    roundTag: String,
    mode: String,
    targets: [String],
    prompt: String
) -> String {
    let canonical = [
        slug,
        roundTag,
        mode,
        targets.sorted().joined(separator: ","),
        prompt.trimmingCharacters(in: .whitespacesAndNewlines),
    ].joined(separator: "\n")
    let digest = SHA256.hash(data: Data(canonical.utf8))
    let hex = digest.map { String(format: "%02x", $0) }.joined()
    return "ui-\(hex.prefix(24))"
}

func executeSelfTests() -> Int32 {
    let screen = CGRect(x: 0, y: 0, width: 1728, height: 1117)
    let visible = CGRect(x: 0, y: 70, width: 1728, height: 1012)
    let leftWide = WindowMagnetLayout.computeLeftPanelFrame(visibleFrame: visible, widthMode: .wide)
    guard leftWide.width >= 560 && leftWide.width <= 760 else {
        fputs("SELF_TEST_FAIL: wide panel width out of range \(leftWide)\n", stderr)
        return 1
    }

    let right = WindowMagnetLayout.computeRightWindowFrame(
        screenFrame: screen,
        visibleFrame: visible,
        panelWidth: leftWide.width,
        panelOriginX: 12,
        gap: 6
    )
    guard abs(right.origin.x - (12 + leftWide.width + 6)) < 0.1,
          abs(right.origin.y - 35) < 0.1 else {
        fputs("SELF_TEST_FAIL: right magnet frame mismatch \(right)\n", stderr)
        return 1
    }

    guard AIProvider.grok.displayName == "Grok Bot",
          AIProvider.devin.displayName == "Devin",
          AIProvider.muse.displayName == "Muse",
          AIProvider.hermes.displayName == "Hermes",
          AIProvider.q.displayName == "Q" else {
        fputs("SELF_TEST_FAIL: AIProvider Wave 7 labels mismatch\n", stderr)
        return 1
    }

    let clampedRight = WindowMagnetLayout.computeRightWindowFrame(
        screenFrame: screen,
        visibleFrame: visible,
        panelWidth: 700,
        panelOriginX: 1400,
        gap: 6
    )
    guard clampedRight.origin.x <= visible.maxX - 400 + 0.1,
          clampedRight.maxX <= visible.maxX + 0.1 else {
        fputs("SELF_TEST_FAIL: right magnet clamping mismatch \(clampedRight)\n", stderr)
        return 1
    }

    MainActor.assumeIsolated {
        let vm = DeckViewModel(state: DeckState.fixture("default"))
        vm.implResultSummary = "draft"
        vm.implResultEvidence = "ev"
        vm.implResultCommit = "abc"
        vm.handoffBranch = "feat/x"
        vm.lastCopiedHandoffPrompt = "prompt"
        vm.showImplReturnForm = true
        vm.resetDraftsForTopicSwitch()
        precondition(vm.implResultSummary.isEmpty && vm.implResultEvidence.isEmpty && vm.implResultCommit.isEmpty && vm.handoffBranch.isEmpty && vm.lastCopiedHandoffPrompt.isEmpty && !vm.showImplReturnForm)
    }

    let gate = DeckState.fixture("delivery_gate")
    guard gate.activeSession?.deliveryGateReason != nil, gate.sessions.count == 3 else {
        fputs("SELF_TEST_FAIL: delivery_gate fixture mismatch\n", stderr)
        return 1
    }

    let adopt = DeckState.fixture("adopt_ready")
    guard adopt.activeSession?.deliveryGateReason == nil, adopt.activeSession?.adoptGateReady == true else {
        fputs("SELF_TEST_FAIL: adopt_ready fixture mismatch\n", stderr)
        return 1
    }

    guard let nullUsage = try? JSONDecoder().decode(
        ProviderUsage.self,
        from: Data(#"{"id":"u-x","provider":"claude","usedPercent":null,"remainingLabel":"未取得","resetAtLabel":"--","metricKind":"unknown"}"#.utf8)
    ), nullUsage.usedPercent == nil else {
        fputs("SELF_TEST_FAIL: ProviderUsage null decoding mismatch\n", stderr)
        return 1
    }

    guard ThreadRefValidator.canonicalUUID("AAAAAAAA-1111-2222-3333-444444444444") == "aaaaaaaa-1111-2222-3333-444444444444",
          ThreadRefValidator.canonicalUUID("../bad") == nil else {
        fputs("SELF_TEST_FAIL: ThreadRefValidator mismatch\n", stderr)
        return 1
    }

    guard normalizeTopicSlug("A & B__Test!") == "a-b-test" else {
        fputs("SELF_TEST_FAIL: slug normalization mismatch\n", stderr)
        return 1
    }

    let k1 = deterministicDispatchKey(slug: "s1", roundTag: "R1", mode: "設計", targets: ["codex", "claude"], prompt: "hello")
    let k2 = deterministicDispatchKey(slug: "s1", roundTag: "R1", mode: "設計", targets: ["claude", "codex"], prompt: "hello ")
    let k3 = deterministicDispatchKey(slug: "s1", roundTag: "R2", mode: "設計", targets: ["claude", "codex"], prompt: "hello")
    guard k1 == k2, k1 != k3 else {
        fputs("SELF_TEST_FAIL: deterministicDispatchKey mismatch\n", stderr)
        return 1
    }

    print("SELF_TEST_PASSED: 6/6 checks ok (wide=\(Int(leftWide.width))px, rightX=\(Int(right.origin.x))px)")
    return 0
}

func liveDispatchReviewText(_ shown: BridgeDispatchPreview) -> String {
    shown.recipients.map { r in
        "宛先: \(r.provider) / \(r.threadRef ?? "会話が未紐付け（手貼りの待機になります）")\n\n\(r.instruction)"
    }.joined(separator: "\n\n――――――――――\n\n")
}

@MainActor
func confirmLiveDispatch(_ shown: BridgeDispatchPreview, topicSlug: String) -> Bool {
    let textView = NSTextView(frame: NSRect(x: 0, y: 0, width: 520, height: 300))
    textView.isEditable = false
    textView.font = .systemFont(ofSize: 12)
    textView.string = liveDispatchReviewText(shown)
    let scroll = NSScrollView(frame: textView.frame)
    scroll.hasVerticalScroller = true
    scroll.documentView = textView

    let alert = NSAlert()
    alert.messageText = "話題「\(topicSlug)」の\(shown.recipients.count)席へ実送信しますか？"
    alert.informativeText = "この宛先と本文で送ります。表示の後に変わっていれば、送らずに止まります。"
    alert.accessoryView = scroll
    // 既定のボタンは取りやめる側にし、Enter の連打で送られないようにする
    alert.addButton(withTitle: "送らない")
    alert.addButton(withTitle: "この内容で送る").keyEquivalent = ""
    return alert.runModal() == .alertSecondButtonReturn
}

func executeBridgeE2E(bridgeURL: String) -> Int32 {
    let client = BridgeClient(baseURLString: bridgeURL)
    let sem = DispatchSemaphore(value: 0)
    final class Box: @unchecked Sendable { var code: Int32 = 1 }
    let box = Box()

    Task {
        guard let initial = await client.fetchState(), !initial.sessions.isEmpty else {
            fputs("BRIDGE_E2E_FAIL: could not fetch live sessions from \(bridgeURL)\n", stderr)
            sem.signal()
            return
        }
        guard let adapters = await client.fetchAdapters(), adapters.ok, !adapters.adapters.isEmpty else {
            fputs("BRIDGE_E2E_FAIL: could not fetch adapters from \(bridgeURL)\n", stderr)
            sem.signal()
            return
        }
        let slug = initial.sessions[0].slug
        let prompt = "Swift↔Python 宛先と本文の確認"
        guard let shown = await client.previewDispatch(
            BridgeDispatchPayload(topicSlug: slug, mode: "設計", prompt: prompt, providers: ["claude"])
        ), !shown.reviewedDigest.isEmpty, liveDispatchReviewText(shown).contains(prompt) else {
            fputs("BRIDGE_E2E_FAIL: dispatch-preview failed\n", stderr)
            sem.signal()
            return
        }
        let unreviewed = await client.dispatch(
            BridgeDispatchPayload(topicSlug: slug, mode: "設計", prompt: prompt, providers: ["claude"], dryRun: false)
        )
        guard !unreviewed.ok else {
            fputs("BRIDGE_E2E_FAIL: unreviewed live dispatch was accepted\n", stderr)
            sem.signal()
            return
        }
        let res = await client.dispatch(
            BridgeDispatchPayload(
                topicSlug: slug,
                mode: "設計",
                prompt: "Swift↔Python ヘッドレスE2E検証プロンプト",
                providers: ["antigravity", "claude", "codex"]
            )
        )
        guard res.ok else {
            fputs("BRIDGE_E2E_FAIL: dispatch failed: \(res.message)\n", stderr)
            sem.signal()
            return
        }
        let adoptOK = await client.postSimple(
            path: "api/adopt",
            payload: BridgeAdoptPayload(
                topicSlug: slug,
                text: "左50%ワイド＋右折り紙タブ＋AEL検証ゲート",
                reason: "1セッション合議と並列実装を両立するため",
                rejectedAlternatives: ["1アプリ埋め込み"],
                constraints: ["delivery-unknown時の自動再送禁止"]
            )
        )
        let learnOK = await client.postSimple(
            path: "api/learn",
            payload: BridgeLearnPayload(
                topicSlug: slug,
                cardId: "lc-e2e-1",
                title: "Outbox パターン",
                status: "understood",
                memo: "E2E自動確認"
            )
        )
        let handoffRes = await client.postHandoffImpl(
            BridgeHandoffPayload(
                topicSlug: slug,
                targetRepo: "ai-round-table",
                worktreeBranch: "feat/e2e-worktree",
                provider: "devin",
                allowedScope: "roundtable/**",
                acceptanceCriteria: ["pytest green", "ael check"]
            )
        )
        let handoffOK = (handoffRes?.ok == true && !(handoffRes?.handoffPrompt ?? "").isEmpty)
        var implResultOK = false
        if let detail = await client.fetchTopicDetail(slug: slug),
           let hid = detail.handoffs.first?.id {
            implResultOK = await client.postSimple(
                path: "api/impl-result",
                payload: BridgeImplResultPayload(
                    topicSlug: slug,
                    handoffId: hid,
                    summary: "E2E 実装結果返却",
                    evidence: "headless e2e",
                    commitSha: "e2e0001"
                )
            )
        }
        let relayRes = await client.postRelayRound(
            BridgeRelayRoundPayload(
                topicSlug: slug,
                focusPrompt: "ClaudeとCodexの設計差分を1案に統合して",
                providers: ["claude", "codex"],
                quotedOpinions: [["provider": "claude", "summary": "外部Git正本を維持"]]
            )
        )
        let relayOK = (relayRes?.ok == true && !(relayRes?.relay?.packets.isEmpty ?? true))
        let topicOK = await client.postSimple(
            path: "api/topics",
            payload: BridgeCreateTopicPayload(
                slug: "e2e-created-topic",
                title: "E2E新規話題",
                repos: [RepoSpecItem(name: "ai-round-table", path: nil), RepoSpecItem(name: "nexus_ai", path: nil)],
                providers: ["antigravity", "claude", "codex"]
            )
        )
        guard adoptOK && learnOK && handoffOK && implResultOK && relayOK && topicOK else {
            fputs("BRIDGE_E2E_FAIL: adopt=\(adoptOK) learn=\(learnOK) handoff=\(handoffOK) implResult=\(implResultOK) relay=\(relayOK) topic=\(topicOK)\n", stderr)
            sem.signal()
            return
        }
        // Wave 5/6 loop: blocking question -> consensus blocked -> answer -> auto-proceed -> conflict + prototypes -> idea promote
        guard let qRes = await client.postJSON(path: "api/questions/ask", object: [
            "topicSlug": slug, "fromActorType": "ai", "fromActorId": "claude",
            "toActorId": "codex", "questionText": "E2E境界確認", "blocking": true
        ]), let qObj = qRes["question"] as? [String: Any], let qId = qObj["questionId"] as? String else {
            fputs("BRIDGE_E2E_FAIL: questions/ask failed\n", stderr)
            sem.signal()
            return
        }
        let cBlocked = await client.evaluateConsensus(BridgeConsensusEvaluatePayload(topicSlug: slug, allowAutoAdopt: false))
        guard cBlocked?.stage == "awaiting_answers", cBlocked?.autoProceed == false else {
            fputs("BRIDGE_E2E_FAIL: expected awaiting_answers, got \(String(describing: cBlocked?.stage))\n", stderr)
            sem.signal()
            return
        }
        let ansOK = await client.postSimple(
            path: "api/questions/answer",
            payload: BridgeAnswerQuestionPayload(questionId: qId, answerText: "確認済み", answeredByType: "ai", answeredById: "codex")
        )
        let memHit = await client.searchMemory(query: "E2E境界確認", topicSlug: slug)
        guard ansOK, (memHit?.items.count ?? 0) >= 1 else {
            fputs("BRIDGE_E2E_FAIL: answer=\(ansOK) memHits=\(memHit?.items.count ?? -1)\n", stderr)
            sem.signal()
            return
        }
        guard let cAutoRes = await client.postJSON(path: "api/consensus/evaluate", object: [
            "topicSlug": slug,
            "allowAutoAdopt": false,
            "opinions": [
                ["seatId": "s-claude", "provider": "claude", "summary": "同意します", "stance": "agree"],
                ["seatId": "s-codex", "provider": "codex", "summary": "LGTM 承認", "stance": "agree"]
            ]
        ]), let cAuto = cAutoRes["consensus"] as? [String: Any], (cAuto["autoProceed"] as? Bool) == true else {
            fputs("BRIDGE_E2E_FAIL: unanimous autoProceed check failed\n", stderr)
            sem.signal()
            return
        }
        guard let confRes = await client.postJSON(path: "api/conflicts/open", object: [
            "topicSlug": slug, "title": "E2E検索方式", "conflictKind": "design", "positions": []
        ]), let cObj = confRes["conflict"] as? [String: Any], let confId = cObj["conflictId"] as? String else {
            fputs("BRIDGE_E2E_FAIL: conflicts/open failed\n", stderr)
            sem.signal()
            return
        }
        let p1 = await client.postSimple(path: "api/conflicts/prototype", payload: BridgeConflictPrototypePayload(conflictId: confId, protoId: "p1", label: "案A", owner: "claude", passed: true, score: 92, latencyMs: 10))
        let resOK = await client.postSimple(path: "api/conflicts/resolve", payload: BridgeConflictResolvePayload(conflictId: confId, strategy: "prototype_win", winnerId: "p1", rationale: "E2E勝案", decidedByType: "system", decidedById: "consensus"))
        guard p1 && resOK else {
            fputs("BRIDGE_E2E_FAIL: proto=\(p1) resolve=\(resOK)\n", stderr)
            sem.signal()
            return
        }
        guard let ideaRes = await client.postJSON(path: "api/ideas/record", object: [
            "topicSlug": slug, "actorType": "ai", "actorId": "grok", "provider": "grok",
            "title": "E2E改善案", "detail": "テスト自動改善", "impactScore": 4
        ]), let ideaObj = ideaRes["idea"] as? [String: Any], let ideaId = ideaObj["ideaId"] as? String else {
            fputs("BRIDGE_E2E_FAIL: ideas/record failed\n", stderr)
            sem.signal()
            return
        }
        let promoOK = await client.postSimple(
            path: "api/ideas/promote",
            payload: BridgePromoteIdeaPayload(ideaId: ideaId, newTopicSlug: "e2e-promoted-idea", newTopicTitle: "E2E改善案")
        )
        guard promoOK else {
            fputs("BRIDGE_E2E_FAIL: ideas/promote failed\n", stderr)
            sem.signal()
            return
        }
        print("BRIDGE_E2E_PASSED: slug=\(slug) adapters=\(adapters.adapters.count) all_endpoints=ALL_OK")
        box.code = 0
        sem.signal()
    }

    if sem.wait(timeout: .now() + 30.0) == .timedOut {
        fputs("BRIDGE_E2E_FAIL: timed out after 30s\n", stderr)
        return 1
    }
    return box.code
}

@MainActor
final class DeckAppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate {
    let config: CLIConfig
    let magnet = WindowMagnetController()
    let bridge: BridgeClient
    var window: NSWindow?
    var activeViewModel: DeckViewModel?
    private var resizeDebounceWorkItem: DispatchWorkItem?
    private var pollTimer: Timer?

    init(config: CLIConfig) {
        self.config = config
        self.bridge = BridgeClient(baseURLString: config.bridgeURL)
    }

    private func applyLiveState(_ live: DeckState, to viewModel: DeckViewModel, preferredSlug: String? = nil) {
        let current = viewModel.state
        var merged = live
        merged.widthMode = current.widthMode
        merged.usageExpanded = current.usageExpanded
        merged.activeRightProvider = current.activeRightProvider
        merged.selectedChromeProfile = current.selectedChromeProfile
        merged.selectedProviderFilter = current.selectedProviderFilter
        let oldSlug = current.activeSession?.slug
        let targetSlug = preferredSlug ?? oldSlug
        if let slug = targetSlug, let matched = merged.sessions.first(where: { $0.slug == slug }) {
            merged.activeSessionId = matched.id
            if current.selectedRepoFilter == "すべてのリポジトリ" || matched.repos.contains(current.selectedRepoFilter) {
                merged.selectedRepoFilter = current.selectedRepoFilter
            }
        }
        if merged.activeSession?.slug != oldSlug {
            viewModel.resetDraftsForTopicSwitch()
        }
        viewModel.state = merged
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        if let outPath = config.snapshotOutPath {
            renderSnapshotAndExit(fixture: config.fixtureName, outPath: outPath)
            return
        }

        let viewModel = DeckViewModel(state: DeckState.fixture(config.fixtureName))
        self.activeViewModel = viewModel
        let rootView = DeckRootView(
            viewModel: viewModel,
            onSnapThread: { [weak self] thread in
                guard let self else { return }
                let outcome = self.magnet.openAndSnapSeat(
                    thread,
                    topicRepos: viewModel.state.activeSession?.repos ?? [],
                    topicTitle: viewModel.state.activeSession?.title ?? "",
                    panelWindow: self.window
                )
                viewModel.state.magnetStatusText = outcome.statusMessage
                print("[WindowMagnet] \(outcome.statusMessage)")
            },
            onSnapChromeProfile: { [weak self] profile in
                guard let self else { return }
                let outcome = self.magnet.snapChromeProfileToRight(profileDirectory: profile, panelWindow: self.window)
                viewModel.state.magnetStatusText = "\(outcome.statusMessage) [\(profile)]"
                print("[WindowMagnet] \(outcome.statusMessage) profile=\(profile)")
            },
            onToggleWidthMode: { [weak self] mode in
                guard let self, let win = self.window else { return }
                self.magnet.dockLeft(window: win, widthMode: mode)
            },
            onToggleRightSidebar: { [weak self] in
                guard let self else { return }
                let outcome = self.magnet.toggleRightAppSidebar(appName: viewModel.state.activeRightProvider.macAppName)
                viewModel.state.magnetStatusText = outcome.statusMessage
                print("[WindowMagnet] sidebar \(outcome.statusMessage)")
            },
            onDispatchPrompt: { [weak self] prompt, mode, selectedTargets, dryRun, completion in
                guard let self else {
                    completion(false)
                    return
                }
                let targets = selectedTargets.filter { $0 != "chrome" }
                guard !targets.isEmpty else {
                    viewModel.state.magnetStatusText = "送信対象の AI 席がありません（空送信を中止）"
                    completion(false)
                    return
                }
                let slug = viewModel.state.activeSession?.slug ?? ""
                let roundTag = viewModel.state.activeSession?.threads.first?.updatedAgo ?? "R1"
                let idemKey = deterministicDispatchKey(
                    slug: slug,
                    roundTag: roundTag,
                    mode: mode.rawValue,
                    targets: targets,
                    prompt: prompt
                )
                Task { @MainActor in
                    var payload = BridgeDispatchPayload(
                        topicSlug: slug,
                        mode: mode.rawValue,
                        prompt: prompt,
                        providers: targets,
                        dryRun: dryRun,
                        idempotencyKey: idemKey
                    )
                    if !dryRun {
                        guard let shown = await self.bridge.previewDispatch(payload) else {
                            viewModel.state.magnetStatusText = "送信内容を確認できないため送信しませんでした"
                            completion(false)
                            return
                        }
                        guard confirmLiveDispatch(shown, topicSlug: slug) else {
                            viewModel.state.magnetStatusText = "実送信を取りやめました"
                            completion(false)
                            return
                        }
                        payload.reviewedDigest = shown.reviewedDigest
                    }
                    let res = await self.bridge.dispatch(payload)
                    if res.ok, let live = await self.bridge.fetchState(activeSlug: slug), !live.sessions.isEmpty {
                        self.applyLiveState(live, to: viewModel, preferredSlug: slug)
                    }
                    viewModel.state.magnetStatusText = res.message
                    completion(res.ok)
                    print("[Bridge] dispatch ok=\(res.ok) dryRun=\(dryRun) msg=\(res.message)")
                }
            },
            onCreateTopic: { [weak self] title, repoSpecs in
                guard let self else { return }
                let safeSlug = normalizeTopicSlug(title)
                Task { @MainActor in
                    let ok = await self.bridge.postSimple(
                        path: "api/topics",
                        payload: BridgeCreateTopicPayload(slug: safeSlug, title: title, repos: repoSpecs, providers: ["antigravity", "claude", "codex", "grok"])
                    )
                    if ok, let live = await self.bridge.fetchState(activeSlug: safeSlug), !live.sessions.isEmpty {
                        self.applyLiveState(live, to: viewModel, preferredSlug: safeSlug)
                        if viewModel.showDetailDrawer {
                            let fetched = await self.bridge.fetchTopicDetail(slug: safeSlug)
                            if viewModel.state.activeSession?.slug == safeSlug {
                                viewModel.topicDetail = fetched
                            }
                        }
                        viewModel.state.magnetStatusText = "新規話題を作成: \(title)"
                    } else {
                        viewModel.state.magnetStatusText = ok ? "新規話題を作成しました" : "ブリッジ未接続のためローカル待機"
                    }
                }
            },
            onAdoptSpec: { [weak self] specText, reason in
                guard let self else { return }
                let slug = viewModel.state.activeSession?.slug ?? ""
                Task { @MainActor in
                    let ok = await self.bridge.postSimple(
                        path: "api/adopt",
                        payload: BridgeAdoptPayload(topicSlug: slug, text: specText, reason: reason, rejectedAlternatives: [], constraints: [])
                    )
                    if ok {
                        if let live = await self.bridge.fetchState(activeSlug: slug), !live.sessions.isEmpty {
                            self.applyLiveState(live, to: viewModel, preferredSlug: slug)
                        }
                        let fetched = await self.bridge.fetchTopicDetail(slug: slug)
                        if viewModel.state.activeSession?.slug == slug {
                            viewModel.topicDetail = fetched
                        }
                        viewModel.state.magnetStatusText = "Spec を採用確定しました（下の実装委任へ進めます）"
                    } else {
                        viewModel.state.magnetStatusText = "採用保存失敗（ブリッジまたは台帳を確認）"
                    }
                }
            },
            onRelayRound: { [weak self] focusPrompt, selectedTargets in
                guard let self else { return }
                let targets = selectedTargets.filter { $0 != "chrome" }
                guard !targets.isEmpty else {
                    viewModel.state.magnetStatusText = "引用リレー対象の AI 席がありません"
                    return
                }
                let slug = viewModel.state.activeSession?.slug ?? ""
                let quotes = (viewModel.state.activeSession?.threads ?? [])
                    .filter { $0.hasCollectedAnswer || !$0.summary.isEmpty }
                    .prefix(4)
                    .map { ["provider": $0.provider.rawValue, "summary": $0.tldr.isEmpty ? $0.summary : $0.tldr] }
                Task { @MainActor in
                    if let res = await self.bridge.postRelayRound(
                        BridgeRelayRoundPayload(topicSlug: slug, focusPrompt: focusPrompt, providers: targets, quotedOpinions: quotes)
                    ), res.ok {
                        let combined = (res.relay?.packets ?? [])
                            .map { $0.instruction }
                            .joined(separator: "\n\n---\n\n")
                        if !combined.isEmpty {
                            let pb = NSPasteboard.general
                            pb.clearContents()
                            pb.setString(combined, forType: .string)
                        }
                        let targetLabel = targets.joined(separator: ", ")
                        viewModel.state.magnetStatusText = "引用リレー作成＆コピー完了（対象: \(targetLabel)）"
                    } else {
                        viewModel.state.magnetStatusText = "引用リレー失敗（ブリッジまたは台帳を確認）"
                    }
                }
            },
            onCollectResponses: { [weak self] in
                guard let self else { return }
                let slug = viewModel.state.activeSession?.slug ?? ""
                Task { @MainActor in
                    let ok = await self.bridge.postSimple(
                        path: "api/collect",
                        payload: BridgeCollectPayload(topicSlug: slug)
                    )
                    if ok, let live = await self.bridge.fetchState(activeSlug: slug), !live.sessions.isEmpty {
                        self.applyLiveState(live, to: viewModel, preferredSlug: slug)
                        viewModel.state.magnetStatusText = "各席の最新回答を収集しました"
                    } else {
                        viewModel.state.magnetStatusText = ok ? "回答収集完了" : "回答収集失敗（ブリッジ確認）"
                    }
                }
            },
            onDiscoverSessions: { [weak self] in
                guard let self else { return }
                Task { @MainActor in
                    let repo = viewModel.state.activeSession?.repos.first
                    let found = await self.bridge.discoverSessions(repo: repo)
                    viewModel.discoveredSessions = found
                    viewModel.state.magnetStatusText = "ローカルセッション \(found.count)件を検出"
                }
            },
            onBindSession: { [weak self] thread, candidate in
                guard let self else { return }
                let slug = viewModel.state.activeSession?.slug ?? ""
                Task { @MainActor in
                    let ok = await self.bridge.postSimple(
                        path: "api/bind-seat",
                        payload: BridgeBindSeatPayload(
                            topicSlug: slug,
                            seatId: thread.id,
                            provider: thread.provider.rawValue,
                            threadRef: candidate.threadRef,
                            windowHint: candidate.repoName.isEmpty ? nil : candidate.repoName,
                            title: candidate.title
                        )
                    )
                    if ok, let live = await self.bridge.fetchState(activeSlug: slug), !live.sessions.isEmpty {
                        self.applyLiveState(live, to: viewModel, preferredSlug: slug)
                        viewModel.state.magnetStatusText = "\(thread.provider.displayName) 席を紐付けました"
                    } else {
                        viewModel.state.magnetStatusText = "席紐付けに失敗しました"
                    }
                }
            },
            onLoadTopicDetail: { [weak self] slug in
                guard let self else { return }
                Task { @MainActor in
                    let fetched = await self.bridge.fetchTopicDetail(slug: slug)
                    // 高速話題切替時の stale 上書きを防止
                    guard viewModel.state.activeSession?.slug == slug else { return }
                    viewModel.topicDetail = fetched
                }
            },
            onHandoffImpl: { [weak self] provider, branch, scope, completion in
                guard let self else {
                    completion(false)
                    return
                }
                let slug = viewModel.state.activeSession?.slug ?? ""
                let repo = viewModel.state.activeSession?.repos.first ?? slug
                Task { @MainActor in
                    if let res = await self.bridge.postHandoffImpl(
                        BridgeHandoffPayload(
                            topicSlug: slug,
                            targetRepo: repo,
                            worktreeBranch: branch,
                            provider: provider,
                            allowedScope: scope,
                            acceptanceCriteria: ["pytest", "formal_verify"]
                        )
                    ), res.ok {
                        let fetched = await self.bridge.fetchTopicDetail(slug: slug)
                        if viewModel.state.activeSession?.slug == slug {
                            if let prompt = res.handoffPrompt, !prompt.isEmpty {
                                viewModel.lastCopiedHandoffPrompt = prompt
                                let pb = NSPasteboard.general
                                pb.clearContents()
                                pb.setString(prompt, forType: .string)
                            }
                            viewModel.topicDetail = fetched
                            if let latestHid = fetched?.handoffs.first?.id {
                                viewModel.implResultHandoffId = latestHid
                            }
                            viewModel.state.magnetStatusText = "\(provider) 向け実装依頼を作成＆コピー: \(branch)"
                            completion(true)
                        } else {
                            completion(false)
                        }
                    } else {
                        if viewModel.state.activeSession?.slug == slug {
                            viewModel.state.magnetStatusText = "受渡し記録に失敗（先に Spec を採用してください）"
                        }
                        completion(false)
                    }
                }
            },
            onRecordImplResult: { [weak self] handoffId, summary, evidence, commitSha, completion in
                guard let self else {
                    completion(false)
                    return
                }
                let slug = viewModel.state.activeSession?.slug ?? ""
                Task { @MainActor in
                    let ok = await self.bridge.postSimple(
                        path: "api/impl-result",
                        payload: BridgeImplResultPayload(
                            topicSlug: slug,
                            handoffId: handoffId,
                            summary: summary,
                            evidence: evidence,
                            commitSha: commitSha
                        )
                    )
                    if ok {
                        if let live = await self.bridge.fetchState(activeSlug: slug), !live.sessions.isEmpty {
                            self.applyLiveState(live, to: viewModel, preferredSlug: slug)
                        }
                        let fetched = await self.bridge.fetchTopicDetail(slug: slug)
                        if viewModel.state.activeSession?.slug == slug {
                            viewModel.topicDetail = fetched
                            viewModel.state.magnetStatusText = "実装結果を円卓へ記録しました"
                            completion(true)
                        } else {
                            completion(false)
                        }
                    } else {
                        if viewModel.state.activeSession?.slug == slug {
                            viewModel.state.magnetStatusText = "実装結果の記録に失敗（Handoff ID と要約を確認）"
                        }
                        completion(false)
                    }
                }
            },
            onRecordLearning: { [weak self] title, status, memo in
                guard let self else { return }
                let slug = viewModel.state.activeSession?.slug ?? ""
                let cid = "lc-\(UUID().uuidString.prefix(8).lowercased())"
                Task { @MainActor in
                    let ok = await self.bridge.postSimple(
                        path: "api/learn",
                        payload: BridgeLearnPayload(topicSlug: slug, cardId: cid, title: title, status: status, memo: memo)
                    )
                    if ok {
                        let fetched = await self.bridge.fetchTopicDetail(slug: slug)
                        if viewModel.state.activeSession?.slug == slug {
                            viewModel.topicDetail = fetched
                        }
                        viewModel.state.magnetStatusText = "学習カードを記録: \(title)"
                    } else {
                        viewModel.state.magnetStatusText = "学習カード記録に失敗"
                    }
                }
            },
            onCopyPrompt: { text in
                let pb = NSPasteboard.general
                pb.clearContents()
                pb.setString(text, forType: .string)
                viewModel.state.magnetStatusText = "クリップボードへコピーしました（手動貼付用）"
            },
            onPickRepoFolder: {
                let panel = NSOpenPanel()
                panel.canChooseDirectories = true
                panel.canChooseFiles = false
                panel.allowsMultipleSelection = false
                panel.prompt = "追加"
                if panel.runModal() == .OK, let url = panel.url {
                    return RepoSpecItem(name: url.lastPathComponent, path: url.path)
                }
                return nil
            },
            onEvaluateConsensus: { [weak self] allowAutoAdopt in
                guard let self else { return }
                let slug = viewModel.state.activeSession?.slug ?? ""
                Task { @MainActor in
                    if let res = await self.bridge.evaluateConsensus(BridgeConsensusEvaluatePayload(topicSlug: slug, allowAutoAdopt: allowAutoAdopt)) {
                        let fetched = await self.bridge.fetchTopicDetail(slug: slug)
                        if viewModel.state.activeSession?.slug == slug {
                            viewModel.topicDetail = fetched
                        }
                        viewModel.state.magnetStatusText = "合議判定: \(res.stageLabel)"
                    } else {
                        viewModel.state.magnetStatusText = "合議判定に失敗しました"
                    }
                }
            },
            onSearchMemory: { [weak self] query, actorFilter in
                guard let self else { return }
                Task { @MainActor in
                    let res = await self.bridge.searchMemory(query: query, actorType: actorFilter)
                    viewModel.memorySearchResults = res?.items
                    viewModel.state.magnetStatusText = "記憶検索: \(res?.items.count ?? 0)件ヒット"
                }
            },
            onConsolidateMemory: { [weak self] in
                guard let self else { return }
                let slug = viewModel.state.activeSession?.slug ?? ""
                Task { @MainActor in
                    let ok = await self.bridge.postSimple(path: "api/memory/consolidate", payload: BridgeEmptyPayload())
                    if ok {
                        let fetched = await self.bridge.fetchTopicDetail(slug: slug)
                        if viewModel.state.activeSession?.slug == slug {
                            viewModel.topicDetail = fetched
                        }
                        viewModel.state.magnetStatusText = "Sleep統合を完了しました"
                    } else {
                        viewModel.state.magnetStatusText = "Sleep統合に失敗しました"
                    }
                }
            },
            onAskQuestion: { [weak self] toActor, text, blocking in
                guard let self else { return }
                let slug = viewModel.state.activeSession?.slug ?? ""
                Task { @MainActor in
                    let ok = await self.bridge.postSimple(
                        path: "api/questions/ask",
                        payload: BridgeAskQuestionPayload(topicSlug: slug, fromActorType: "human", fromActorId: "chair", toActorId: toActor, questionText: text, blocking: blocking)
                    )
                    if ok {
                        let fetched = await self.bridge.fetchTopicDetail(slug: slug)
                        if viewModel.state.activeSession?.slug == slug {
                            viewModel.topicDetail = fetched
                        }
                        viewModel.state.magnetStatusText = "@\(toActor) へ質問を登録"
                    } else {
                        viewModel.state.magnetStatusText = "質問の登録に失敗しました"
                    }
                }
            },
            onAnswerQuestion: { [weak self] qid, answerText, _ in
                guard let self else { return }
                let slug = viewModel.state.activeSession?.slug ?? ""
                Task { @MainActor in
                    let ok = await self.bridge.postSimple(
                        path: "api/questions/answer",
                        payload: BridgeAnswerQuestionPayload(questionId: qid, answerText: answerText, answeredByType: "human", answeredById: "chair")
                    )
                    if ok {
                        let fetched = await self.bridge.fetchTopicDetail(slug: slug)
                        if viewModel.state.activeSession?.slug == slug {
                            viewModel.topicDetail = fetched
                        }
                        viewModel.state.magnetStatusText = "質問への回答を記録しました"
                    } else {
                        viewModel.state.magnetStatusText = "回答の記録に失敗しました"
                    }
                }
            },
            onResolveConflict: { [weak self] conflictId, winnerId, rationale in
                guard let self else { return }
                let slug = viewModel.state.activeSession?.slug ?? ""
                Task { @MainActor in
                    let ok = await self.bridge.postSimple(
                        path: "api/conflicts/resolve",
                        payload: BridgeConflictResolvePayload(conflictId: conflictId, strategy: "prototype_win", winnerId: winnerId, rationale: rationale, decidedByType: "system", decidedById: "consensus")
                    )
                    if ok {
                        let fetched = await self.bridge.fetchTopicDetail(slug: slug)
                        if viewModel.state.activeSession?.slug == slug {
                            viewModel.topicDetail = fetched
                        }
                        viewModel.state.magnetStatusText = "対立を勝案 \(winnerId) で解決"
                    } else {
                        viewModel.state.magnetStatusText = "対立の解決記録に失敗しました"
                    }
                }
            },
            onPromoteIdea: { [weak self] idea in
                guard let self else { return }
                let slug = viewModel.state.activeSession?.slug ?? ""
                let suffix = String(idea.ideaId.lowercased().filter { $0.isASCII && ($0.isLetter || $0.isNumber) }.suffix(6))
                let baseSlug = normalizeTopicSlug(idea.title)
                let newSlug = suffix.isEmpty ? baseSlug : "\(baseSlug)-\(suffix)"
                Task { @MainActor in
                    let ok = await self.bridge.postSimple(
                        path: "api/ideas/promote",
                        payload: BridgePromoteIdeaPayload(ideaId: idea.ideaId, newTopicSlug: newSlug, newTopicTitle: idea.title)
                    )
                    if ok, let live = await self.bridge.fetchState(activeSlug: newSlug), !live.sessions.isEmpty {
                        self.applyLiveState(live, to: viewModel, preferredSlug: newSlug)
                        if viewModel.showDetailDrawer {
                            let fetched = await self.bridge.fetchTopicDetail(slug: newSlug)
                            if viewModel.state.activeSession?.slug == newSlug {
                                viewModel.topicDetail = fetched
                            }
                        }
                        viewModel.state.magnetStatusText = "アイデアを新規話題へ昇格: \(idea.title)"
                    } else if ok {
                        let fetched = await self.bridge.fetchTopicDetail(slug: slug)
                        if viewModel.state.activeSession?.slug == slug {
                            viewModel.topicDetail = fetched
                        }
                    } else {
                        viewModel.state.magnetStatusText = "アイデア昇格に失敗（slug衝突またはブリッジを確認）"
                    }
                }
            }
        )

        Task { @MainActor [weak self] in
            guard let self else { return }
            if let live = await self.bridge.fetchState() {
                if !live.sessions.isEmpty {
                    self.applyLiveState(live, to: viewModel)
                    let activeSlug = viewModel.state.activeSession?.slug
                    let repo = viewModel.state.activeSession?.repos.first
                    viewModel.discoveredSessions = await self.bridge.discoverSessions(repo: repo)
                    if let slug = activeSlug {
                        let fetched = await self.bridge.fetchTopicDetail(slug: slug)
                        if viewModel.state.activeSession?.slug == slug {
                            viewModel.topicDetail = fetched
                            if viewModel.implResultHandoffId.isEmpty, let latestHid = fetched?.handoffs.first?.id {
                                viewModel.implResultHandoffId = latestHid
                            }
                        }
                    }
                } else {
                    viewModel.state.bridgeConnected = true
                    viewModel.state.magnetStatusText = "SSOT接続済み（議題未作成のためプレビュー表示）"
                }
            } else {
                viewModel.state.bridgeConnected = false
                viewModel.state.magnetStatusText = "オフラインプレビュー（ブリッジ未起動）"
            }
        }

        // 15秒間隔の軽量ポーリングで最新状態を自動同期（UI状態・選択話題は維持）
        pollTimer = Timer.scheduledTimer(withTimeInterval: 15.0, repeats: true) { [weak self] _ in
            Task { @MainActor [weak self] in
                guard let self, let vm = self.activeViewModel else { return }
                let slug = vm.state.activeSession?.slug
                if let live = await self.bridge.fetchState(activeSlug: slug), !live.sessions.isEmpty {
                    self.applyLiveState(live, to: vm, preferredSlug: slug)
                }
            }
        }

        let panel = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 700, height: 840),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        panel.title = "Roundtable Deck"
        panel.titlebarAppearsTransparent = true
        panel.appearance = NSAppearance(named: .darkAqua)
        panel.isReleasedWhenClosed = false
        panel.collectionBehavior = [.moveToActiveSpace]
        panel.level = .normal
        panel.delegate = self
        panel.contentView = NSHostingView(rootView: rootView)
        panel.makeKeyAndOrderFront(nil)
        magnet.dockLeft(window: panel, widthMode: viewModel.state.widthMode)
        self.window = panel
        NSApp.activate(ignoringOtherApps: true)
    }

    func applicationWillTerminate(_ notification: Notification) {
        pollTimer?.invalidate()
        pollTimer = nil
    }

    func windowDidResize(_ notification: Notification) {
        resizeDebounceWorkItem?.cancel()
        let work = DispatchWorkItem { [weak self] in
            Task { @MainActor [weak self] in
                guard let self, let vm = self.activeViewModel else { return }
                let prov = vm.state.activeRightProvider
                let outcome = self.magnet.snapToRight(
                    appName: prov.macAppName,
                    panelWindow: self.window,
                    activateTarget: false
                )
                vm.state.magnetStatusText = outcome.statusMessage
            }
        }
        resizeDebounceWorkItem = work
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.15, execute: work)
    }

    private func renderSnapshotAndExit(fixture: String, outPath: String) {
        let state = DeckState.fixture(fixture)
        let size = NSSize(width: state.widthMode.fallbackWidth, height: 780)
        let viewModel = DeckViewModel(state: state)
        if fixture == "detail_drawer" || fixture == "drawer_memory" || fixture == "drawer_conflicts" || fixture == "drawer_ideas" {
            viewModel.showDetailDrawer = true
            viewModel.topicDetail = DeckState.detailFixture()
            switch fixture {
            case "drawer_memory": viewModel.detailTab = .memory
            case "drawer_conflicts": viewModel.detailTab = .conflicts
            case "drawer_ideas": viewModel.detailTab = .ideas
            default: viewModel.detailTab = .spec
            }
        }
        let hostingView = NSHostingView(rootView: DeckRootView(viewModel: viewModel).frame(width: size.width, height: size.height))
        hostingView.frame = NSRect(origin: .zero, size: size)
        hostingView.appearance = NSAppearance(named: .darkAqua)

        let offscreen = NSWindow(
            contentRect: NSRect(origin: NSPoint(x: -10000, y: -10000), size: size),
            styleMask: [.borderless],
            backing: .buffered,
            defer: false
        )
        offscreen.appearance = NSAppearance(named: .darkAqua)
        offscreen.contentView = hostingView
        offscreen.layoutIfNeeded()
        hostingView.layoutSubtreeIfNeeded()

        guard let rep = hostingView.bitmapImageRepForCachingDisplay(in: hostingView.bounds) else {
            fputs("ERROR: failed to create bitmap rep\n", stderr)
            exit(1)
        }
        hostingView.cacheDisplay(in: hostingView.bounds, to: rep)

        guard let pngData = rep.representation(using: .png, properties: [:]) else {
            fputs("ERROR: failed to encode PNG\n", stderr)
            exit(1)
        }

        let url = URL(fileURLWithPath: outPath)
        do {
            try FileManager.default.createDirectory(
                at: url.deletingLastPathComponent(),
                withIntermediateDirectories: true
            )
            try pngData.write(to: url)
            print("SNAPSHOT_SAVED: \(outPath) (\(rep.pixelsWide)x\(rep.pixelsHigh))")
            exit(0)
        } catch {
            fputs("ERROR: failed to write snapshot: \(error)\n", stderr)
            exit(1)
        }
    }
}

let config = CLIConfig.parse(CommandLine.arguments)
if config.runSelfTest {
    exit(executeSelfTests())
}
if config.runBridgeE2E {
    exit(executeBridgeE2E(bridgeURL: config.bridgeURL))
}
let app = NSApplication.shared
app.setActivationPolicy(config.snapshotOutPath != nil ? .prohibited : .regular)
let delegate = DeckAppDelegate(config: config)
app.delegate = delegate
app.run()
