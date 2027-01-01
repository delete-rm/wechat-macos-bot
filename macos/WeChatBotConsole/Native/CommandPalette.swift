// ⌘K 全局命令面板：Spotlight / Raycast 风格快捷操作、页面跳转与配置项直达。

import AppKit

struct CommandEntry {
    let id: String
    let title: String
    let subtitle: String
    let category: String   // "快捷操作" | "工作区" | "工具" | "设置项"
    let symbol: String
    let keywords: String
    let run: () -> Void
}

final class KeyablePanel: NSPanel {
    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { false }
}

final class CommandPaletteController: NSObject, NSTextFieldDelegate {
    static let shared = CommandPaletteController()

    private let panelSize = NSSize(width: 560, height: 420)
    private let maxVisibleRows = 18

    private var panel: KeyablePanel?
    private var effectView: NSVisualEffectView?
    private var tintOverlay: NSView?
    private var searchField: NSTextField?
    private var scrollView: NSScrollView?
    private var documentView: FlippedView?
    private var rowsStack: FillStack?
    private var footerCountLabel: NSTextField?

    private var allEntries: [CommandEntry] = []
    private var filteredEntries: [CommandEntry] = []
    private var rowViews: [CommandPaletteRowView] = []
    private var selectedIndex: Int = 0
    private var resignObserver: NSObjectProtocol?

    private override init() {
        super.init()
    }

    deinit {
        if let observer = resignObserver {
            NotificationCenter.default.removeObserver(observer)
        }
    }

    func toggle(
        relativeTo window: NSWindow?,
        store: Store,
        onNavigate: @escaping (String) -> Void,
        onOpenSettingsFilter: @escaping (String) -> Void,
        onToast: @escaping (String, Bool) -> Void,
        onReload: @escaping () -> Void
    ) {
        if let existing = panel, existing.isVisible {
            close()
            return
        }

        ensurePanel()
        allEntries = buildEntries(
            store: store,
            onNavigate: onNavigate,
            onOpenSettingsFilter: onOpenSettingsFilter,
            onToast: onToast,
            onReload: onReload
        )

        searchField?.stringValue = ""
        applyFilter("")
        positionPanel(relativeTo: window)
        applyPanelColors()

        guard let panel else { return }
        NSApp.activate(ignoringOtherApps: true)
        panel.makeKeyAndOrderFront(nil)
        if let searchField {
            panel.makeFirstResponder(searchField)
        }
    }

    func close() {
        panel?.orderOut(nil)
    }

    // MARK: - 面板构建

    private func ensurePanel() {
        guard panel == nil else { return }

        let p = KeyablePanel(
            contentRect: NSRect(origin: .zero, size: panelSize),
            styleMask: [.borderless, .nonactivatingPanel],
            backing: .buffered,
            defer: false
        )
        p.isFloatingPanel = true
        p.level = .floating
        p.isOpaque = false
        p.backgroundColor = .clear
        p.hasShadow = true
        p.isMovableByWindowBackground = false
        p.hidesOnDeactivate = true
        p.collectionBehavior = [.moveToActiveSpace, .fullScreenAuxiliary]

        let backdrop = NSVisualEffectView(frame: NSRect(origin: .zero, size: panelSize))
        backdrop.material = .hudWindow
        backdrop.blendingMode = .behindWindow
        backdrop.state = .active
        backdrop.wantsLayer = true
        backdrop.layer?.cornerRadius = 16
        backdrop.layer?.masksToBounds = true
        backdrop.layer?.borderWidth = 1

        let overlay = NSView()
        overlay.wantsLayer = true
        overlay.translatesAutoresizingMaskIntoConstraints = false
        backdrop.addSubview(overlay)

        // 顶部搜索区
        let searchIcon = NSImageView()
        if let img = NSImage(systemSymbolName: "magnifyingglass", accessibilityDescription: "搜索") {
            let cfg = NSImage.SymbolConfiguration(pointSize: 15, weight: .medium)
            searchIcon.image = img.withSymbolConfiguration(cfg) ?? img
        }
        searchIcon.contentTintColor = Theme.color("faint")
        searchIcon.translatesAutoresizingMaskIntoConstraints = false
        NSLayoutConstraint.activate([
            searchIcon.widthAnchor.constraint(equalToConstant: 18),
            searchIcon.heightAnchor.constraint(equalToConstant: 18),
        ])

        let field = NSTextField()
        field.isBordered = false
        field.isBezeled = false
        field.drawsBackground = false
        field.focusRingType = .none
        field.font = Theme.font(15, .regular)
        field.textColor = Theme.color("ink")
        field.placeholderString = "搜索页面、配置项或快捷操作…（↑↓选择 · ↩执行 · Esc关闭）"
        field.delegate = self
        field.lineBreakMode = .byTruncatingTail
        field.usesSingleLineMode = true
        field.translatesAutoresizingMaskIntoConstraints = false

        let escPill = Pill(text: "Esc", tint: Theme.color("faint"))
        escPill.setContentHuggingPriority(.required, for: .horizontal)

        let topBar = NSStackView(views: [searchIcon, field, escPill])
        topBar.orientation = .horizontal
        topBar.alignment = .centerY
        topBar.spacing = 10
        topBar.translatesAutoresizingMaskIntoConstraints = false

        let topDivider = NSBox()
        topDivider.boxType = .separator
        topDivider.translatesAutoresizingMaskIntoConstraints = false

        // 中部结果列表
        let scroll = NSScrollView()
        scroll.drawsBackground = false
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        scroll.scrollerStyle = .overlay
        scroll.verticalScrollElasticity = .automatic
        scroll.translatesAutoresizingMaskIntoConstraints = false

        let doc = FlippedView()
        let stack = FillStack()
        stack.orientation = .vertical
        stack.alignment = .width
        stack.distribution = .fill
        stack.spacing = 3
        stack.insetLeft = 8
        stack.insetRight = 8
        stack.edgeInsets = NSEdgeInsets(top: 6, left: 8, bottom: 8, right: 8)
        stack.translatesAutoresizingMaskIntoConstraints = true
        doc.addSubview(stack)
        scroll.documentView = doc

        // 底部提示栏
        let bottomDivider = NSBox()
        bottomDivider.boxType = .separator
        bottomDivider.translatesAutoresizingMaskIntoConstraints = false

        let countLabel = NSTextField(labelWithString: "")
        countLabel.font = Theme.font(11)
        countLabel.textColor = Theme.color("faint")

        let hintLabel = NSTextField(labelWithString: "↑↓ 移动  ·  ↩ 执行  ·  Esc 关闭")
        hintLabel.font = Theme.font(11)
        hintLabel.textColor = Theme.color("faint")
        hintLabel.alignment = .right

        let spacer = NSView()
        spacer.setContentHuggingPriority(.defaultLow, for: .horizontal)

        let footer = NSStackView(views: [countLabel, spacer, hintLabel])
        footer.orientation = .horizontal
        footer.alignment = .centerY
        footer.spacing = 8
        footer.translatesAutoresizingMaskIntoConstraints = false

        backdrop.addSubview(topBar)
        backdrop.addSubview(topDivider)
        backdrop.addSubview(scroll)
        backdrop.addSubview(bottomDivider)
        backdrop.addSubview(footer)

        NSLayoutConstraint.activate([
            overlay.leadingAnchor.constraint(equalTo: backdrop.leadingAnchor),
            overlay.trailingAnchor.constraint(equalTo: backdrop.trailingAnchor),
            overlay.topAnchor.constraint(equalTo: backdrop.topAnchor),
            overlay.bottomAnchor.constraint(equalTo: backdrop.bottomAnchor),

            topBar.leadingAnchor.constraint(equalTo: backdrop.leadingAnchor, constant: 16),
            topBar.trailingAnchor.constraint(equalTo: backdrop.trailingAnchor, constant: -14),
            topBar.topAnchor.constraint(equalTo: backdrop.topAnchor, constant: 13),
            topBar.heightAnchor.constraint(equalToConstant: 28),

            topDivider.leadingAnchor.constraint(equalTo: backdrop.leadingAnchor),
            topDivider.trailingAnchor.constraint(equalTo: backdrop.trailingAnchor),
            topDivider.topAnchor.constraint(equalTo: topBar.bottomAnchor, constant: 11),
            topDivider.heightAnchor.constraint(equalToConstant: 1),

            scroll.leadingAnchor.constraint(equalTo: backdrop.leadingAnchor),
            scroll.trailingAnchor.constraint(equalTo: backdrop.trailingAnchor),
            scroll.topAnchor.constraint(equalTo: topDivider.bottomAnchor),
            scroll.bottomAnchor.constraint(equalTo: bottomDivider.topAnchor),

            bottomDivider.leadingAnchor.constraint(equalTo: backdrop.leadingAnchor),
            bottomDivider.trailingAnchor.constraint(equalTo: backdrop.trailingAnchor),
            bottomDivider.bottomAnchor.constraint(equalTo: footer.topAnchor, constant: -6),
            bottomDivider.heightAnchor.constraint(equalToConstant: 1),

            footer.leadingAnchor.constraint(equalTo: backdrop.leadingAnchor, constant: 16),
            footer.trailingAnchor.constraint(equalTo: backdrop.trailingAnchor, constant: -16),
            footer.bottomAnchor.constraint(equalTo: backdrop.bottomAnchor, constant: -8),
            footer.heightAnchor.constraint(equalToConstant: 18),
        ])

        p.contentView = backdrop

        resignObserver = NotificationCenter.default.addObserver(
            forName: NSWindow.didResignKeyNotification,
            object: p,
            queue: .main
        ) { [weak self] _ in
            self?.close()
        }

        self.panel = p
        self.effectView = backdrop
        self.tintOverlay = overlay
        self.searchField = field
        self.scrollView = scroll
        self.documentView = doc
        self.rowsStack = stack
        self.footerCountLabel = countLabel
    }

    private func applyPanelColors() {
        effectView?.layer?.borderColor = Theme.resolved(Theme.color("lineStrong")).cgColor
        tintOverlay?.layer?.backgroundColor = Theme.resolved(Theme.color("panel")).withAlphaComponent(0.76).cgColor
        searchField?.textColor = Theme.resolved(Theme.color("ink"))
    }

    private func positionPanel(relativeTo window: NSWindow?) {
        guard let panel else { return }
        let screen = window?.screen ?? NSScreen.main ?? NSScreen.screens.first
        let visible = screen?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1280, height: 800)
        let anchorFrame = (window != nil && window!.isVisible) ? window!.frame : visible

        var x = anchorFrame.midX - panelSize.width / 2
        // 靠上三分之一位置（Spotlight / Raycast 视觉重心）
        var y = anchorFrame.maxY - panelSize.height - max(48, anchorFrame.height * 0.14)

        x = max(visible.minX + 16, min(x, visible.maxX - panelSize.width - 16))
        y = max(visible.minY + 16, min(y, visible.maxY - panelSize.height - 16))

        panel.setFrame(NSRect(x: x, y: y, width: panelSize.width, height: panelSize.height), display: true)
    }

    // MARK: - 命令条目构建

    private func buildEntries(
        store: Store,
        onNavigate: @escaping (String) -> Void,
        onOpenSettingsFilter: @escaping (String) -> Void,
        onToast: @escaping (String, Bool) -> Void,
        onReload: @escaping () -> Void
    ) -> [CommandEntry] {
        var entries: [CommandEntry] = []

        func postControl(_ action: String, fallback: String) {
            store.api.post("/api/control", ["action": action]) { result in
                switch result {
                case .success(let res):
                    let msg = str(res["message"])
                    onToast(msg.isEmpty ? fallback : msg, true)
                    onReload()
                case .failure(let error):
                    onToast(error.localizedDescription, false)
                }
            }
        }

        func postLifeOS(_ body: JSON, fallback: String) {
            store.api.post("/api/lifeos/action", body) { result in
                switch result {
                case .success(let res):
                    let msg = str(res["message"])
                    onToast(msg.isEmpty ? fallback : msg, true)
                    onReload()
                case .failure(let error):
                    onToast(error.localizedDescription, false)
                }
            }
        }

        // 1. 快捷操作
        entries.append(contentsOf: [
            CommandEntry(
                id: "act:start",
                title: "启动核心服务",
                subtitle: "一键拉起微信补丁、OneBot 与 Bot 核心链路",
                category: "快捷操作",
                symbol: "play.fill",
                keywords: "start bot 启动 核心 服务 运行",
                run: { postControl("start", fallback: "正在启动核心服务") }
            ),
            CommandEntry(
                id: "act:takeover",
                title: "人工介入 · 快捷回复台",
                subtitle: "暂停指定会话的 AI 自动回复，使用快捷语或手动直发消息进微信",
                category: "快捷操作",
                symbol: "hand.raised.fill",
                keywords: "takeover manual human reply quick 人工 介入 接管 快捷回复 代发",
                run: { onNavigate("takeover") }
            ),
            CommandEntry(
                id: "act:restart",
                title: "重启 Bot",
                subtitle: "重新启动机器人进程并刷新链路状态",
                category: "快捷操作",
                symbol: "arrow.clockwise",
                keywords: "restart bot 重启 服务 进程",
                run: { postControl("restart", fallback: "已发起重启 Bot") }
            ),
            CommandEntry(
                id: "act:stop",
                title: "停止服务",
                subtitle: "安全停止正在运行的 Bot 服务",
                category: "快捷操作",
                symbol: "stop.fill",
                keywords: "stop bot 停止 关闭 服务",
                run: { postControl("stop", fallback: "已停止服务") }
            ),
            CommandEntry(
                id: "act:toggle_mute",
                title: "切换全局静音（1 小时）",
                subtitle: "开启或取消 1 小时全局静音（@ 与私聊不受影响）",
                category: "快捷操作",
                symbol: "speaker.slash.fill",
                keywords: "mute unmute silence 静音 勿扰 1h 切换",
                run: {
                    postLifeOS(["action": "toggle_mute", "seconds": 3600], fallback: "已切换全局静音状态")
                }
            ),
            CommandEntry(
                id: "act:send_intel",
                title: "推送今日情报海报卡片",
                subtitle: "生成今日数字外脑情报海报并推送给管理员",
                category: "快捷操作",
                symbol: "sparkles",
                keywords: "intel poster card 情报 海报 卡片 推送 今日",
                run: {
                    postLifeOS(["action": "send_intel"], fallback: "已推送今日情报海报卡片")
                }
            ),
            CommandEntry(
                id: "act:check_offsets",
                title: "刷新微信偏移库",
                subtitle: "检查本地与远端微信版本偏移配置",
                category: "快捷操作",
                symbol: "arrow.triangle.2.circlepath",
                keywords: "offsets 偏移 微信 版本 刷新 检查",
                run: {
                    postLifeOS(["action": "check_offsets"], fallback: "已刷新微信偏移库")
                }
            ),
            CommandEntry(
                id: "act:preset_quiet",
                title: "应用预设：极静记录仪",
                subtitle: "零打扰模式 · 静默记录大脑、抓撤回与人物事实图谱",
                category: "快捷操作",
                symbol: "moon.zzz.fill",
                keywords: "preset quiet 预设 极静 记录仪 零打扰",
                run: {
                    postLifeOS(["action": "apply_preset", "preset": "quiet"], fallback: "已切换为「极静记录仪」模式")
                }
            ),
            CommandEntry(
                id: "act:preset_lifeos",
                title: "应用预设：个人数字外脑",
                subtitle: "推荐 · 影子副驾审批 + 人物小纸条 + 五层防线",
                category: "快捷操作",
                symbol: "brain.head.profile",
                keywords: "preset lifeos 预设 个人 数字外脑 影子副驾 推荐",
                run: {
                    postLifeOS(["action": "apply_preset", "preset": "lifeos"], fallback: "已切换为「个人数字外脑」模式")
                }
            ),
            CommandEntry(
                id: "act:preset_group",
                title: "应用预设：全能群聊管家",
                subtitle: "@ 必回 + 动图表情识图 + 群知识库 + 情商守卫",
                category: "快捷操作",
                symbol: "person.3.fill",
                keywords: "preset group 预设 全能 群聊 管家",
                run: {
                    postLifeOS(["action": "apply_preset", "preset": "group"], fallback: "已切换为「全能群聊管家」模式")
                }
            ),
            CommandEntry(
                id: "act:preset_fortress",
                title: "应用预设：铁壁隐私模式",
                subtitle: "最高安全 · 全量隐私脱敏 + 关闭远程运维与外部工具",
                category: "快捷操作",
                symbol: "lock.shield.fill",
                keywords: "preset fortress 预设 铁壁 隐私 安全 防线",
                run: {
                    postLifeOS(["action": "apply_preset", "preset": "fortress"], fallback: "已切换为「铁壁隐私模式」")
                }
            ),
            CommandEntry(
                id: "act:tour",
                title: "打开新手引导教程",
                subtitle: "5 步交互式引导，快速配置模型、补丁微信与工作模式",
                category: "快捷操作",
                symbol: "graduationcap.fill",
                keywords: "tour onboarding guide tutorial 新手 引导 教程 上手",
                run: { onNavigate("tour") }
            ),
        ])

        // 2. 五大工作区 + 设置中心 + 新手引导
        let workspaces: [(id: String, title: String, subtitle: String, symbol: String, keywords: String)] = [
            ("home", "驾驶舱", "工作区 · 全局概览、数字外脑、草稿审批与快捷控制", "square.grid.2x2", "home dashboard cockpit 驾驶舱 首页 总览 数字外脑"),
            ("chats_hub", "会话现场", "工作区 · 会话列表、撤回拦截、时间轴与上下文透视", "bubble.left.and.bubble.right", "chats hub 会话 聊天 现场 消息"),
            ("brain_hub", "记忆与人物", "工作区 · 记忆大脑、联系人图谱、事实与文档理解", "brain", "brain hub memory crm 记忆 人物 大脑 图谱"),
            ("groups_hub", "群聊工作台", "工作区 · 日报简报、待处理、知识库、群务与投票", "person.3", "groups hub 群聊 工作台 群务 简报"),
            ("system_hub", "系统与运维", "工作区 · 运行控制、部署升级、体检日志与备份", "wrench.and.screwdriver", "system hub ops 系统 运维 部署 日志"),
            ("settings_hub", "全部设置", "工作区 · 搜索与编辑全量配置项与分群提示词", "slider.horizontal.3", "settings hub config 全部设置 配置 参数"),
            ("tour", "新手引导", "工作区 · 交互式首装体检与 5 步开跑指南", "graduationcap", "tour guide 新手 引导 教程"),
        ]

        var seenPageIds = Set<String>()
        for ws in workspaces {
            seenPageIds.insert(ws.id)
            entries.append(CommandEntry(
                id: "ws:\(ws.id)",
                title: ws.title,
                subtitle: ws.subtitle,
                category: "工作区",
                symbol: ws.symbol,
                keywords: "\(ws.id) \(ws.keywords)",
                run: { onNavigate(ws.id) }
            ))
        }

        // 3. 全部子页面 / 工具（动态读取 Navigation.all，按 id 去重）
        var groupTitleById: [String: String] = [:]
        for group in Navigation.groups {
            for item in group.items where groupTitleById[item.id] == nil {
                groupTitleById[item.id] = group.title
            }
        }

        for item in Navigation.all {
            guard !seenPageIds.contains(item.id) else { continue }
            seenPageIds.insert(item.id)
            let groupTitle = groupTitleById[item.id] ?? "工具"
            entries.append(CommandEntry(
                id: "nav:\(item.id)",
                title: item.label,
                subtitle: "\(groupTitle) · \(item.id)",
                category: "工具",
                symbol: item.symbol,
                keywords: "\(item.id) \(item.label) \(groupTitle)",
                run: { onNavigate(item.id) }
            ))
        }

        // 4. 全部配置项（动态读取 store.schema）
        var seenFieldKeys = Set<String>()
        for group in store.schema {
            let groupTitle = str(group["title"])
            let groupId = str(group["id"])
            for field in list(group["fields"]) {
                let key = str(field["key"])
                let label = str(field["label"])
                guard !label.isEmpty || !key.isEmpty else { continue }
                let dedupeKey = key.isEmpty ? "\(groupId):\(label)" : key
                guard !seenFieldKeys.contains(dedupeKey) else { continue }
                seenFieldKeys.insert(dedupeKey)

                let displayTitle = label.isEmpty ? key : label
                let help = str(field["help"])
                let filterKeyword = label.isEmpty ? key : label
                entries.append(CommandEntry(
                    id: "cfg:\(dedupeKey)",
                    title: displayTitle,
                    subtitle: "\(groupTitle.isEmpty ? "设置" : groupTitle) · \(key)",
                    category: "设置项",
                    symbol: "slider.horizontal.3",
                    keywords: "\(displayTitle) \(key) \(groupTitle) \(groupId) \(help)",
                    run: { onOpenSettingsFilter(filterKeyword) }
                ))
            }
        }

        return entries
    }

    // MARK: - 实时搜索与渲染

    private func applyFilter(_ rawQuery: String) {
        let trimmed = rawQuery.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        if trimmed.isEmpty {
            filteredEntries = allEntries
        } else {
            let tokens = trimmed.split(whereSeparator: { $0.isWhitespace }).map(String.init)
            var scored: [(entry: CommandEntry, rank: Int, order: Int)] = []
            for (index, entry) in allEntries.enumerated() {
                let titleLower = entry.title.lowercased()
                let subLower = entry.subtitle.lowercased()
                let catLower = entry.category.lowercased()
                let kwLower = entry.keywords.lowercased()
                let haystack = "\(titleLower) \(subLower) \(catLower) \(kwLower)"

                let matchesAll = tokens.allSatisfy { haystack.contains($0) }
                guard matchesAll else { continue }

                let rank: Int
                if titleLower == trimmed {
                    rank = 0
                } else if titleLower.hasPrefix(trimmed) {
                    rank = 1
                } else if titleLower.contains(trimmed) {
                    rank = 2
                } else if kwLower.contains(trimmed) || subLower.contains(trimmed) {
                    rank = 3
                } else {
                    rank = 4
                }
                scored.append((entry, rank, index))
            }
            scored.sort { lhs, rhs in
                if lhs.rank != rhs.rank { return lhs.rank < rhs.rank }
                return lhs.order < rhs.order
            }
            filteredEntries = scored.map(\.entry)
        }

        selectedIndex = 0
        rebuildRows()
    }

    private func rebuildRows() {
        guard let rowsStack, let documentView, let scrollView else { return }

        rowsStack.arrangedSubviews.forEach { $0.removeFromSuperview() }
        rowViews.removeAll()

        let visible = Array(filteredEntries.prefix(maxVisibleRows))
        if visible.isEmpty {
            rowsStack.addArrangedSubview(EmptyView("没有匹配的命令、工作区或配置项"))
            footerCountLabel?.stringValue = "0 条匹配"
        } else {
            for (idx, entry) in visible.enumerated() {
                let row = CommandPaletteRowView(entry: entry)
                row.onClick = { [weak self] in
                    self?.execute(at: idx)
                }
                row.onHover = { [weak self] in
                    self?.updateSelection(to: idx, scrollToVisible: false)
                }
                row.setSelected(idx == selectedIndex)
                rowsStack.addArrangedSubview(row)
                rowViews.append(row)
            }
            if filteredEntries.count > visible.count {
                footerCountLabel?.stringValue = "显示前 \(visible.count) / 共 \(filteredEntries.count) 项"
            } else {
                footerCountLabel?.stringValue = "共 \(filteredEntries.count) 项"
            }
        }

        let width = max(scrollView.contentSize.width, panelSize.width)
        rowsStack.frame = NSRect(x: 0, y: 0, width: width, height: 1)
        rowsStack.layoutSubtreeIfNeeded()
        let height = max(rowsStack.fittingSize.height, 1)
        rowsStack.frame = NSRect(x: 0, y: 0, width: width, height: height)
        rowsStack.layoutSubtreeIfNeeded()
        documentView.frame = NSRect(x: 0, y: 0, width: width, height: height)
        scrollView.contentView.scroll(to: .zero)
        scrollView.reflectScrolledClipView(scrollView.contentView)
    }

    private func updateSelection(to nextIndex: Int, scrollToVisible: Bool) {
        guard !rowViews.isEmpty else { return }
        let clamped = max(0, min(nextIndex, rowViews.count - 1))
        guard clamped != selectedIndex else { return }
        if selectedIndex >= 0 && selectedIndex < rowViews.count {
            rowViews[selectedIndex].setSelected(false)
        }
        selectedIndex = clamped
        let targetRow = rowViews[selectedIndex]
        targetRow.setSelected(true)
        if scrollToVisible, let documentView {
            let rect = targetRow.convert(targetRow.bounds, to: documentView)
            documentView.scrollToVisible(rect.insetBy(dx: 0, dy: -6))
        }
    }

    private func execute(at index: Int) {
        let visible = Array(filteredEntries.prefix(maxVisibleRows))
        guard index >= 0 && index < visible.count else { return }
        let entry = visible[index]
        close()
        entry.run()
    }

    // MARK: - NSTextFieldDelegate

    func controlTextDidChange(_ obj: Notification) {
        applyFilter(searchField?.stringValue ?? "")
    }

    func control(_ control: NSControl, textView: NSTextView, doCommandBy commandSelector: Selector) -> Bool {
        if commandSelector == #selector(NSResponder.moveDown(_:)) {
            if !rowViews.isEmpty {
                let next = (selectedIndex + 1) % rowViews.count
                updateSelection(to: next, scrollToVisible: true)
            }
            return true
        }
        if commandSelector == #selector(NSResponder.moveUp(_:)) {
            if !rowViews.isEmpty {
                let prev = (selectedIndex - 1 + rowViews.count) % rowViews.count
                updateSelection(to: prev, scrollToVisible: true)
            }
            return true
        }
        if commandSelector == #selector(NSResponder.insertNewline(_:)) {
            execute(at: selectedIndex)
            return true
        }
        if commandSelector == #selector(NSResponder.cancelOperation(_:)) {
            close()
            return true
        }
        return false
    }
}

// MARK: - 单行结果视图

private final class CommandPaletteRowView: NSView {
    var onClick: (() -> Void)?
    var onHover: (() -> Void)?

    private let iconBox = NSView()
    private let iconView = NSImageView()
    private let titleLabel = NSTextField(labelWithString: "")
    private let subtitleLabel = NSTextField(labelWithString: "")
    private let badge: Pill
    private var selectedState = false
    private var tracking: NSTrackingArea?

    init(entry: CommandEntry) {
        let badgeTint = CommandPaletteRowView.tint(for: entry.category)
        badge = Pill(text: entry.category, tint: badgeTint)
        super.init(frame: .zero)

        wantsLayer = true
        layer?.cornerRadius = 10
        layer?.borderWidth = 1
        layer?.borderColor = NSColor.clear.cgColor

        iconBox.wantsLayer = true
        iconBox.layer?.cornerRadius = 8
        iconBox.translatesAutoresizingMaskIntoConstraints = false
        NSLayoutConstraint.activate([
            iconBox.widthAnchor.constraint(equalToConstant: 28),
            iconBox.heightAnchor.constraint(equalToConstant: 28),
        ])

        let img = NSImage(systemSymbolName: entry.symbol, accessibilityDescription: entry.title)
            ?? NSImage(systemSymbolName: "command", accessibilityDescription: entry.title)
            ?? NSImage()
        let symCfg = NSImage.SymbolConfiguration(pointSize: 13, weight: .medium)
        iconView.image = img.withSymbolConfiguration(symCfg) ?? img
        iconView.contentTintColor = badgeTint
        iconView.translatesAutoresizingMaskIntoConstraints = false
        iconBox.addSubview(iconView)
        NSLayoutConstraint.activate([
            iconView.centerXAnchor.constraint(equalTo: iconBox.centerXAnchor),
            iconView.centerYAnchor.constraint(equalTo: iconBox.centerYAnchor),
            iconView.widthAnchor.constraint(equalToConstant: 16),
            iconView.heightAnchor.constraint(equalToConstant: 16),
        ])

        titleLabel.stringValue = entry.title
        titleLabel.font = Theme.font(13, .semibold)
        titleLabel.textColor = Theme.resolved(Theme.color("ink"))
        titleLabel.lineBreakMode = .byTruncatingTail
        titleLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)

        subtitleLabel.stringValue = entry.subtitle
        subtitleLabel.font = Theme.font(11)
        subtitleLabel.textColor = Theme.resolved(Theme.color("faint"))
        subtitleLabel.lineBreakMode = .byTruncatingTail
        subtitleLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)

        let textStack = NSStackView(views: [titleLabel, subtitleLabel])
        textStack.orientation = .vertical
        textStack.alignment = .leading
        textStack.spacing = 1
        textStack.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)

        let spacer = NSView()
        spacer.setContentHuggingPriority(.defaultLow, for: .horizontal)

        badge.setContentHuggingPriority(.required, for: .horizontal)
        badge.setContentCompressionResistancePriority(.required, for: .horizontal)

        let row = NSStackView(views: [iconBox, textStack, spacer, badge])
        row.orientation = .horizontal
        row.alignment = .centerY
        row.spacing = 10
        row.translatesAutoresizingMaskIntoConstraints = false

        addSubview(row)
        NSLayoutConstraint.activate([
            row.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 10),
            row.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -10),
            row.topAnchor.constraint(equalTo: topAnchor, constant: 7),
            row.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -7),
        ])

        applyStyle()
    }

    required init?(coder: NSCoder) { fatalError() }

    func setSelected(_ flag: Bool) {
        selectedState = flag
        applyStyle()
    }

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        if let tracking { removeTrackingArea(tracking) }
        let area = NSTrackingArea(
            rect: bounds,
            options: [.mouseEnteredAndExited, .activeInKeyWindow, .inVisibleRect],
            owner: self,
            userInfo: nil
        )
        addTrackingArea(area)
        tracking = area
    }

    override func mouseEntered(with event: NSEvent) {
        onHover?()
    }

    override func mouseUp(with event: NSEvent) {
        let pt = convert(event.locationInWindow, from: nil)
        if bounds.contains(pt) {
            onClick?()
        }
    }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        applyStyle()
    }

    private func applyStyle() {
        if selectedState {
            layer?.backgroundColor = Theme.green.withAlphaComponent(0.16).cgColor
            layer?.borderColor = Theme.green.withAlphaComponent(0.42).cgColor
            iconBox.layer?.backgroundColor = Theme.green.withAlphaComponent(0.22).cgColor
            iconView.contentTintColor = Theme.green
        } else {
            layer?.backgroundColor = NSColor.clear.cgColor
            layer?.borderColor = NSColor.clear.cgColor
            iconBox.layer?.backgroundColor = Theme.resolved(Theme.color("navItemHover")).cgColor
            iconView.contentTintColor = Theme.resolved(Theme.color("muted"))
        }
        titleLabel.textColor = Theme.resolved(Theme.color("ink"))
        subtitleLabel.textColor = Theme.resolved(Theme.color("faint"))
    }

    private static func tint(for category: String) -> NSColor {
        switch category {
        case "快捷操作": return Theme.green
        case "工作区": return Theme.color("ok")
        case "设置项": return Theme.color("warn")
        default: return Theme.color("muted")
        }
    }
}
