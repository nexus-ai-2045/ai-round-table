import AppKit
import ApplicationServices
import Foundation

struct ChromeProfileInfo: Identifiable, Equatable, Sendable {
    let directory: String
    let displayName: String
    var id: String { directory }
}

enum ChromeProfileDiscovery {
    static func loadLocalProfiles(localStateURL: URL? = nil) -> [ChromeProfileInfo] {
        let url = localStateURL ?? FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support/Google/Chrome/Local State")
        guard let data = try? Data(contentsOf: url),
              let root = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let profile = root["profile"] as? [String: Any],
              let infoCache = profile["info_cache"] as? [String: Any] else {
            return [ChromeProfileInfo(directory: "Default", displayName: "Default")]
        }

        var items: [ChromeProfileInfo] = []
        for (dir, raw) in infoCache {
            if let dict = raw as? [String: Any] {
                let name = (dict["name"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines)
                items.append(ChromeProfileInfo(directory: dir, displayName: (name?.isEmpty == false ? name! : dir)))
            }
        }
        items.sort {
            if $0.directory == "Default" { return true }
            if $1.directory == "Default" { return false }
            return $0.displayName.localizedCaseInsensitiveCompare($1.displayName) == .orderedAscending
        }
        return items.isEmpty ? [ChromeProfileInfo(directory: "Default", displayName: "Default")] : items
    }
}

enum MagnetOutcome: Equatable, Sendable {
    case snapped(appName: String, frame: CGRect)
    case chatOpenRequested(appName: String, target: String)
    case manualGuideRequired(appName: String, reason: String)
    case appNotRunning(appName: String)

    var statusMessage: String {
        switch self {
        case .snapped(let app, _):
            return "\(app) を右側領域へスナップ"
        case .chatOpenRequested(let app, let target):
            return "\(app) でスレッド \(String(target.prefix(8))) を開くよう要求"
        case .manualGuideRequired(let app, let reason):
            return "\(app): 手動確認が必要（\(reason)）"
        case .appNotRunning(let app):
            return "\(app) は未起動です"
        }
    }
}

enum ThreadRefValidator {
    static func canonicalUUID(_ raw: String?) -> String? {
        guard let raw = raw?.trimmingCharacters(in: .whitespacesAndNewlines),
              raw.range(
                  of: "^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$",
                  options: .regularExpression
              ) != nil else {
            return nil
        }
        return raw.lowercased()
    }
}

struct WindowMagnetLayout {
    static func computeRightWindowFrame(
        screenFrame: CGRect,
        visibleFrame: CGRect,
        panelWidth: CGFloat,
        gap: CGFloat = 6
    ) -> CGRect {
        let targetX = visibleFrame.minX + panelWidth + gap
        let targetWidth = max(400, visibleFrame.maxX - targetX)
        let axTopY = screenFrame.maxY - visibleFrame.maxY
        return CGRect(x: targetX, y: axTopY, width: targetWidth, height: visibleFrame.height)
    }

    static func computeLeftPanelFrame(
        visibleFrame: CGRect,
        widthMode: PanelWidthMode = .wide
    ) -> CGRect {
        let desired = widthMode == .wide
            ? max(560, min(760, visibleFrame.width * widthMode.targetRatio))
            : min(344, visibleFrame.width * 0.35)
        return CGRect(
            x: visibleFrame.minX,
            y: visibleFrame.minY,
            width: desired,
            height: visibleFrame.height
        )
    }
}

@MainActor
final class WindowMagnetController {
    func dockLeft(window: NSWindow, widthMode: PanelWidthMode = .wide) {
        guard let screen = window.screen ?? NSScreen.main else { return }
        let frame = WindowMagnetLayout.computeLeftPanelFrame(
            visibleFrame: screen.visibleFrame,
            widthMode: widthMode
        )
        window.setFrame(frame, display: true, animate: true)
    }

    func snapChromeProfileToRight(profileDirectory: String, panelWindow: NSWindow?) -> MagnetOutcome {
        let validProfile = profileDirectory.range(of: "\\A(Default|Profile [0-9]+|Guest Profile)\\z", options: .regularExpression) != nil
        guard validProfile else {
            return .manualGuideRequired(appName: "Google Chrome", reason: "不正なプロファイル名")
        }
        let chromePath = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
        if FileManager.default.isExecutableFile(atPath: chromePath) {
            let proc = Process()
            proc.executableURL = URL(fileURLWithPath: chromePath)
            proc.arguments = ["--profile-directory=\(profileDirectory)"]
            try? proc.run()
        }
        return snapToRight(appName: "Google Chrome", panelWindow: panelWindow)
    }

    func openAndSnapSeat(
        _ thread: SeatThread,
        topicRepos: [String],
        topicTitle: String,
        panelWindow: NSWindow?
    ) -> MagnetOutcome {
        if let uuid = ThreadRefValidator.canonicalUUID(thread.threadRef) {
            if thread.provider == .codex, let url = URL(string: "codex://threads/\(uuid)") {
                NSWorkspace.shared.open(url)
                let snap = snapToRight(
                    appName: thread.provider.macAppName,
                    panelWindow: panelWindow,
                    preferredTitleHints: [],
                    activateTarget: false
                )
                if case .snapped = snap {
                    return .chatOpenRequested(appName: "Codex", target: uuid)
                }
                return .chatOpenRequested(appName: "Codex", target: uuid)
            }
            if thread.provider == .claude, let claudeBin = resolveClaudeCLI() {
                let proc = Process()
                proc.executableURL = URL(fileURLWithPath: claudeBin)
                proc.arguments = ["--desktop", "--resume", uuid]
                try? proc.run()
                return .chatOpenRequested(appName: "Claude", target: uuid)
            }
        }

        var hints: [String] = []
        if let h = thread.windowHint, !h.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            hints.append(h)
        }
        if !thread.repoName.isEmpty { hints.append(thread.repoName) }
        hints.append(contentsOf: topicRepos)
        if !topicTitle.isEmpty { hints.append(topicTitle) }

        return snapToRight(
            appName: thread.provider.macAppName,
            panelWindow: panelWindow,
            preferredTitleHints: hints,
            activateTarget: true
        )
    }

    private func resolveClaudeCLI() -> String? {
        let home = FileManager.default.homeDirectoryForCurrentUser.path
        let candidates = [
            "\(home)/.local/bin/claude",
            "/opt/homebrew/bin/claude",
            "/usr/local/bin/claude"
        ]
        return candidates.first { FileManager.default.isExecutableFile(atPath: $0) }
    }

    func snapToRight(
        appName: String,
        panelWindow: NSWindow?,
        preferredTitleHints: [String] = [],
        activateTarget: Bool = true
    ) -> MagnetOutcome {
        let running = NSWorkspace.shared.runningApplications.first { app in
            (app.localizedName?.caseInsensitiveCompare(appName) == .orderedSame) ||
            (app.bundleURL?.deletingPathExtension().lastPathComponent.caseInsensitiveCompare(appName) == .orderedSame)
        }

        guard let targetApp = running else {
            return .appNotRunning(appName: appName)
        }

        if activateTarget {
            targetApp.activate(options: [.activateAllWindows])
        }

        guard AXIsProcessTrusted() else {
            return .manualGuideRequired(appName: appName, reason: "アクセシビリティ権限未許可")
        }

        guard let screen = panelWindow?.screen ?? NSScreen.main else {
            return .manualGuideRequired(appName: appName, reason: "画面取得不可")
        }

        let panelWidth = panelWindow?.frame.width ?? 680
        let axRect = WindowMagnetLayout.computeRightWindowFrame(
            screenFrame: screen.frame,
            visibleFrame: screen.visibleFrame,
            panelWidth: panelWidth
        )

        let appElement = AXUIElementCreateApplication(targetApp.processIdentifier)
        var windowsRef: CFTypeRef?
        let allWindows: [AXUIElement] = (
            AXUIElementCopyAttributeValue(appElement, kAXWindowsAttribute as CFString, &windowsRef) == .success
            ? (windowsRef as? [AXUIElement]) ?? []
            : []
        )

        let hints = preferredTitleHints
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() }
            .filter { !$0.isEmpty }
        var windowElement: AXUIElement?

        if !hints.isEmpty {
            windowElement = allWindows.first { win in
                var titleRef: CFTypeRef?
                guard AXUIElementCopyAttributeValue(win, kAXTitleAttribute as CFString, &titleRef) == .success,
                      let title = (titleRef as? String)?.lowercased() else { return false }
                return hints.contains { title.contains($0) }
            }
            if windowElement == nil {
                // 誤った別ウィンドウを勝手に移動して「スナップ成功」と誤報しない
                return .manualGuideRequired(appName: appName, reason: "一致するウィンドウ未検出（手動で該当チャットを選択）")
            }
        } else {
            var focusedWindowRef: CFTypeRef?
            if AXUIElementCopyAttributeValue(appElement, kAXFocusedWindowAttribute as CFString, &focusedWindowRef) == .success,
               let ref = focusedWindowRef,
               CFGetTypeID(ref) == AXUIElementGetTypeID() {
                windowElement = (ref as! AXUIElement)
            } else {
                windowElement = allWindows.first
            }
        }

        guard let targetWindow = windowElement else {
            return .manualGuideRequired(appName: appName, reason: "対象ウィンドウなし")
        }

        if activateTarget {
            var minRef: CFTypeRef?
            if AXUIElementCopyAttributeValue(targetWindow, kAXMinimizedAttribute as CFString, &minRef) == .success,
               let isMin = minRef as? Bool, isMin {
                AXUIElementSetAttributeValue(targetWindow, kAXMinimizedAttribute as CFString, kCFBooleanFalse)
            }
            AXUIElementPerformAction(targetWindow, kAXRaiseAction as CFString)
        }

        let fullScreenAttr = "AXFullScreen" as CFString
        var fsValue: CFTypeRef?
        if AXUIElementCopyAttributeValue(targetWindow, fullScreenAttr, &fsValue) == .success,
           let isFullScreen = fsValue as? Bool, isFullScreen {
            AXUIElementSetAttributeValue(targetWindow, fullScreenAttr, kCFBooleanFalse)
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.65) {
                var delayedOrigin = axRect.origin
                var delayedSize = axRect.size
                if let pVal = AXValueCreate(.cgPoint, &delayedOrigin),
                   let sVal = AXValueCreate(.cgSize, &delayedSize) {
                    AXUIElementSetAttributeValue(targetWindow, kAXPositionAttribute as CFString, pVal)
                    AXUIElementSetAttributeValue(targetWindow, kAXSizeAttribute as CFString, sVal)
                }
            }
            return .snapped(appName: "\(appName)（フルスクリーン解除）", frame: axRect)
        }

        var origin = axRect.origin
        var size = axRect.size
        if let posValue = AXValueCreate(.cgPoint, &origin),
           let sizeValue = AXValueCreate(.cgSize, &size) {
            AXUIElementSetAttributeValue(targetWindow, kAXPositionAttribute as CFString, posValue)
            AXUIElementSetAttributeValue(targetWindow, kAXSizeAttribute as CFString, sizeValue)
            var actualRef: CFTypeRef?
            var actualPos = CGPoint.zero
            if AXUIElementCopyAttributeValue(targetWindow, kAXPositionAttribute as CFString, &actualRef) == .success,
               let aRef = actualRef,
               CFGetTypeID(aRef) == AXValueGetTypeID(),
               AXValueGetValue(aRef as! AXValue, .cgPoint, &actualPos),
               abs(actualPos.x - axRect.origin.x) > 80 {
                return .manualGuideRequired(appName: appName, reason: "座標未反映(x=\(Int(actualPos.x)))")
            }
            return .snapped(appName: appName, frame: axRect)
        }

        return .manualGuideRequired(appName: appName, reason: "座標設定失敗")
    }
}
