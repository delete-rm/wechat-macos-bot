// 侧边栏：分组导航 + ⌘K 快速搜索 + 品牌 + 主题切换。

import AppKit

struct NavItem {
    let id: String
    let label: String
    let symbol: String
    let shortcut: String

    init(id: String, label: String, symbol: String, shortcut: String = "") {
        self.id = id
        self.label = label
        self.symbol = symbol
        self.shortcut = shortcut
    }
}

struct NavGroup {
    let title: String
    let items: [NavItem]
}

enum Navigation {
    static let groups: [NavGroup] = [
        NavGroup(title: "工作区", items: [
            NavItem(id: "home", label: "驾驶舱", symbol: "sparkles.rectangle.stack", shortcut: "⌘1"),
            NavItem(id: "chats_hub", label: "会话现场", symbol: "bubble.left.and.bubble.right.fill", shortcut: "⌘2"),
            NavItem(id: "brain_hub", label: "记忆与人物", symbol: "brain.head.profile", shortcut: "⌘3"),
            NavItem(id: "groups_hub", label: "群聊工作台", symbol: "person.3.fill", shortcut: "⌘4"),
            NavItem(id: "system_hub", label: "系统与运维", symbol: "wrench.and.screwdriver.fill", shortcut: "⌘5"),
        ]),
        NavGroup(title: "偏好与引导", items: [
            NavItem(id: "settings_hub", label: "全部设置", symbol: "slider.horizontal.3", shortcut: "⌘,"),
            NavItem(id: "tour", label: "新手引导", symbol: "book.pages.fill", shortcut: ""),
        ]),
    ]

    static let legacyItems: [NavItem] = [
        // 控制台
        NavItem(id: "overview", label: "总览", symbol: "square.grid.2x2"),
        NavItem(id: "lifeos", label: "数字外脑", symbol: "sparkles.rectangle.stack"),
        // 运行
        NavItem(id: "ops", label: "运行控制", symbol: "power"),
        NavItem(id: "chats", label: "会话", symbol: "bubble.left.and.bubble.right"),
        NavItem(id: "recall", label: "撤回拦截", symbol: "arrow.uturn.backward"),
        NavItem(id: "memory", label: "记忆大脑", symbol: "brain"),
        NavItem(id: "docs", label: "文档理解", symbol: "doc.text"),
        NavItem(id: "trace", label: "上下文透视", symbol: "scope"),
        NavItem(id: "timeline", label: "时间轴", symbol: "clock.arrow.circlepath"),
        // 群聊
        NavItem(id: "digest", label: "日报与简报", symbol: "sun.max"),
        NavItem(id: "morning", label: "晨间简报", symbol: "sunrise"),
        NavItem(id: "radar", label: "重要消息", symbol: "dot.radiowaves.left.and.right"),
        NavItem(id: "triage", label: "待处理", symbol: "tray.full"),
        NavItem(id: "followups", label: "话题跟进", symbol: "arrow.triangle.branch"),
        NavItem(id: "insights", label: "群内洞察", symbol: "sparkles"),
        NavItem(id: "graph", label: "群内关系", symbol: "point.3.connected.trianglepath.dotted"),
        NavItem(id: "threads", label: "话题脉络", symbol: "text.bubble"),
        NavItem(id: "decisions", label: "决策账本", symbol: "checklist"),
        NavItem(id: "faq", label: "重复问题", symbol: "questionmark.circle"),
        NavItem(id: "groups", label: "群务", symbol: "person.3"),
        NavItem(id: "minutes", label: "群聊纪要", symbol: "list.bullet.rectangle"),
        NavItem(id: "replay", label: "错过回放", symbol: "play.rectangle"),
        NavItem(id: "weekly", label: "群周报", symbol: "calendar"),
        NavItem(id: "guide", label: "新人指南", symbol: "hand.wave"),
        NavItem(id: "slang", label: "群内黑话", symbol: "character.bubble"),
        NavItem(id: "livepoll", label: "投票与接龙", symbol: "hand.thumbsup"),
        NavItem(id: "agenda", label: "周会准备", symbol: "calendar.badge.clock"),
        NavItem(id: "bulletin", label: "公告草稿", symbol: "megaphone"),
        NavItem(id: "links", label: "链接仓库", symbol: "link"),
        NavItem(id: "knowledge", label: "知识库", symbol: "book"),
        // 语音与表情
        NavItem(id: "voice", label: "语音", symbol: "waveform"),
        NavItem(id: "stickers", label: "表情包", symbol: "face.smiling"),
        // 配置
        NavItem(id: "identity", label: "身份与模型", symbol: "key"),
        NavItem(id: "trigger", label: "触发与限流", symbol: "bolt"),
        NavItem(id: "memorycfg", label: "记忆与主动能力", symbol: "heart.text.square"),
        NavItem(id: "lifeoscfg", label: "个人外脑设置", symbol: "brain.head.profile"),
        NavItem(id: "visioncfg", label: "图片与表情包", symbol: "photo"),
        NavItem(id: "searchcfg", label: "联网与时效", symbol: "globe"),
        NavItem(id: "voicecfg", label: "语音条", symbol: "mic"),
        NavItem(id: "sendcfg", label: "发送与通道", symbol: "paperplane"),
        NavItem(id: "advancedcfg", label: "高级", symbol: "wrench.and.screwdriver"),
        NavItem(id: "prompts", label: "分群提示词", symbol: "quote.bubble"),
        NavItem(id: "misc", label: "订阅与导出", symbol: "square.and.arrow.down"),
        NavItem(id: "deploy", label: "部署与升级", symbol: "shippingbox"),
        NavItem(id: "logs", label: "日志", symbol: "terminal"),
        // 维护
        NavItem(id: "usage", label: "用量与花费", symbol: "chart.bar"),
        NavItem(id: "health", label: "配置体检", symbol: "stethoscope"),
        NavItem(id: "doctor", label: "启动自检", symbol: "checkmark.shield"),
        NavItem(id: "backups", label: "配置备份", symbol: "archivebox"),
        NavItem(id: "tasks", label: "后台任务", symbol: "gearshape.2"),
        NavItem(id: "schedule", label: "提醒", symbol: "bell"),
        NavItem(id: "media", label: "控制媒体", symbol: "photo.on.rectangle.angled"),
        NavItem(id: "export", label: "脱敏导出", symbol: "square.and.arrow.down"),
        NavItem(id: "journal", label: "每日归档", symbol: "book.closed"),
    ]

    static let all: [NavItem] = {
        var seen = Set<String>()
        var result: [NavItem] = []
        for item in groups.flatMap(\.items) + legacyItems {
            if seen.insert(item.id).inserted {
                result.append(item)
            }
        }
        return result
    }()

    static func item(_ id: String) -> NavItem? { all.first { $0.id == id } }

    static func workspace(for pageId: String) -> String {
        switch pageId {
        case "home", "overview", "lifeos":
            return "home"
        case "tour":
            return "tour"
        case "chats_hub", "takeover", "chats", "recall", "trace", "timeline":
            return "chats_hub"
        case "brain_hub", "memory", "stickers", "knowledge", "facts", "docs", "voice":
            return "brain_hub"
        case "groups_hub", "digest", "morning", "radar", "triage", "followups",
             "insights", "graph", "threads", "decisions", "faq", "groups",
             "minutes", "replay", "weekly", "guide", "slang", "livepoll",
             "agenda", "bulletin", "links":
            return "groups_hub"
        case "system_hub", "ops", "deploy", "logs", "usage", "health", "doctor",
             "backups", "tasks", "schedule", "media", "export", "journal", "misc":
            return "system_hub"
        case "settings_hub", "settings", "identity", "trigger", "memorycfg",
             "lifeoscfg", "visioncfg", "searchcfg", "voicecfg", "sendcfg",
             "advancedcfg", "prompts":
            return "settings_hub"
        default:
            return "home"
        }
    }
}

final class SidebarView: NSView {
    var onSelect: ((String) -> Void)?
    var onRestart: (() -> Void)?
    var onCommandPalette: (() -> Void)?
    private var buttons: [String: SidebarButton] = [:]
    private var groupHeaders: [(view: NSView, ids: [String])] = []
    private let commandButton = CommandPalettePill()
    private let versionLabel = NSTextField(labelWithString: "v—")
    private let themeControl = SegmentedTabBar(labels: ["浅", "深", "自动"], selected: 2)
    private var selected = "home"
    private let statusDot = Dot(color: Theme.color("faint"), size: 7)
    private let statusText = NSTextField(labelWithString: "连接中")
    private weak var nav: ScrollPane?
    private let fade = FadeMask()
    private var hoveredID: String?
    private var hoverTracking: NSTrackingArea?
    private var scrollObserver: NSObjectProtocol?

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        layer?.cornerRadius = 18
        layer?.borderWidth = 1
        layer?.masksToBounds = true

        let mark = NSView()
        mark.wantsLayer = true
        mark.layer?.cornerRadius = 10
        mark.layer?.backgroundColor = Theme.greenDeep.cgColor
        mark.translatesAutoresizingMaskIntoConstraints = false
        NSLayoutConstraint.activate([mark.widthAnchor.constraint(equalToConstant: 34), mark.heightAnchor.constraint(equalToConstant: 34)])
        let icon = NSImageView(image: NSImage(systemSymbolName: "bubble.left.and.text.bubble.right.fill", accessibilityDescription: nil) ?? NSImage())
        icon.contentTintColor = .white
        icon.translatesAutoresizingMaskIntoConstraints = false
        mark.addSubview(icon)
        NSLayoutConstraint.activate([
            icon.centerXAnchor.constraint(equalTo: mark.centerXAnchor),
            icon.centerYAnchor.constraint(equalTo: mark.centerYAnchor),
            icon.widthAnchor.constraint(equalToConstant: 19),
            icon.heightAnchor.constraint(equalToConstant: 19),
        ])

        let brandTitle = NSTextField(labelWithString: "微信机器人")
        brandTitle.font = Theme.font(13.5, .semibold)
        brandTitle.textColor = Theme.color("ink")
        let brandSub = NSTextField(labelWithString: "原生控制台")
        brandSub.font = Theme.font(10.5)
        brandSub.textColor = Theme.color("faint")
        let brandText = NSStackView(views: [brandTitle, brandSub])
        brandText.orientation = .vertical
        brandText.alignment = .leading
        brandText.spacing = 1
        let brand = NSStackView(views: [mark, brandText])
        brand.orientation = .horizontal
        brand.alignment = .centerY
        brand.spacing = 10
        brand.edgeInsets = NSEdgeInsets(top: 2, left: 4, bottom: 6, right: 4)

        commandButton.onClick = { [weak self] in self?.onCommandPalette?() }
        commandButton.translatesAutoresizingMaskIntoConstraints = false

        // 导航列表自己量高：NSScrollView 不会替 documentView 撑高度，
        // 之前把它上下都约束到 clip，结果整列被压成 0 宽、文字只剩 2px。
        let nav = ScrollPane(
            spacing: 2,
            insets: NSEdgeInsets(top: 0, left: 0, bottom: 8, right: 2),
            showScroller: false
        )
        nav.stack.orientation = .vertical
        nav.stack.alignment = .width
        nav.stack.distribution = .fill
        nav.stack.spacing = 2
        nav.translatesAutoresizingMaskIntoConstraints = false

        for group in Navigation.groups {
            let label = NSTextField(labelWithString: group.title.uppercased())
            label.font = Theme.font(9.5, .semibold)
            label.textColor = Theme.color("faint")
            let wrap = NSView()
            label.translatesAutoresizingMaskIntoConstraints = false
            wrap.addSubview(label)
            NSLayoutConstraint.activate([
                label.leadingAnchor.constraint(equalTo: wrap.leadingAnchor, constant: 10),
                label.topAnchor.constraint(equalTo: wrap.topAnchor, constant: 10),
                label.bottomAnchor.constraint(equalTo: wrap.bottomAnchor, constant: -3),
            ])
            nav.add(wrap)
            groupHeaders.append((wrap, group.items.map(\.id)))
            for item in group.items {
                let button = SidebarButton(item: item)
                button.onClick = { [weak self] in self?.select(item.id) }
                buttons[item.id] = button
                nav.add(button)
            }
        }

        let restart = ActionButton("重启本地服务", target: self, action: #selector(restartTapped))
        restart.controlSize = .small

        themeControl.onSelect = { [weak self] idx in
            self?.applySelectedTheme(idx)
        }

        versionLabel.font = Theme.font(10)
        versionLabel.textColor = Theme.color("faint")
        let footTop = NSBox()
        footTop.boxType = .separator
        let foot = NSStackView(views: [footTop, themeControl, restart, versionLabel])
        foot.orientation = .vertical
        foot.alignment = .width
        foot.spacing = 8
        foot.edgeInsets = NSEdgeInsets(top: 10, left: 6, bottom: 4, right: 6)

        statusText.font = Theme.font(10.5)
        statusText.textColor = Theme.color("muted")
        let status = NSStackView(views: [statusDot, statusText])
        status.orientation = .horizontal
        status.alignment = .centerY
        status.spacing = 6
        status.edgeInsets = NSEdgeInsets(top: 0, left: 8, bottom: 8, right: 6)

        addSubview(brand)
        addSubview(commandButton)
        addSubview(nav)
        addSubview(fade)
        addSubview(foot)
        addSubview(status)
        brand.translatesAutoresizingMaskIntoConstraints = false
        fade.translatesAutoresizingMaskIntoConstraints = false
        foot.translatesAutoresizingMaskIntoConstraints = false
        status.translatesAutoresizingMaskIntoConstraints = false
        NSLayoutConstraint.activate([
            brand.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 12),
            brand.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -12),
            brand.topAnchor.constraint(equalTo: topAnchor, constant: 10),

            commandButton.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 10),
            commandButton.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -10),
            commandButton.topAnchor.constraint(equalTo: brand.bottomAnchor, constant: 4),
            commandButton.heightAnchor.constraint(equalToConstant: 30),

            nav.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 8),
            nav.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -8),
            nav.topAnchor.constraint(equalTo: commandButton.bottomAnchor, constant: 6),
            nav.bottomAnchor.constraint(equalTo: foot.topAnchor, constant: -6),

            fade.leadingAnchor.constraint(equalTo: nav.leadingAnchor),
            fade.trailingAnchor.constraint(equalTo: nav.trailingAnchor),
            fade.bottomAnchor.constraint(equalTo: nav.bottomAnchor),
            fade.heightAnchor.constraint(equalToConstant: 26),

            foot.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 10),
            foot.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -10),
            foot.bottomAnchor.constraint(equalTo: status.topAnchor, constant: -2),

            status.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 8),
            status.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -8),
            status.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -6),
            status.heightAnchor.constraint(equalToConstant: 18),
        ])
        self.nav = nav
        observeScroll(nav)
        applyTheme()
    }

    required init?(coder: NSCoder) { fatalError() }

    deinit {
        if let scrollObserver { NotificationCenter.default.removeObserver(scrollObserver) }
    }

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        guard let window else { return }
        window.acceptsMouseMovedEvents = true
        NotificationCenter.default.addObserver(
            self,
            selector: #selector(windowLostFocus),
            name: NSWindow.didResignKeyNotification,
            object: window
        )
        updateHoverFromMouse()
        updateFade()
    }

    override func layout() {
        super.layout()
        updateFade()
    }

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        if let hoverTracking { removeTrackingArea(hoverTracking) }
        // inVisibleRect 让 AppKit 自己跟着滚动和尺寸变化移动跟踪区；
        // activeAlways 保证窗口失焦时也能收到 mouseExited，避免灰底卡住。
        let area = NSTrackingArea(
            rect: .zero,
            options: [.mouseMoved, .mouseEnteredAndExited, .activeAlways, .inVisibleRect],
            owner: self,
            userInfo: nil
        )
        addTrackingArea(area)
        hoverTracking = area
    }

    override func mouseMoved(with event: NSEvent) { updateHover(at: convert(event.locationInWindow, from: nil)) }
    override func mouseEntered(with event: NSEvent) { updateHover(at: convert(event.locationInWindow, from: nil)) }
    override func mouseExited(with event: NSEvent) { setHovered(nil) }

    @objc private func windowLostFocus() { setHovered(nil) }

    private func observeScroll(_ pane: ScrollPane) {
        scrollObserver = NotificationCenter.default.addObserver(
            forName: NSView.boundsDidChangeNotification,
            object: pane.scroll.contentView,
            queue: .main
        ) { [weak self] _ in
            self?.updateHoverFromMouse()
            self?.updateFade()
        }
        pane.scroll.contentView.postsBoundsChangedNotifications = true
    }

    private func updateHoverFromMouse() {
        guard let window else {
            setHovered(nil)
            return
        }
        let screen = NSEvent.mouseLocation
        updateHover(at: convert(window.convertPoint(fromScreen: screen), from: nil))
    }

    private func updateHover(at point: NSPoint) {
        // hitTest 会走 AppKit 自己的命中判定，滚动裁剪、层级和坐标换算
        // 都由系统处理；之前手算 rect 在滚动后就对不上了。
        // 注意 hitTest 要的是父视图坐标，直接传自身坐标会整体偏移。
        var view = superview.flatMap { hitTest(convert(point, to: $0)) }
        while let current = view {
            if let button = current as? SidebarButton {
                setHovered(buttons.first { $0.value === button }?.key)
                return
            }
            view = current.superview
        }
        setHovered(nil)
    }

    private func setHovered(_ id: String?) {
        guard id != hoveredID else { return }
        if let hoveredID { buttons[hoveredID]?.hover = false }
        hoveredID = id
        if let id { buttons[id]?.hover = true }
    }

    private func updateFade() {
        guard let nav else { return }
        let clip = nav.scroll.contentView
        let content = nav.stack.frame.height
        let visible = clip.bounds.height
        let canScroll = content > visible + 1
        let atBottom = clip.bounds.maxY >= content - 1
        let hidden = !canScroll || atBottom
        guard fade.isHidden != hidden else { return }
        fade.isHidden = hidden
        fade.setAccessibilityValue(hidden ? "隐藏" : "显示")
    }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        applyTheme()
    }

    func applyTheme() {
        layer?.backgroundColor = Theme.resolved(Theme.color("sidebar")).cgColor
        layer?.borderColor = Theme.resolved(Theme.color("lineStrong")).cgColor
        commandButton.applyTheme()
        for button in buttons.values { button.applyTheme() }
        fade.needsDisplay = true
    }

    func setVersion(_ version: String) {
        versionLabel.stringValue = version.isEmpty ? "v—" : "v" + version
    }

    func setStatus(_ text: String, ok: Bool) {
        statusText.stringValue = text
        statusDot.setColor(ok ? Theme.green : Theme.color("warn"))
    }

    func setStatus(_ text: String, version: String, ok: Bool) {
        setStatus(text, ok: ok)
        setVersion(version)
    }

    func select(_ id: String, notify: Bool = true) {
        selected = id
        let activeId = buttons[id] != nil ? id : Navigation.workspace(for: id)
        for (key, button) in buttons { button.isSelected = key == activeId }
        if notify { onSelect?(id) }
    }

    /// 侧栏搜索：按名称过滤，隐藏空分组。输入为空时全部恢复。
    func filter(_ text: String) {
        let query = text.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        for (id, button) in buttons {
            let label = (Navigation.item(id)?.label ?? id).lowercased()
            button.isHidden = !query.isEmpty && !label.contains(query) && !id.lowercased().contains(query)
        }
        for header in groupHeaders {
            header.view.isHidden = header.ids.allSatisfy { buttons[$0]?.isHidden ?? false }
        }
        layoutSubtreeIfNeeded()
        updateFade()
    }

    /// 搜索框回车：跳到第一个命中的页面。
    func firstVisible() -> String? {
        Navigation.groups.flatMap(\.items).first { buttons[$0.id]?.isHidden == false }?.id
    }

    /// 搜索命中多个时，优先跳到名称完全相同的那一项；也兼容全部旧版子页 ID/名称。
    func bestMatch(_ text: String) -> String? {
        let query = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !query.isEmpty else { return nil }
        if let exact = Navigation.all.first(where: { $0.label == query }) { return exact.id }
        if let visible = firstVisible() { return visible }
        let lowered = query.lowercased()
        return Navigation.all.first {
            $0.label.lowercased().contains(lowered) || $0.id.lowercased().contains(lowered)
        }?.id
    }

    @objc private func restartTapped() { onRestart?() }

    private func applySelectedTheme(_ idx: Int) {
        let map: [NSAppearance.Name] = [.aqua, .darkAqua, .aqua]
        if idx == 2 {
            NSApp.appearance = nil
        } else {
            NSApp.appearance = NSAppearance(named: map[idx])
        }
    }
}

private final class CommandPalettePill: NSView {
    var onClick: (() -> Void)?
    private let icon = NSImageView()
    private let titleLabel = NSTextField(labelWithString: "快速搜索…")
    private let keycap = NSTextField(labelWithString: "⌘K")
    private var hovered = false { didSet { applyTheme() } }
    private var tracking: NSTrackingArea?

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        layer?.cornerRadius = 10
        layer?.borderWidth = 1

        setAccessibilityElement(true)
        setAccessibilityRole(.button)
        setAccessibilityLabel("⌘K 快速搜索")

        icon.image = NSImage(systemSymbolName: "magnifyingglass", accessibilityDescription: nil)
        icon.translatesAutoresizingMaskIntoConstraints = false
        NSLayoutConstraint.activate([
            icon.widthAnchor.constraint(equalToConstant: 13),
            icon.heightAnchor.constraint(equalToConstant: 13),
        ])

        titleLabel.font = Theme.font(11.5)
        titleLabel.lineBreakMode = .byTruncatingTail

        keycap.font = NSFont.monospacedSystemFont(ofSize: 10, weight: .medium)
        keycap.setContentHuggingPriority(.required, for: .horizontal)
        keycap.setContentCompressionResistancePriority(.required, for: .horizontal)

        let spacer = NSView()
        spacer.setContentHuggingPriority(.defaultLow, for: .horizontal)

        let row = NSStackView(views: [icon, titleLabel, spacer, keycap])
        row.orientation = .horizontal
        row.alignment = .centerY
        row.spacing = 7
        row.edgeInsets = NSEdgeInsets(top: 5, left: 10, bottom: 5, right: 9)
        row.translatesAutoresizingMaskIntoConstraints = false
        addSubview(row)
        NSLayoutConstraint.activate([
            row.leadingAnchor.constraint(equalTo: leadingAnchor),
            row.trailingAnchor.constraint(equalTo: trailingAnchor),
            row.topAnchor.constraint(equalTo: topAnchor),
            row.bottomAnchor.constraint(equalTo: bottomAnchor),
        ])

        applyTheme()
    }

    required init?(coder: NSCoder) { fatalError() }

    override func resetCursorRects() {
        super.resetCursorRects()
        addCursorRect(bounds, cursor: .pointingHand)
    }

    override func mouseDown(with event: NSEvent) {
        var inside = true
        let hit = bounds.insetBy(dx: -6, dy: -6)
        if let win = window {
            while let next = win.nextEvent(
                matching: [.leftMouseDragged, .leftMouseUp],
                until: .distantFuture,
                inMode: .eventTracking,
                dequeue: true
            ) {
                inside = hit.contains(convert(next.locationInWindow, from: nil))
                if next.type == .leftMouseUp { break }
            }
        }
        if inside { onClick?() }
    }

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        if let tracking { removeTrackingArea(tracking) }
        let area = NSTrackingArea(
            rect: .zero,
            options: [.mouseEnteredAndExited, .activeAlways, .inVisibleRect],
            owner: self,
            userInfo: nil
        )
        addTrackingArea(area)
        tracking = area
    }

    override func mouseEntered(with event: NSEvent) { hovered = true }
    override func mouseExited(with event: NSEvent) { hovered = false }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        applyTheme()
    }

    @objc private func tapped() { onClick?() }

    override func accessibilityPerformPress() -> Bool {
        onClick?()
        return true
    }

    func applyTheme() {
        let baseFill = hovered ? Theme.green.withAlphaComponent(0.12) : Theme.color("navItemHover")
        let border = hovered ? Theme.green.withAlphaComponent(0.45) : Theme.color("lineStrong")
        layer?.backgroundColor = Theme.resolved(baseFill).cgColor
        layer?.borderColor = Theme.resolved(border).cgColor
        icon.contentTintColor = hovered ? Theme.green : Theme.color("faint")
        titleLabel.textColor = hovered ? Theme.color("ink") : Theme.color("faint")
        keycap.textColor = hovered ? Theme.green : Theme.color("faint")
    }
}

final class SidebarButton: NSView {
    var onClick: (() -> Void)?
    var isSelected = false { didSet { refresh() } }
    var hover = false { didSet { refresh() } }
    private let icon = NSImageView()
    private let label = NSTextField(labelWithString: "")
    private let shortcutLabel = NSTextField(labelWithString: "")
    private let bar = NSView()

    init(item: NavItem) {
        super.init(frame: .zero)
        wantsLayer = true
        layer?.cornerRadius = 9
        // 侧栏是自绘的 NSView，显式补上无障碍角色与标签，
        // 这样 VoiceOver 和自动化都能把它当按钮读。
        setAccessibilityElement(true)
        setAccessibilityRole(.button)
        setAccessibilityLabel(item.label)
        setAccessibilityHelp(item.id)
        label.stringValue = item.label
        label.font = Theme.font(12.5)
        label.textColor = Theme.color("ink")
        label.lineBreakMode = .byTruncatingTail
        label.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)

        let symbolImage = NSImage(systemSymbolName: item.symbol, accessibilityDescription: nil)
            ?? NSImage(systemSymbolName: "book.fill", accessibilityDescription: nil)
            ?? NSImage()
        icon.image = symbolImage
        icon.contentTintColor = Theme.color("muted")
        icon.translatesAutoresizingMaskIntoConstraints = false
        NSLayoutConstraint.activate([icon.widthAnchor.constraint(equalToConstant: 16), icon.heightAnchor.constraint(equalToConstant: 16)])

        shortcutLabel.stringValue = item.shortcut
        shortcutLabel.font = NSFont.monospacedSystemFont(ofSize: 10, weight: .medium)
        shortcutLabel.textColor = Theme.color("faint")
        shortcutLabel.alignment = .right
        shortcutLabel.isHidden = item.shortcut.isEmpty
        shortcutLabel.setContentHuggingPriority(.required, for: .horizontal)
        shortcutLabel.setContentCompressionResistancePriority(.required, for: .horizontal)

        bar.wantsLayer = true
        bar.layer?.cornerRadius = 1
        bar.translatesAutoresizingMaskIntoConstraints = false

        let spacer = NSView()
        spacer.setContentHuggingPriority(.defaultLow, for: .horizontal)

        setContentHuggingPriority(.defaultLow, for: .horizontal)
        let row = NSStackView(views: [icon, label, spacer, shortcutLabel])
        row.orientation = .horizontal
        row.alignment = .centerY
        row.distribution = .fill
        row.spacing = 9
        row.edgeInsets = NSEdgeInsets(top: 7, left: 12, bottom: 7, right: 10)
        row.translatesAutoresizingMaskIntoConstraints = false
        addSubview(row)
        addSubview(bar)
        NSLayoutConstraint.activate([
            row.leadingAnchor.constraint(equalTo: leadingAnchor),
            row.trailingAnchor.constraint(equalTo: trailingAnchor),
            row.topAnchor.constraint(equalTo: topAnchor),
            row.bottomAnchor.constraint(equalTo: bottomAnchor),
            bar.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 3),
            bar.topAnchor.constraint(equalTo: topAnchor, constant: 7),
            bar.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -7),
            bar.widthAnchor.constraint(equalToConstant: 2),
        ])
        refresh()
    }

    required init?(coder: NSCoder) { fatalError() }

    override func resetCursorRects() {
        super.resetCursorRects()
        addCursorRect(bounds, cursor: .pointingHand)
    }

    override func mouseDown(with event: NSEvent) {
        var inside = true
        let hit = bounds.insetBy(dx: -6, dy: -6)
        if let win = window {
            while let next = win.nextEvent(
                matching: [.leftMouseDragged, .leftMouseUp],
                until: .distantFuture,
                inMode: .eventTracking,
                dequeue: true
            ) {
                inside = hit.contains(convert(next.locationInWindow, from: nil))
                if next.type == .leftMouseUp { break }
            }
        }
        if inside { onClick?() }
    }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        refresh()
    }

    func applyTheme() {
        refresh()
    }

    @objc private func tapped() { onClick?() }

    override func accessibilityPerformPress() -> Bool {
        onClick?()
        return true
    }

    private func refresh() {
        layer?.backgroundColor = isSelected
            ? Theme.green.withAlphaComponent(0.16).cgColor
            : (hover ? Theme.color("navItemHover").cgColor : NSColor.clear.cgColor)
        label.font = Theme.font(12.5, isSelected ? .semibold : .regular)
        label.textColor = Theme.color("ink")
        icon.contentTintColor = isSelected ? Theme.green : Theme.color("muted")
        shortcutLabel.textColor = isSelected ? Theme.green.withAlphaComponent(0.85) : Theme.color("faint")
        bar.layer?.backgroundColor = (isSelected ? Theme.green : NSColor.clear).cgColor
        setAccessibilityValue(isSelected ? "已选中" : (hover ? "悬停" : nil))
    }
}

/// 侧栏底部渐隐：盖住被裁掉的分组，暗示“下面还能滚”。
/// 直接 draw 渐变，不走 CAGradientLayer —— 侧栏开了 masksToBounds，
/// 子层在滚动裁剪里不一定被合成，实测出现过 frame 正确但没画出来。
final class FadeMask: NSView {
    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        setAccessibilityElement(true)
        setAccessibilityRole(.group)
        setAccessibilityLabel("侧栏渐隐")
        setAccessibilityValue("显示")
    }

    required init?(coder: NSCoder) { fatalError() }

    /// 只做视觉遮罩，不能挡住最后一行的点击和悬停。
    override func hitTest(_ point: NSPoint) -> NSView? { nil }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        needsDisplay = true
    }

    override func draw(_ dirtyRect: NSRect) {
        // 角度 90 = 由下往上。底部实色盖住被裁的文字，往上渐隐。
        let base = Theme.resolved(Theme.color("panelSolid"))
        NSGradient(colorsAndLocations:
            (base, 0),
            (base.withAlphaComponent(0.82), 0.38),
            (base.withAlphaComponent(0), 1)
        )?.draw(in: bounds, angle: 90)
    }
}
