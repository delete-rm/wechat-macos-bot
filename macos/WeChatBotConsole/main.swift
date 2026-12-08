// WeChatBotConsole — native macOS shell for the local web console.
//
// The web console already owns all the state and the API. This app only:
//   1. finds a free port and starts `gui/server.py` if it is not running;
//   2. shows it in a WKWebView with native window chrome;
//   3. keeps the server alive while the window is open, and tears it down
//      only when the app launched it itself.
//
// Deliberately no third-party dependencies: one Swift file + one Info.plist.

import Cocoa
import CryptoKit
import WebKit

// MARK: - Repository discovery

enum Repo {
    /// Set when the user picks the repository through NSOpenPanel. Choosing
    /// the folder is also what grants TCC read access under ~/Documents.
    static var override: URL?

    private static let bookmarkKey = "wxbot.repoBookmark"
    /// Plain path of the last repo we successfully used. The security-scoped
    /// bookmark only exists after the user picks the folder by hand, so an app
    /// installed into /Applications would otherwise have nothing to go on.
    private static let pathKey = "wxbot.repoPath"

    /// Persist the user's choice as a security-scoped bookmark. Without this,
    /// every relaunch under ~/Documents would ask for the folder again.
    static func remember(_ url: URL) {
        override = url
        UserDefaults.standard.set(url.path, forKey: pathKey)
        do {
            let data = try url.bookmarkData(
                options: .withSecurityScope,
                includingResourceValuesForKeys: nil,
                relativeTo: nil
            )
            UserDefaults.standard.set(data, forKey: bookmarkKey)
        } catch {
            UserDefaults.standard.removeObject(forKey: bookmarkKey)
        }
    }

    private static func restore() -> URL? {
        guard let data = UserDefaults.standard.data(forKey: bookmarkKey) else { return nil }
        var stale = false
        guard let url = try? URL(
            resolvingBookmarkData: data,
            options: .withSecurityScope,
            relativeTo: nil,
            bookmarkDataIsStale: &stale
        ) else { return nil }
        _ = url.startAccessingSecurityScopedResource()
        return url
    }

    /// The .app lives at <repo>/macos/WeChatBotConsole.app/Contents/MacOS/…
    /// Search both the bundle path and the app's parent chain so a copied app
    /// still works when it is dropped back into the repo.
    static func root() -> URL? {
        if override == nil { override = restore() }
        if let override, let hit = findRoot(from: override) {
            UserDefaults.standard.set(hit.path, forKey: pathKey)
            return hit
        }
        // An app copied to /Applications has no repo above it. Start from the
        // path we used last time, then from the usual project locations.
        if let remembered = UserDefaults.standard.string(forKey: pathKey), !remembered.isEmpty,
           let hit = findRoot(from: URL(fileURLWithPath: remembered)) {
            return hit
        }
        var candidates: [URL] = []
        if let env = ProcessInfo.processInfo.environment["WXBOT_ROOT"], !env.isEmpty {
            candidates.append(URL(fileURLWithPath: env))
        }
        if let resource = Bundle.main.resourceURL?
            .appendingPathComponent("repo-path.txt"),
           let text = try? String(contentsOf: resource, encoding: .utf8) {
            let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
            if !trimmed.isEmpty { candidates.append(URL(fileURLWithPath: trimmed)) }
        }
        let bundle = Bundle.main.bundleURL
        var cursor = bundle
        for _ in 0..<6 {
            candidates.append(cursor)
            cursor.deleteLastPathComponent()
        }
        candidates.append(FileManager.default.homeDirectoryForCurrentUser)
        for base in candidates {
            if let hit = findRoot(from: base) {
                UserDefaults.standard.set(hit.path, forKey: pathKey)
                return hit
            }
        }
        if let hit = scanForRepo() {
            UserDefaults.standard.set(hit.path, forKey: pathKey)
            return hit
        }
        return nil
    }

    /// Last resort for a freshly installed app: look a few levels deep in the
    /// folders people actually keep code in, instead of asking them to pick the
    /// folder again on first launch.
    private static func scanForRepo() -> URL? {
        let home = FileManager.default.homeDirectoryForCurrentUser
        let names = ["Documents", "Desktop", "Developer", "Code", "code", "Projects", "repos", "src"]
        var queue: [(URL, Int)] = names
            .map { home.appendingPathComponent($0) }
            .filter { FileManager.default.fileExists(atPath: $0.path) }
            .map { ($0, 0) }
        let skip: Set<String> = [".git", "node_modules", "Library", "Applications", "state",
                                 "backups", ".venv", "venv", "__pycache__", ".Trash"]
        let keys: Set<URLResourceKey> = [.isDirectoryKey, .isSymbolicLinkKey]
        while !queue.isEmpty {
            let (dir, depth) = queue.removeFirst()
            if depth > 4 { continue }
            if let hit = findRoot(from: dir), hit.path == dir.path { return hit }
            guard let children = try? FileManager.default.contentsOfDirectory(
                at: dir,
                includingPropertiesForKeys: Array(keys),
                options: [.skipsHiddenFiles]
            ) else { continue }
            for child in children {
                let name = child.lastPathComponent
                if skip.contains(name) { continue }
                guard let values = try? child.resourceValues(forKeys: keys),
                      values.isDirectory == true, values.isSymbolicLink != true else { continue }
                queue.append((child, depth + 1))
            }
        }
        return nil
    }

    private static func findRoot(from base: URL) -> URL? {
        var dir = base
        for _ in 0..<6 {
            let server = dir.appendingPathComponent("gui/server.py")
            let bot = dir.appendingPathComponent("bot.py")
            if FileManager.default.fileExists(atPath: server.path),
               FileManager.default.fileExists(atPath: bot.path) {
                return dir
            }
            dir.deleteLastPathComponent()
        }
        return nil
    }

    /// Prefer the project venv: it is what install.sh populated and it has
    /// Pillow/frida that the system python may lack.
    static func python(in root: URL) -> String {
        let venv = root.appendingPathComponent(".venv/bin/python")
        if FileManager.default.isExecutableFile(atPath: venv.path) {
            return venv.path
        }
        for candidate in ["/opt/homebrew/bin/python3", "/usr/local/bin/python3", "/usr/bin/python3"] {
            if FileManager.default.isExecutableFile(atPath: candidate) {
                return candidate
            }
        }
        return "/usr/bin/python3"
    }
}

// MARK: - Server supervision

/// What a listening console says about itself.
struct ConsoleInfo {
    let port: Int
    let root: String
    let version: String
    let build: String
    /// The console runs the exact code that is on disk right now.
    let fresh: Bool
}

final class ConsoleServer {
    private(set) var port: Int = 0
    private var process: Process?
    private var launchedByUs = false
    private var logHandle: FileHandle?
    /// How many stale consoles we skipped, so the window can say so instead of
    /// silently showing an old page.
    private(set) var skippedStale: Int = 0

    var baseURL: URL { URL(string: "http://127.0.0.1:\(port)/")! }

    /// Reuse an already-running console, but only a current one.
    ///
    /// Several consoles can survive on this machine after code changes. Picking
    /// the first open port would show the oldest UI, which is exactly the
    /// "it looks broken / shows v—" symptom. Ask each one who it is, prefer the
    /// repo we launched from, then prefer code that is not older than disk.
    func resolve() throws {
        let wantRoot = Repo.root()?.path
        let consoles = Self.discoverConsoles()
        let mine = consoles.filter { info in
            guard let wantRoot, !info.root.isEmpty else { return false }
            return info.root == wantRoot
        }
        let pool = mine.isEmpty ? consoles : mine
        let fresh = pool.filter(\.fresh).sorted { $0.port < $1.port }
        if let best = fresh.first {
            port = best.port
            return
        }
        skippedStale = pool.count
        guard let root = Repo.root() else {
            throw ConsoleError.noRepo
        }
        port = Self.freePort(startingAt: 36061)
        try launch(root: root)
        if !Self.waitUntilReady(port: port, timeout: 12) {
            shutdown()
            throw ConsoleError.folderBlocked
        }
    }

    /// Every console currently listening in the range these servers use.
    private static func discoverConsoles() -> [ConsoleInfo] {
        var found: [ConsoleInfo] = []
        for port in 36061...36200 {
            if let info = identity(port: port) { found.append(info) }
        }
        return found
    }

    /// Ask a port to describe itself. `/api/state` carries the runtime block on
    /// current builds; older consoles answer but without identity, and those
    /// are treated as stale on purpose.
    private static func identity(port: Int) -> ConsoleInfo? {
        guard let url = URL(string: "http://127.0.0.1:\(port)/api/state") else { return nil }
        var request = URLRequest(url: url)
        request.timeoutInterval = 0.6
        let sem = DispatchSemaphore(value: 0)
        var payload: [String: Any]?
        URLSession.shared.dataTask(with: request) { data, response, _ in
            defer { sem.signal() }
            guard let http = response as? HTTPURLResponse, http.statusCode == 200,
                  let data, let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any]
            else { return }
            payload = object
        }.resume()
        _ = sem.wait(timeout: .now() + 1.0)
        guard let payload else { return nil }
        let runtime = payload["runtime"] as? [String: Any] ?? [:]
        let root = runtime["root"] as? String ?? ""
        let version = runtime["version"] as? String ?? ""
        let build = runtime["build"] as? String ?? ""
        // A console too old to report its build cannot prove it is current.
        let fresh = !build.isEmpty && build == Self.expectedBuild(root: root)
        return ConsoleInfo(port: port, root: root, version: version, build: build, fresh: fresh)
    }

    /// 与 gui/server.py 的 build_fingerprint() 完全一致：同一组文件、
    /// 同样的分隔符、同样的前 16 位十六进制。
    private static func expectedBuild(root: String) -> String {
        var hasher = SHA256()
        for relative in ["gui/server.py", "gui/app.css", "gui/shell.js", "gui/index.html"] {
            let path = (root as NSString).appendingPathComponent(relative)
            guard let data = FileManager.default.contents(atPath: path) else { return "" }
            hasher.update(data: data)
            hasher.update(data: Data([0]))
        }
        let hex = hasher.finalize().map { String(format: "%02x", $0) }.joined()
        return String(hex.prefix(16))
    }

    private static func probe(port: Int, timeout: TimeInterval = 0.35) -> Bool {
        // A console from an older checkout answers /api/state but has no
        // /app.css. Reusing it would show the legacy page with a broken
        // stylesheet, so treat "state ok but asset missing" as not reusable.
        guard let cssURL = URL(string: "http://127.0.0.1:\(port)/app.css") else {
            return false
        }
        // /app.css is registered before /api/state, so checking it alone is
        // enough and avoids making the server build a full health probe just
        // to decide whether the app can reuse the port.
        // timeouts inside a sweep must be short, not the single-port default.
        return httpOK(cssURL, timeout: timeout)
    }

    private static func httpOK(_ url: URL, timeout: TimeInterval = 1.2) -> Bool {
        var request = URLRequest(url: url)
        request.timeoutInterval = timeout
        let sem = DispatchSemaphore(value: 0)
        var ok = false
        URLSession.shared.dataTask(with: request) { _, response, _ in
            if let http = response as? HTTPURLResponse, http.statusCode == 200 { ok = true }
            sem.signal()
        }.resume()
        _ = sem.wait(timeout: .now() + timeout + 0.3)
        return ok
    }

    private static func freePort(startingAt base: Int) -> Int {
        for port in base..<(base + 40) {
            let fd = socket(AF_INET, SOCK_STREAM, 0)
            guard fd >= 0 else { continue }
            defer { close(fd) }
            var addr = sockaddr_in()
            addr.sin_family = sa_family_t(AF_INET)
            addr.sin_port = in_port_t(UInt16(port).bigEndian)
            addr.sin_addr.s_addr = inet_addr("127.0.0.1")
            let bound = withUnsafePointer(to: &addr) {
                $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                    bind(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size))
                }
            }
            if bound == 0 { return port }
        }
        return base + 41
    }

    private func launch(root: URL) throws {
        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: Repo.python(in: root))
        // Absolute script path + "/" as cwd: starting inside ~/Documents makes
        // the GUI-launched child block on the protected folder (and may wait
        // on a TCC prompt that never appears behind the window).
        proc.arguments = [root.appendingPathComponent("gui/server.py").path]
        proc.currentDirectoryURL = URL(fileURLWithPath: "/")
        var env = ProcessInfo.processInfo.environment
        env["WXBOT_GUI_PORT"] = String(port)
        env["WXBOT_GUI_HOST"] = "127.0.0.1"
        // A child launched from a GUI app inherits the app's sandbox/seatbelt
        // profile. Without these, Python blocks in getcwd() on the repo folder
        // and never reaches the listen() call.
        for key in ["APP_SANDBOX_CONTAINER_ID", "SANDBOX_PROFILE", "XPC_SERVICE_NAME"] {
            env.removeValue(forKey: key)
        }
        env["HOME"] = NSHomeDirectory()
        proc.environment = env

        let logURL = URL(fileURLWithPath: NSTemporaryDirectory())
            .appendingPathComponent("wxbot-console-\(port).log")
        FileManager.default.createFile(atPath: logURL.path, contents: nil)
        let handle = try FileHandle(forWritingTo: logURL)
        proc.standardOutput = handle
        proc.standardError = handle
        try proc.run()
        process = proc
        launchedByUs = true
        logHandle = handle
    }

    private static func waitUntilReady(port: Int, timeout: TimeInterval) -> Bool {
        let deadline = Date().addingTimeInterval(timeout)
        while Date() < deadline {
            if probe(port: port, timeout: 1.0) { return true }
            Thread.sleep(forTimeInterval: 0.25)
        }
        return false
    }

    func shutdown() {
        guard launchedByUs, let proc = process, proc.isRunning else { return }
        proc.terminate()
        // Give uvicorn/HTTPServer a moment to release the port, then force.
        DispatchQueue.global().asyncAfter(deadline: .now() + 1.2) {
            if proc.isRunning { kill(proc.processIdentifier, SIGKILL) }
        }
    }
}

enum ConsoleError: LocalizedError {
    case noRepo
    case folderBlocked

    var errorDescription: String? {
        switch self {
        case .noRepo:
            return "找不到 wechat-macos-bot 仓库。请把 App 放在仓库的 macos/ 目录下，或设置 WXBOT_ROOT。"
        case .folderBlocked:
            return "服务没有启动起来。仓库可能位于「文稿/桌面/下载」，而 macOS 还没授权这个 App 访问。点「选择仓库文件夹」重新授权后再试。"
        }
    }
}

// MARK: - Window controller

/// 透明的拖动条：吃掉标题栏上的按下/拖动事件并把窗口挪走。
final class DragStripView: NSView {
    override var mouseDownCanMoveWindow: Bool { true }

    override func mouseDown(with event: NSEvent) {
        // 双击标题栏按系统习惯缩放/最大化。
        if event.clickCount == 2 {
            window?.zoom(nil)
            return
        }
        window?.performDrag(with: event)
    }
}

final class ConsoleWindowController: NSWindowController, NSWindowDelegate, WKNavigationDelegate {
    private let webView: WKWebView
    private let server: ConsoleServer
    private let statusLabel = NSTextField(labelWithString: "正在启动本地服务…")
    /// 网页铺满整窗后，标题栏那条的鼠标事件归网页所有，系统不再当它是拖动区。
    /// 这里盖一层只吃拖动的透明视图，把拖动能力还回来。
    private let dragStrip = DragStripView()

    init(server: ConsoleServer) {
        self.server = server
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .default()
        config.preferences.setValue(true, forKey: "developerExtrasEnabled")
        // env(titlebar-area-height) 在 WKWebView 里拿不到值（实测为 0），
        // 所以由原生侧把红绿灯那条的高度告诉页面，页面据此让出空间。
        config.userContentController.addUserScript(
            WKUserScript(
                source: "window.__wxbotTitlebar = function (h) {"
                    + "document.documentElement.style.setProperty('--titlebar-h', h + 'px');};",
                injectionTime: .atDocumentEnd,
                forMainFrameOnly: true
            )
        )
        webView = WKWebView(frame: .zero, configuration: config)

        let window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1240, height: 820),
            // 网页要铺到标题栏下面，否则标题栏那条只能是系统灰或直接透出桌面，
            // 和页面的深色背景拼成一条很显眼的色带。页面用
            // env(titlebar-area-*) 自己给红绿灯让位。
            styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
            backing: .buffered,
            defer: false
        )
        window.title = "微信机器人"
        window.titlebarAppearsTransparent = true
        window.titleVisibility = .hidden
        // 网页铺满整窗后系统不再把顶部当标题栏，允许用背景拖动补回来。
        window.isMovableByWindowBackground = true
        window.minSize = NSSize(width: 900, height: 620)
        window.backgroundColor = .clear
        window.isOpaque = false

        super.init(window: window)
        window.delegate = self
        webView.navigationDelegate = self
        webView.allowsMagnification = true
        // 页面自己画背景并铺满整窗（含标题栏）；WebKit 的默认白底必须关掉，
        // 否则加载瞬间和圆角边缘会闪出一条白边。
        webView.setValue(false, forKey: "drawsBackground")
        if #available(macOS 12.0, *) {
            // 仅 macOS：让 env(titlebar-area-*) 反映真实红绿灯宽度。
            webView.underPageBackgroundColor = .clear
        }

        let container = NSView()
        container.translatesAutoresizingMaskIntoConstraints = false
        webView.translatesAutoresizingMaskIntoConstraints = false
        statusLabel.translatesAutoresizingMaskIntoConstraints = false
        statusLabel.font = .systemFont(ofSize: 13, weight: .medium)
        statusLabel.textColor = .secondaryLabelColor
        statusLabel.alignment = .center

        container.addSubview(webView)
        container.addSubview(statusLabel)
        dragStrip.translatesAutoresizingMaskIntoConstraints = false
        dragStrip.wantsLayer = true
        // 必须最后置顶，否则会压在铺满整窗的 webView 下面，一个事件都收不到。
        container.addSubview(dragStrip, positioned: .above, relativeTo: webView)
        container.addSubview(statusLabel, positioned: .above, relativeTo: dragStrip)
        NSLayoutConstraint.activate([
            webView.leadingAnchor.constraint(equalTo: container.leadingAnchor),
            webView.trailingAnchor.constraint(equalTo: container.trailingAnchor),
            webView.topAnchor.constraint(equalTo: container.topAnchor),
            webView.bottomAnchor.constraint(equalTo: container.bottomAnchor),
            statusLabel.centerXAnchor.constraint(equalTo: container.centerXAnchor),
            statusLabel.centerYAnchor.constraint(equalTo: container.centerYAnchor),
            // 只盖标题栏高度，左侧让出红绿灯，右侧留到窗口边缘。
            dragStrip.topAnchor.constraint(equalTo: container.topAnchor),
            dragStrip.trailingAnchor.constraint(equalTo: container.trailingAnchor),
            dragStrip.leadingAnchor.constraint(equalTo: container.leadingAnchor, constant: 88),
            dragStrip.heightAnchor.constraint(equalToConstant: 28),
        ])
        window.contentView = container
        window.center()
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    func present() {
        showWindow(nil)
        NSApp.activate(ignoringOtherApps: true)
        load()
    }

    private func load() {
        statusLabel.isHidden = false
        if server.skippedStale > 0 {
            statusLabel.stringValue = "已跳过 \(server.skippedStale) 个旧控制台进程，正在用最新代码启动…"
        }
        webView.load(URLRequest(url: server.baseURL))
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        statusLabel.isHidden = true
        applyTitlebarInset()
    }

    /// 全屏时系统把标题栏收起来，inset 归零，页面内容才能重新顶到顶部。
    func windowDidEnterFullScreen(_ notification: Notification) { applyTitlebarInset() }
    func windowDidExitFullScreen(_ notification: Notification) { applyTitlebarInset() }
    func windowDidResize(_ notification: Notification) { applyTitlebarInset() }

    private func applyTitlebarInset() {
        guard let window else { return }
        // .fullSizeContentView 让 contentLayoutRect 等于整窗高，差值恒为 0，
        // 所以要直接量标题栏视图本身：红绿灯按钮的父视图就是标题栏。
        var inset: CGFloat = 0
        if !window.styleMask.contains(.fullScreen),
           let close = window.standardWindowButton(.closeButton),
           let titlebar = close.superview {
            inset = titlebar.frame.height
        }
        webView.evaluateJavaScript("window.__wxbotTitlebar && window.__wxbotTitlebar(\(inset));")
        NSLog("titlebar inset = %@", String(describing: inset))
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        statusLabel.isHidden = false
        statusLabel.stringValue = "加载失败：\(error.localizedDescription)"
    }

    func reload() {
        webView.reload()
    }

    /// WKWebView page zoom is per-origin and persists, so this also doubles
    /// as the accessibility preference for users on smaller screens.
    func zoom(by delta: CGFloat) {
        let next = min(2.2, max(0.6, webView.pageZoom + delta))
        webView.pageZoom = next
    }

    func zoomReset() {
        webView.pageZoom = 1
    }

    func windowWillClose(_ notification: Notification) {
        server.shutdown()
        NSApp.terminate(nil)
    }
}

// MARK: - App

final class AppDelegate: NSObject, NSApplicationDelegate {
    private var controller: ConsoleWindowController?
    private let server = ConsoleServer()

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        buildMenu()
        start()
    }

    private func start() {
        do {
            try server.resolve()
            controller = ConsoleWindowController(server: server)
            controller?.present()
        } catch {
            let alert = NSAlert()
            alert.messageText = "无法启动控制台"
            alert.informativeText = error.localizedDescription
            alert.alertStyle = .critical
            alert.addButton(withTitle: "选择仓库文件夹")
            alert.addButton(withTitle: "退出")
            if alert.runModal() == .alertFirstButtonReturn {
                pickRepo()
            } else {
                NSApp.terminate(nil)
            }
        }
    }

    private func pickRepo() {
        let panel = NSOpenPanel()
        panel.title = "选择 wechat-macos-bot 仓库"
        panel.message = "选中包含 bot.py 和 gui/ 的那一层文件夹。"
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.allowsMultipleSelection = false
        panel.directoryURL = Repo.root() ?? FileManager.default.homeDirectoryForCurrentUser
        guard panel.runModal() == .OK, let url = panel.url else {
            NSApp.terminate(nil)
            return
        }
        Repo.remember(url)
        start()
    }

    @objc private func chooseRepo(_ sender: Any?) {
        pickRepo()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        true
    }

    private func buildMenu() {
        let main = NSMenu()
        let appItem = NSMenuItem()
        main.addItem(appItem)
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "关于 微信机器人", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        appMenu.addItem(.separator())
        let choose = NSMenuItem(title: "选择仓库文件夹…", action: #selector(chooseRepo(_:)), keyEquivalent: "o")
        choose.target = self
        appMenu.addItem(choose)
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "隐藏", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "退出", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appItem.submenu = appMenu

        let editItem = NSMenuItem()
        main.addItem(editItem)
        let edit = NSMenu(title: "编辑")
        edit.addItem(withTitle: "撤销", action: Selector(("undo:")), keyEquivalent: "z")
        edit.addItem(withTitle: "重做", action: Selector(("redo:")), keyEquivalent: "Z")
        edit.addItem(.separator())
        edit.addItem(withTitle: "剪切", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        edit.addItem(withTitle: "复制", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "粘贴", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        edit.addItem(withTitle: "全选", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editItem.submenu = edit

        let viewItem = NSMenuItem()
        main.addItem(viewItem)
        let view = NSMenu(title: "显示")
        let reload = NSMenuItem(title: "重新载入", action: #selector(reloadPage(_:)), keyEquivalent: "r")
        reload.keyEquivalentModifierMask = [.command]
        reload.target = self
        view.addItem(reload)
        view.addItem(.separator())
        let zoomIn = NSMenuItem(title: "放大", action: #selector(zoomIn(_:)), keyEquivalent: "+")
        zoomIn.target = self
        let zoomOut = NSMenuItem(title: "缩小", action: #selector(zoomOut(_:)), keyEquivalent: "-")
        zoomOut.target = self
        let zoomReset = NSMenuItem(title: "实际大小", action: #selector(zoomReset(_:)), keyEquivalent: "0")
        zoomReset.target = self
        view.addItem(zoomIn)
        view.addItem(zoomOut)
        view.addItem(zoomReset)
        viewItem.submenu = view

        NSApp.mainMenu = main
    }

    @objc private func reloadPage(_ sender: Any?) {
        controller?.reload()
    }

    @objc private func zoomIn(_ sender: Any?) {
        controller?.zoom(by: 0.1)
    }

    @objc private func zoomOut(_ sender: Any?) {
        controller?.zoom(by: -0.1)
    }

    @objc private func zoomReset(_ sender: Any?) {
        controller?.zoomReset()
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.run()
