// 侧边栏：分组导航 + 品牌 + 主题切换。

import AppKit

struct NavItem {
    let id: String
    let label: String
    let symbol: String
}

struct NavGroup {
    let title: String
    let items: [NavItem]
}

enum Navigation {
    static let groups: [NavGroup] = [
        NavGroup(title: "控制台", items: [
            NavItem(id: "overview", label: "总览", symbol: "square.grid.2x2"),
            NavItem(id: "lifeos", label: "数字外脑", symbol: "sparkles.rectangle.stack"),
        ]),
        NavGroup(title: "运行", items: [
            NavItem(id: "ops", label: "运行控制", symbol: "power"),
            NavItem(id: "chats", label: "会话", symbol: "bubble.left.and.bubble.right"),
            NavItem(id: "recall", label: "撤回拦截", symbol: "arrow.uturn.backward"),
            NavItem(id: "memory", label: "记忆大脑", symbol: "brain"),
            NavItem(id: "docs", label: "文档理解", symbol: "doc.text"),
            NavItem(id: "trace", label: "上下文透视", symbol: "scope"),
            NavItem(id: "timeline", label: "时间轴", symbol: "clock.arrow.circlepath"),
        ]),
        NavGroup(title: "群聊", items: [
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
        ]),
        NavGroup(title: "语音与表情", items: [
            NavItem(id: "voice", label: "语音", symbol: "waveform"),
            NavItem(id: "stickers", label: "表情包", symbol: "face.smiling"),
        ]),
        NavGroup(title: "配置", items: [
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
        ]),
        NavGroup(title: "维护", items: [
            NavItem(id: "usage", label: "用量与花费", symbol: "chart.bar"),
            NavItem(id: "health", label: "配置体检", symbol: "stethoscope"),
            NavItem(id: "doctor", label: "启动自检", symbol: "checkmark.shield"),
            NavItem(id: "backups", label: "配置备份", symbol: "archivebox"),
            NavItem(id: "tasks", label: "后台任务", symbol: "gearshape.2"),
            NavItem(id: "schedule", label: "提醒", symbol: "bell"),
            NavItem(id: "media", label: "控制媒体", symbol: "photo.on.rectangle.angled"),
            NavItem(id: "export", label: "脱敏导出", symbol: "square.and.arrow.down"),
            NavItem(id: "journal", label: "每日归档", symbol: "book.closed"),
        ]),
    ]

    static let all: [NavItem] = groups.flatMap(\.items)

    static func item(_ id: String) -> NavItem? { all.first { $0.id == id } }
}

final class SidebarView: NSView {
    var onSelect: ((String) -> Void)?
    var onRestart: (() -> Void)?
    private let scroll = NSScrollView()
    private let stack = FillStack()
    private var buttons: [String: SidebarButton] = [:]
    private var groupHeaders: [(view: NSView, ids: [String])] = []
    private let versionLabel = NSTextField(labelWithString: "v—")
    private let themeControl = NSSegmentedControl(labels: ["浅", "深", "自动"], trackingMode: .selectOne, target: nil, action: nil)
    private var selected = "overview"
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
        brand.edgeInsets = NSEdgeInsets(top: 2, left: 4, bottom: 8, right: 4)

        stack.orientation = .vertical
        stack.alignment = .width
        stack.spacing = 1
        // 导航列表自己量高：NSScrollView 不会替 documentView 撑高度，
        // 之前把它上下都约束到 clip，结果整列被压成 0 宽、文字只剩 2px。
        let nav = ScrollPane(
            spacing: 1,
            insets: NSEdgeInsets(top: 0, left: 0, bottom: 8, right: 2),
            showScroller: false
        )
        nav.stack.orientation = .vertical
        nav.stack.alignment = .width
        nav.stack.distribution = .fill
        nav.stack.spacing = 1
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
                label.topAnchor.constraint(equalTo: wrap.topAnchor, constant: 9),
                label.bottomAnchor.constraint(equalTo: wrap.bottomAnchor, constant: -2),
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
        restart.font = Theme.font(11)

        themeControl.controlSize = .small
        themeControl.selectedSegment = 2
        themeControl.target = self
        themeControl.action = #selector(themeChanged)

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

            nav.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 8),
            nav.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -8),
            nav.topAnchor.constraint(equalTo: brand.bottomAnchor, constant: 6),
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
        applyColors()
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
        applyColors()
    }

    private func applyColors() {
        layer?.backgroundColor = Theme.color("panel").cgColor
        layer?.borderColor = Theme.color("lineStrong").cgColor
    }

    func setVersion(_ version: String) { versionLabel.stringValue = "v" + version }

    func setStatus(_ text: String, ok: Bool) {
        statusText.stringValue = text
        statusDot.setColor(ok ? Theme.green : Theme.color("warn"))
    }

    func select(_ id: String, notify: Bool = true) {
        selected = id
        for (key, button) in buttons { button.isSelected = key == id }
        if notify { onSelect?(id) }
    }

    /// 侧栏搜索：按名称过滤，隐藏空分组。输入为空时全部恢复。
    func filter(_ text: String) {
        let query = text.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        for (id, button) in buttons {
            let label = (Navigation.item(id)?.label ?? id).lowercased()
            button.isHidden = !query.isEmpty && !label.contains(query)
        }
        for header in groupHeaders {
            header.view.isHidden = header.ids.allSatisfy { buttons[$0]?.isHidden ?? false }
        }
        layoutSubtreeIfNeeded()
        updateFade()
    }

    /// 搜索框回车：跳到第一个命中的页面。
    func firstVisible() -> String? {
        Navigation.all.first { !(buttons[$0.id]?.isHidden ?? false) }?.id
    }

    /// 搜索命中多个时，优先跳到名称完全相同的那一项。
    func bestMatch(_ text: String) -> String? {
        let query = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !query.isEmpty else { return nil }
        if let exact = Navigation.all.first(where: { $0.label == query }) { return exact.id }
        return Navigation.all.first {
            !(buttons[$0.id]?.isHidden ?? false)
        }?.id
    }

    @objc private func restartTapped() { onRestart?() }

    @objc private func themeChanged() {
        let map: [NSAppearance.Name] = [.aqua, .darkAqua, .aqua]
        if themeControl.selectedSegment == 2 {
            NSApp.appearance = nil
        } else {
            NSApp.appearance = NSAppearance(named: map[themeControl.selectedSegment])
        }
    }
}

final class SidebarButton: NSView {
    var onClick: (() -> Void)?
    var isSelected = false { didSet { refresh() } }
    var hover = false { didSet { refresh() } }
    private let icon = NSImageView()
    private let label = NSTextField(labelWithString: "")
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
        icon.image = NSImage(systemSymbolName: item.symbol, accessibilityDescription: nil)
        icon.contentTintColor = Theme.color("muted")
        icon.translatesAutoresizingMaskIntoConstraints = false
        NSLayoutConstraint.activate([icon.widthAnchor.constraint(equalToConstant: 16), icon.heightAnchor.constraint(equalToConstant: 16)])
        bar.wantsLayer = true
        bar.layer?.cornerRadius = 1
        bar.translatesAutoresizingMaskIntoConstraints = false

        setContentHuggingPriority(.defaultLow, for: .horizontal)
        let row = NSStackView(views: [icon, label])
        row.orientation = .horizontal
        row.alignment = .centerY
        row.distribution = .fill
        row.spacing = 9
        row.edgeInsets = NSEdgeInsets(top: 6, left: 12, bottom: 6, right: 8)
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
        addGestureRecognizer(NSClickGestureRecognizer(target: self, action: #selector(tapped)))
        refresh()
    }

    required init?(coder: NSCoder) { fatalError() }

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
        icon.contentTintColor = isSelected ? Theme.green : Theme.color("muted")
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
