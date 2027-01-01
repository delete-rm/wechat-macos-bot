// WeChatBotConsole — 原生 macOS 客户端。
//
// 后端仍然是本地的 gui/server.py（它负责状态、文件和 bot 进程），
// 但界面完全由 AppKit 绘制，不再加载 WKWebView：
//   1. 找到仓库，必要时拉起 gui/server.py；
//   2. 直接读 JSON API 渲染原生页面；
//   3. 窗口关闭时只停掉自己拉起的那个进程。
//
// 无第三方依赖：Cocoa + Foundation。

import Cocoa
import CryptoKit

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

    /// 重启本地控制台：先结束监听 36061 起的旧进程，再由 App 重新拉起。
    /// 只动控制台，不碰微信和 bot。
    static func restartConsole() {
        for port in 36061...36200 {
            guard let pid = listeningPID(port: port) else { continue }
            kill(pid, SIGTERM)
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.0) {
            relaunchApp()
        }
    }

    private static func listeningPID(port: Int) -> Int32? {
        let task = Process()
        task.executableURL = URL(fileURLWithPath: "/usr/sbin/lsof")
        task.arguments = ["-nP", "-iTCP:\(port)", "-sTCP:LISTEN", "-t"]
        let pipe = Pipe()
        task.standardOutput = pipe
        task.standardError = FileHandle.nullDevice
        try? task.run()
        task.waitUntilExit()
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        let text = String(data: data, encoding: .utf8) ?? ""
        let first = text.split(separator: "\n").first.map(String.init) ?? ""
        return Int32(first.trimmingCharacters(in: .whitespaces))
    }

    private static func relaunchApp() {
        let url = Bundle.main.bundleURL
        let task = Process()
        task.executableURL = URL(fileURLWithPath: "/usr/bin/open")
        task.arguments = [url.path]
        try? task.run()
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) {
            NSApp.terminate(nil)
        }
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

// MARK: - 原生窗口

final class ConsoleWindowController: NSWindowController, NSWindowDelegate {
    private let console = ConsoleView()
    private let server: ConsoleServer
    private var store: Store?

    init(server: ConsoleServer) {
        self.server = server
        let window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1280, height: 840),
            styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
            backing: .buffered,
            defer: false
        )
        window.title = "微信机器人"
        window.titlebarAppearsTransparent = true
        window.titleVisibility = .hidden
        window.isMovableByWindowBackground = true
        window.minSize = NSSize(width: 980, height: 640)
        window.backgroundColor = .black
        super.init(window: window)
        window.delegate = self
        window.contentView = console
        window.center()
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    func present() {
        showWindow(nil)
        NSApp.activate(ignoringOtherApps: true)
        let api = APIClient(base: server.baseURL)
        let store = Store(api: api)
        self.store = store
        console.attach(store: store)
        store.load()
    }

    func reload() {
        store?.load()
        store?.reloadPage()
    }

    func bringToFront() {
        showWindow(nil)
        window?.deminiaturize(nil)
        window?.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    func navigate(to id: String) {
        bringToFront()
        console.show(id)
    }

    func openCommandPalette() {
        bringToFront()
        console.openCommandPalette()
    }

    func sendDailyIntel() {
        let client = store?.api ?? APIClient(base: server.baseURL)
        client.post("/api/lifeos/action", ["action": "send_intel"]) { [weak self] result in
            switch result {
            case .success(let res):
                let msg = str(res["message"])
                self?.console.toast(msg.isEmpty ? "已推送今日情报海报卡片" : msg, true)
                self?.reload()
            case .failure(let error):
                self?.console.toast(error.localizedDescription, false)
            }
        }
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        // 菜单栏常驻模式：点红叉仅隐藏主窗口，可随时从菜单栏或 Dock 唤回。
        sender.orderOut(nil)
        return false
    }
}

// MARK: - 菜单栏常驻副驾

final class MenuBarCopilot: NSObject {
    private let statusItem: NSStatusItem
    var onOpenConsole: (() -> Void)?
    var onOpenLifeOS: (() -> Void)?
    var onSendIntel: (() -> Void)?
    var onReload: (() -> Void)?
    var onQuit: (() -> Void)?

    override init() {
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        super.init()
        if let button = statusItem.button {
            if let image = NSImage(
                systemSymbolName: "bubble.left.and.text.bubble.right.fill",
                accessibilityDescription: "微信机器人"
            ) {
                image.isTemplate = true
                button.image = image
            } else {
                button.title = "微"
            }
            button.toolTip = "微信机器人 · 数字外脑"
        }

        let menu = NSMenu()
        let openItem = NSMenuItem(title: "打开微信机器人控制台", action: #selector(openConsoleTapped), keyEquivalent: "")
        openItem.target = self
        menu.addItem(openItem)

        let lifeosItem = NSMenuItem(title: "进入「数字外脑」面板", action: #selector(openLifeOSTapped), keyEquivalent: "")
        lifeosItem.target = self
        menu.addItem(lifeosItem)

        menu.addItem(.separator())

        let intelItem = NSMenuItem(title: "推送今日情报海报卡片", action: #selector(sendIntelTapped), keyEquivalent: "")
        intelItem.target = self
        menu.addItem(intelItem)

        let reloadItem = NSMenuItem(title: "刷新控制台", action: #selector(reloadTapped), keyEquivalent: "")
        reloadItem.target = self
        menu.addItem(reloadItem)

        menu.addItem(.separator())

        let quitItem = NSMenuItem(title: "退出微信机器人控制台", action: #selector(quitTapped), keyEquivalent: "")
        quitItem.target = self
        menu.addItem(quitItem)

        statusItem.menu = menu
    }

    @objc private func openConsoleTapped() { onOpenConsole?() }
    @objc private func openLifeOSTapped() { onOpenLifeOS?() }
    @objc private func sendIntelTapped() { onSendIntel?() }
    @objc private func reloadTapped() { onReload?() }
    @objc private func quitTapped() { onQuit?() }
}

// MARK: - App

final class AppDelegate: NSObject, NSApplicationDelegate {
    private var controller: ConsoleWindowController?
    private var menuBar: MenuBarWorkbench?
    private let server = ConsoleServer()

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        NSApp.appearance = NSAppearance(named: .darkAqua)
        buildMenu()
        start()
    }

    private func setupMenuBar() {
        menuBar?.teardown()
        guard server.port > 0 else { return }
        let api = APIClient(base: server.baseURL)
        let workbench = MenuBarWorkbench(
            api: api,
            onOpenMain: { [weak self] in
                self?.controller?.bringToFront()
            },
            onNavigate: { [weak self] id in
                self?.controller?.navigate(to: id)
            },
            onCommandPalette: { [weak self] in
                self?.controller?.openCommandPalette()
            },
            onQuit: {
                NSApp.terminate(nil)
            }
        )
        workbench.install()
        menuBar = workbench
    }

    private func start() {
        do {
            try server.resolve()
            setupMenuBar()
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
        false
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !flag {
            controller?.bringToFront()
        }
        return true
    }

    func applicationWillTerminate(_ notification: Notification) {
        menuBar?.teardown()
        server.shutdown()
    }

    private func buildMenu() {
        let main = NSMenu()
        let appItem = NSMenuItem()
        main.addItem(appItem)
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "关于 微信机器人", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        appMenu.addItem(.separator())
        let prefs = NSMenuItem(title: "全部设置…", action: #selector(openSettingsMenu(_:)), keyEquivalent: ",")
        prefs.target = self
        appMenu.addItem(prefs)
        let choose = NSMenuItem(title: "选择仓库文件夹…", action: #selector(chooseRepo(_:)), keyEquivalent: "o")
        choose.target = self
        appMenu.addItem(choose)
        let openWeb = NSMenuItem(title: "打开网页版控制台", action: #selector(openWebConsole(_:)), keyEquivalent: "l")
        openWeb.target = self
        appMenu.addItem(openWeb)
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
        let view = NSMenu(title: "前往")
        let palette = NSMenuItem(title: "全局命令面板", action: #selector(openCommandPaletteMenu(_:)), keyEquivalent: "k")
        palette.keyEquivalentModifierMask = [.command]
        palette.target = self
        view.addItem(palette)
        view.addItem(.separator())
        for (title, key, tag) in [
            ("驾驶舱", "1", 1),
            ("会话现场", "2", 2),
            ("记忆与人物", "3", 3),
            ("群聊工作台", "4", 4),
            ("系统与运维", "5", 5),
        ] {
            let item = NSMenuItem(title: title, action: #selector(switchWorkspaceMenu(_:)), keyEquivalent: key)
            item.keyEquivalentModifierMask = [.command]
            item.tag = tag
            item.target = self
            view.addItem(item)
        }
        let tour = NSMenuItem(title: "新手引导教程", action: #selector(openTourMenu(_:)), keyEquivalent: "/")
        tour.keyEquivalentModifierMask = [.command]
        tour.target = self
        view.addItem(tour)
        view.addItem(.separator())
        let reload = NSMenuItem(title: "刷新数据", action: #selector(reloadPage(_:)), keyEquivalent: "r")
        reload.keyEquivalentModifierMask = [.command]
        reload.target = self
        view.addItem(reload)
        viewItem.submenu = view

        NSApp.mainMenu = main
    }

    @objc private func openCommandPaletteMenu(_ sender: Any?) {
        controller?.openCommandPalette()
    }

    @objc private func openSettingsMenu(_ sender: Any?) {
        controller?.navigate(to: "settings_hub")
    }

    @objc private func openTourMenu(_ sender: Any?) {
        controller?.navigate(to: "tour")
    }

    @objc private func switchWorkspaceMenu(_ sender: NSMenuItem) {
        let map = [1: "home", 2: "chats_hub", 3: "brain_hub", 4: "groups_hub", 5: "system_hub"]
        if let id = map[sender.tag] {
            controller?.navigate(to: id)
        }
    }

    @objc private func reloadPage(_ sender: Any?) {
        controller?.reload()
    }

    @objc private func openWebConsole(_ sender: Any?) {
        guard server.port > 0, let url = URL(string: "http://127.0.0.1:\(server.port)/") else { return }
        NSWorkspace.shared.open(url)
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.run()

