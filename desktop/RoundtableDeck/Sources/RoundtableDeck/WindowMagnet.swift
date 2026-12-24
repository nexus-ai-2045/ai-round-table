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
    case activatedOnly(appName: String, reason: String)
    case appNotRunning(appName: String)

    var statusMessage: String {
        switch self {
        case .snapped(let app, _):
            return "🧲 \(app) を右側タブ領域へスナップ"
        case .activatedOnly(let app, let reason):
            return "\(app) を前面化（\(reason)）"
        case .appNotRunning(let app):
            return "\(app) は未起動です"
        }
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
        let chromePath = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
        if FileManager.default.isExecutableFile(atPath: chromePath) {
            let proc = Process()
            proc.executableURL = URL(fileURLWithPath: chromePath)
            proc.arguments = ["--profile-directory=\(profileDirectory)"]
            try? proc.run()
        }
        return snapToRight(appName: "Google Chrome", panelWindow: panelWindow)
    }

    func snapToRight(appName: String, panelWindow: NSWindow?) -> MagnetOutcome {
        let running = NSWorkspace.shared.runningApplications.first { app in
            (app.localizedName?.caseInsensitiveCompare(appName) == .orderedSame) ||
            (app.bundleURL?.deletingPathExtension().lastPathComponent.caseInsensitiveCompare(appName) == .orderedSame)
        }

        guard let targetApp = running else {
            return .appNotRunning(appName: appName)
        }

        targetApp.activate(options: [.activateAllWindows])

        guard AXIsProcessTrusted() else {
            return .activatedOnly(appName: appName, reason: "アクセシビリティ権限未許可")
        }

        guard let screen = panelWindow?.screen ?? NSScreen.main else {
            return .activatedOnly(appName: appName, reason: "画面取得不可")
        }

        let panelWidth = panelWindow?.frame.width ?? 680
        let axRect = WindowMagnetLayout.computeRightWindowFrame(
            screenFrame: screen.frame,
            visibleFrame: screen.visibleFrame,
            panelWidth: panelWidth
        )

        let appElement = AXUIElementCreateApplication(targetApp.processIdentifier)
        var focusedWindowRef: CFTypeRef?
        let focusResult = AXUIElementCopyAttributeValue(appElement, kAXFocusedWindowAttribute as CFString, &focusedWindowRef)

        var windowElement: AXUIElement?
        if focusResult == .success, let ref = focusedWindowRef {
            windowElement = (ref as! AXUIElement)
        } else {
            var windowsRef: CFTypeRef?
            if AXUIElementCopyAttributeValue(appElement, kAXWindowsAttribute as CFString, &windowsRef) == .success,
               let list = windowsRef as? [AXUIElement],
               let first = list.first {
                windowElement = first
            }
        }

        guard let targetWindow = windowElement else {
            return .activatedOnly(appName: appName, reason: "対象ウィンドウなし")
        }

        var origin = axRect.origin
        var size = axRect.size
        if let posValue = AXValueCreate(.cgPoint, &origin),
           let sizeValue = AXValueCreate(.cgSize, &size) {
            AXUIElementSetAttributeValue(targetWindow, kAXPositionAttribute as CFString, posValue)
            AXUIElementSetAttributeValue(targetWindow, kAXSizeAttribute as CFString, sizeValue)
            return .snapped(appName: appName, frame: axRect)
        }

        return .activatedOnly(appName: appName, reason: "座標設定失敗")
    }
}
