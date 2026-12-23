import AppKit
import ApplicationServices
import Foundation

enum MagnetOutcome: Equatable, Sendable {
    case snapped(appName: String, frame: CGRect)
    case activatedOnly(appName: String, reason: String)
    case appNotRunning(appName: String)

    var statusMessage: String {
        switch self {
        case .snapped(let app, _):
            return "🧲 \(app) を右側へスナップしました"
        case .activatedOnly(let app, let reason):
            return "\(app) を前面化（\(reason)）"
        case .appNotRunning(let app):
            return "\(app) は未起動です"
        }
    }
}

struct WindowMagnetLayout {
    /// 左パネルのすぐ右隣にターゲットウィンドウを配置する座標（AX座標系：左上原点）を計算する
    static func computeRightWindowFrame(
        screenFrame: CGRect,
        visibleFrame: CGRect,
        panelWidth: CGFloat,
        gap: CGFloat = 6
    ) -> CGRect {
        let targetX = visibleFrame.minX + panelWidth + gap
        let targetWidth = max(400, visibleFrame.maxX - targetX)
        // AppKit (左下原点) -> Accessibility (左上原点) 変換
        let axTopY = screenFrame.maxY - visibleFrame.maxY
        return CGRect(x: targetX, y: axTopY, width: targetWidth, height: visibleFrame.height)
    }

    /// 左パネル自身の AppKit 座標（画面左端・縦長フルハイト）を計算する
    static func computeLeftPanelFrame(
        visibleFrame: CGRect,
        panelWidth: CGFloat = 328
    ) -> CGRect {
        CGRect(
            x: visibleFrame.minX,
            y: visibleFrame.minY,
            width: min(panelWidth, visibleFrame.width * 0.4),
            height: visibleFrame.height
        )
    }
}

@MainActor
final class WindowMagnetController {
    func dockLeft(window: NSWindow, width: CGFloat = 328) {
        guard let screen = window.screen ?? NSScreen.main else { return }
        let frame = WindowMagnetLayout.computeLeftPanelFrame(
            visibleFrame: screen.visibleFrame,
            panelWidth: width
        )
        window.setFrame(frame, display: true, animate: true)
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

        let panelWidth = panelWindow?.frame.width ?? 328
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
