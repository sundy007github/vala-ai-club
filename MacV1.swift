import AppKit
import WebKit

final class ClubApp: NSObject, NSApplicationDelegate, NSWindowDelegate, WKUIDelegate, WKNavigationDelegate {
    let window = NSWindow(
        contentRect: NSRect(x: 0, y: 0, width: 1280, height: 840),
        styleMask: [.titled, .closable, .resizable, .miniaturizable],
        backing: .buffered,
        defer: false
    )
    let browser = WKWebView()
    let service = Process()
    let pipe = Pipe()
    var statusItem: NSStatusItem?
    var activePort: String = "18998"
    var versionTimer: Timer?
    var reallyQuitting = false

    func applicationDidFinishLaunching(_ note: Notification) {
        setupStatusBar()
        setupDistributedNotifications()

        window.title = "vala AI Club · v1.9.4"
        window.minSize = NSSize(width: 960, height: 640)
        window.delegate = self
        if !window.setFrameUsingName("ValaAIClubMainWindow") {
            window.center()
        }
        window.setFrameAutosaveName("ValaAIClubMainWindow")
        browser.uiDelegate = self
        browser.navigationDelegate = self
        window.contentView = browser
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)

        // Launch companion monster if installed in /Applications
        launchMonsterIfInstalled()

        // Check if local 18998 is already running; if so, attach directly, otherwise start embedded backend on 18998
        checkPortAlive("18998") { [weak self] alive in
            DispatchQueue.main.async {
                guard let self = self else { return }
                if alive {
                    self.activePort = "18998"
                    self.loadAppURL()
                } else {
                    self.startEmbeddedBackend()
                }
            }
        }
    }

    private func setupStatusBar() {
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        if let btn = statusItem?.button {
            btn.title = "🍳 Vala"
            btn.toolTip = "vala AI Club（点击打开菜单）"
        }
        let menu = NSMenu()
        let showItem = NSMenuItem(title: "显示 / 隐藏主窗口", action: #selector(toggleMainWindow), keyEquivalent: "")
        showItem.target = self
        menu.addItem(showItem)

        let monsterItem = NSMenuItem(title: "唤出 Vala 小怪兽", action: #selector(menuLaunchMonster), keyEquivalent: "")
        monsterItem.target = self
        menu.addItem(monsterItem)

        let reloadItem = NSMenuItem(title: "刷新页面", action: #selector(reloadPage), keyEquivalent: "r")
        reloadItem.target = self
        menu.addItem(reloadItem)

        menu.addItem(NSMenuItem.separator())
        let quitItem = NSMenuItem(title: "彻底退出 vala AI Club", action: #selector(quitApp), keyEquivalent: "q")
        quitItem.target = self
        menu.addItem(quitItem)
        statusItem?.menu = menu
    }

    private func setupDistributedNotifications() {
        let dnc = DistributedNotificationCenter.default()
        dnc.addObserver(self, selector: #selector(handleToggleNotif), name: NSNotification.Name("com.vala.aiclub.toggleWindow"), object: nil)
        dnc.addObserver(self, selector: #selector(handleShowNotif(_:)), name: NSNotification.Name("com.vala.aiclub.showWindow"), object: nil)
        dnc.addObserver(self, selector: #selector(handleHideNotif), name: NSNotification.Name("com.vala.aiclub.hideWindow"), object: nil)
    }

    @objc private func handleToggleNotif() {
        DispatchQueue.main.async { self.toggleMainWindow() }
    }
    @objc private func handleShowNotif(_ note: Notification) {
        let targetTab = note.object as? String
        DispatchQueue.main.async {
            self.showMainWindow()
            if let tab = targetTab, !tab.isEmpty {
                if tab == "notifications" {
                    self.browser.evaluateJavaScript("if (typeof openNotifModal === 'function') openNotifModal();", completionHandler: nil)
                } else {
                    self.browser.evaluateJavaScript("if (typeof APP !== 'undefined') { APP.nav = '\(tab)'; if (typeof render === 'function') render(); }", completionHandler: nil)
                }
            }
        }
    }
    @objc private func handleHideNotif() {
        DispatchQueue.main.async { self.window.orderOut(nil) }
    }

    @objc func toggleMainWindow() {
        if window.isVisible && !window.isMiniaturized {
            window.orderOut(nil)
        } else {
            showMainWindow()
        }
    }

    func showMainWindow() {
        if window.isMiniaturized { window.deminiaturize(nil) }
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    @objc func reloadPage() {
        browser.reload()
        syncLiveVersion()
    }

    @objc func menuLaunchMonster() {
        launchMonsterIfInstalled()
    }

    private func launchMonsterIfInstalled() {
        let running = NSWorkspace.shared.runningApplications.contains { $0.bundleIdentifier == "com.vala.aiclub.monster" }
        if running { return }
        for path in ["/Applications/Vala 小怪兽.app", (Bundle.main.bundlePath as NSString).deletingLastPathComponent + "/Vala 小怪兽.app"] {
            if FileManager.default.fileExists(atPath: path) {
                NSWorkspace.shared.open(URL(fileURLWithPath: path))
                return
            }
        }
    }

    @objc func quitApp() {
        reallyQuitting = true
        NSApp.terminate(nil)
    }

    private func checkPortAlive(_ port: String, completion: @escaping (Bool) -> Void) {
        guard let url = URL(string: "http://127.0.0.1:\(port)/api/discover") else { completion(false); return }
        var req = URLRequest(url: url)
        req.timeoutInterval = 1.0
        URLSession.shared.dataTask(with: req) { data, resp, err in
            let ok = (err == nil) && ((resp as? HTTPURLResponse)?.statusCode == 200) && (data != nil)
            completion(ok)
        }.resume()
    }

    private func syncWritableRuntime() -> String? {
        guard let resDir = Bundle.main.resourcePath else { return nil }
        let fm = FileManager.default
        let runDir = (NSHomeDirectory() as NSString).appendingPathComponent(".vala-ai-club-run")
        try? fm.createDirectory(atPath: runDir, withIntermediateDirectories: true)
        let bundleVer = (Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String) ?? "2.1.3"
        let verFile = (runDir as NSString).appendingPathComponent(".bundle_ver")
        let curVer = (try? String(contentsOfFile: verFile, encoding: .utf8))?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        let targetPy = (runDir as NSString).appendingPathComponent("vala_desktop_app.py")
        // Copy bundled runtime into ~/.vala-ai-club-run only on first launch or when DMG bundle version increases
        if !fm.fileExists(atPath: targetPy) || bundleVer.compare(curVer, options: .numeric) == .orderedDescending {
            let files = ["vala_desktop_app.py", "vala_miner.py", "llm_adapters.py", "ui.html"]
            for fn in files {
                let src = (resDir as NSString).appendingPathComponent(fn)
                let dst = (runDir as NSString).appendingPathComponent(fn)
                if fm.fileExists(atPath: src) {
                    try? fm.removeItem(atPath: dst)
                    try? fm.copyItem(atPath: src, toPath: dst)
                }
            }
            let srcFrames = (resDir as NSString).appendingPathComponent("chef_frames")
            let dstFrames = (runDir as NSString).appendingPathComponent("chef_frames")
            if fm.fileExists(atPath: srcFrames) && !fm.fileExists(atPath: dstFrames) {
                try? fm.copyItem(atPath: srcFrames, toPath: dstFrames)
            }
            try? bundleVer.write(toFile: verFile, atomically: true, encoding: .utf8)
        }
        return fm.fileExists(atPath: targetPy) ? targetPy : Bundle.main.path(forResource: "vala_desktop_app", ofType: "py")
    }

    private func startEmbeddedBackend() {
        guard let scriptPath = syncWritableRuntime() else {
            browser.loadHTMLString("<body style='background:#0b1a30;color:white;font:20px system-ui;padding:40px'>未找到内置核心脚本 vala_desktop_app.py</body>", baseURL: nil)
            return
        }
        var pyPath = "/usr/bin/python3"
        for cand in ["/opt/homebrew/bin/python3", "/usr/local/bin/python3", "/usr/bin/python3"] {
            if FileManager.default.isExecutableFile(atPath: cand) {
                pyPath = cand
                break
            }
        }
        service.executableURL = URL(fileURLWithPath: pyPath)
        service.arguments = ["-B", scriptPath, "--no-browser", "--port", "18998"]
        service.standardOutput = pipe
        service.standardError = FileHandle.nullDevice

        do {
            try service.run()
            DispatchQueue.global(qos: .userInitiated).async { [weak self] in
                guard let self = self else { return }
                let data = self.pipe.fileHandleForReading.availableData
                let out = String(data: data, encoding: .utf8) ?? ""
                var port = "18998"
                for line in out.split(separator: "\n") {
                    if line.hasPrefix("READY:") {
                        port = String(line.dropFirst(6)).trimmingCharacters(in: .whitespacesAndNewlines)
                        break
                    }
                }
                DispatchQueue.main.async {
                    self.activePort = port
                    self.loadAppURL()
                }
            }
        } catch {
            browser.loadHTMLString("<body style='background:#0b1a30;color:white;font:20px system-ui;padding:40px'>启动失败：\(error.localizedDescription)。请确认本机已安装 Python 3.9+。</body>", baseURL: nil)
        }
    }

    private func loadAppURL() {
        if let url = URL(string: "http://127.0.0.1:\(activePort)/") {
            browser.load(URLRequest(url: url))
        }
        syncLiveVersion()
        versionTimer?.invalidate()
        versionTimer = Timer.scheduledTimer(withTimeInterval: 15.0, repeats: true) { [weak self] _ in
            self?.syncLiveVersion()
        }
    }

    private func syncLiveVersion() {
        guard let url = URL(string: "http://127.0.0.1:\(activePort)/api/discover") else { return }
        var req = URLRequest(url: url)
        req.timeoutInterval = 2.0
        URLSession.shared.dataTask(with: req) { [weak self] data, _, _ in
            guard let self = self, let data = data,
                  let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let ver = obj["version"] as? String, !ver.isEmpty else { return }
            DispatchQueue.main.async {
                self.window.title = "vala AI Club · v\(ver)"
            }
        }.resume()
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        syncLiveVersion()
    }

    // Close button (red X) hides to top-right menu bar tray instead of killing the app!
    func windowShouldClose(_ sender: NSWindow) -> Bool {
        if reallyQuitting { return true }
        sender.orderOut(nil)
        return false
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !flag { showMainWindow() }
        return true
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let p = NSOpenPanel()
        p.allowsMultipleSelection = true
        p.beginSheetModal(for: window) { result in
            completionHandler(result == .OK ? p.urls : nil)
        }
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let a = NSAlert()
        a.messageText = message
        a.addButton(withTitle: "继续")
        a.addButton(withTitle: "取消")
        completionHandler(a.runModal() == .alertFirstButtonReturn)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }
    func applicationWillTerminate(_ note: Notification) {
        if service.isRunning { service.terminate() }
    }
}

let delegate = ClubApp()
let app = NSApplication.shared
app.setActivationPolicy(.regular)
app.delegate = delegate
app.run()
