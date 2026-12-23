import AppKit
import SwiftUI

struct CLIConfig {
    var fixtureName: String = "default"
    var snapshotOutPath: String?
    var bridgeURL: String = "http://127.0.0.1:8765"
    var runSelfTest: Bool = false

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
            default:
                break
            }
            idx += 1
        }
        return cfg
    }
}

func executeSelfTests() -> Int32 {
    let screen = CGRect(x: 0, y: 0, width: 1728, height: 1117)
    let visible = CGRect(x: 0, y: 70, width: 1728, height: 1012)
    let right = WindowMagnetLayout.computeRightWindowFrame(
        screenFrame: screen,
        visibleFrame: visible,
        panelWidth: 328,
        gap: 6
    )
    guard abs(right.origin.x - 334) < 0.1,
          abs(right.origin.y - 35) < 0.1,
          abs(right.width - 1394) < 0.1,
          abs(right.height - 1012) < 0.1 else {
        fputs("SELF_TEST_FAIL: right magnet frame mismatch \(right)\n", stderr)
        return 1
    }

    let gate = DeckState.fixture("decision_gate")
    guard gate.activeSession?.gateReason != nil else {
        fputs("SELF_TEST_FAIL: decision_gate fixture missing gateReason\n", stderr)
        return 1
    }

    let expanded = DeckState.fixture("usage_expanded")
    guard expanded.usageExpanded && expanded.usages.count == 5 else {
        fputs("SELF_TEST_FAIL: usage_expanded fixture mismatch\n", stderr)
        return 1
    }

    print("SELF_TEST_PASSED: 3/3 checks ok")
    return 0
}

@MainActor
final class DeckAppDelegate: NSObject, NSApplicationDelegate {
    let config: CLIConfig
    let magnet = WindowMagnetController()
    let bridge: BridgeClient
    var window: NSWindow?

    init(config: CLIConfig) {
        self.config = config
        self.bridge = BridgeClient(baseURLString: config.bridgeURL)
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        if let outPath = config.snapshotOutPath {
            renderSnapshotAndExit(fixture: config.fixtureName, outPath: outPath)
            return
        }

        let viewModel = DeckViewModel(state: DeckState.fixture(config.fixtureName))
        let rootView = DeckRootView(
            viewModel: viewModel,
            onSnapProvider: { [weak self] provider in
                guard let self else { return }
                let outcome = self.magnet.snapToRight(appName: provider.macAppName, panelWindow: self.window)
                viewModel.state.magnetStatusText = outcome.statusMessage
                print("[WindowMagnet] \(outcome.statusMessage)")
            },
            onDispatchPrompt: { [weak self] prompt, mode in
                guard let self else { return }
                Task { @MainActor in
                    let res = await self.bridge.dispatch(
                        BridgeDispatchPayload(
                            topicSlug: viewModel.state.activeSession?.slug ?? "default",
                            mode: mode.rawValue,
                            prompt: prompt,
                            providers: ["antigravity", "claude", "codex", "grok"]
                        )
                    )
                    viewModel.state.magnetStatusText = res.message
                    if res.ok, let live = await self.bridge.fetchState(), !live.sessions.isEmpty {
                        viewModel.state = live
                        viewModel.state.magnetStatusText = res.message
                    }
                    print("[Bridge] dispatch ok=\(res.ok) msg=\(res.message)")
                }
            }
        )

        Task { @MainActor [weak self] in
            guard let self else { return }
            if let live = await self.bridge.fetchState() {
                if !live.sessions.isEmpty {
                    viewModel.state = live
                } else {
                    viewModel.state.bridgeConnected = true
                    viewModel.state.magnetStatusText = "SSOT接続済み（議題未作成のためプレビュー表示）"
                }
            } else {
                viewModel.state.bridgeConnected = false
                viewModel.state.magnetStatusText = "オフラインプレビュー（ブリッジ未起動）"
            }
        }

        let panel = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 336, height: 820),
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
        panel.contentView = NSHostingView(rootView: rootView)
        panel.makeKeyAndOrderFront(nil)
        magnet.dockLeft(window: panel, width: 336)
        self.window = panel
        NSApp.activate(ignoringOtherApps: true)
    }

    private func renderSnapshotAndExit(fixture: String, outPath: String) {
        let size = NSSize(width: 344, height: 780)
        let viewModel = DeckViewModel(state: DeckState.fixture(fixture))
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
let app = NSApplication.shared
app.setActivationPolicy(config.snapshotOutPath != nil ? .prohibited : .regular)
let delegate = DeckAppDelegate(config: config)
app.delegate = delegate
app.run()
