// 原生工作台容器（Wave 1B）：双栏会话、记忆与表情纠错馆、群聊工具合集、系统与实时日志。

import AppKit

enum Workspaces {
    static func chatsHub(_ context: PageContext, initialTab: Int = 0) -> NSView {
        ChatsHubView(context: context, initialTab: initialTab)
    }

    static func brainHub(_ context: PageContext, initialTab: Int = 0) -> NSView {
        BrainHubView(context: context, initialTab: initialTab)
    }

    static func stickerStudio(_ context: PageContext) -> NSView {
        StickerStudioView(context: context)
    }

    static func groupsHub(_ context: PageContext, initialSubpage: String? = nil) -> NSView {
        GroupsHubView(context: context, initialSubpage: initialSubpage)
    }

    static func systemHub(_ context: PageContext, initialTab: Int = 0) -> NSView {
        SystemHubView(context: context, initialTab: initialTab)
    }

    static func liveLogs(_ context: PageContext) -> NSView {
        LiveLogsView(context: context)
    }
}

// MARK: - 共享 UI 与数据工具

private var closureButtonTargetKey: UInt8 = 0

private final class ClosureButtonTarget: NSObject {
    private let handler: () -> Void

    init(_ handler: @escaping () -> Void) {
        self.handler = handler
    }

    @objc func fire() {
        handler()
    }
}

private func makeButton(
    _ title: String,
    kind: ActionButton.Kind = .normal,
    small: Bool = false,
    action: @escaping () -> Void
) -> ActionButton {
    let target = ClosureButtonTarget(action)
    let button = ActionButton(title, kind: kind, target: target, action: #selector(ClosureButtonTarget.fire))
    objc_setAssociatedObject(button, &closureButtonTargetKey, target, .OBJC_ASSOCIATION_RETAIN_NONATOMIC)
    if small {
        button.controlSize = .small
        button.font = Theme.font(11.5, .medium)
    }
    button.setContentHuggingPriority(.required, for: .horizontal)
    return button
}

private final class WorkspacePillButton: NSView {
    var onClick: (() -> Void)?
    var isActive: Bool { didSet { applyStyle() } }
    private let label = NSTextField(labelWithString: "")

    init(title: String, active: Bool = false) {
        self.isActive = active
        super.init(frame: .zero)
        wantsLayer = true
        layer?.cornerRadius = 11
        layer?.borderWidth = 1
        setContentHuggingPriority(.required, for: .horizontal)

        label.stringValue = title
        label.font = Theme.font(11.5, .medium)
        label.translatesAutoresizingMaskIntoConstraints = false
        addSubview(label)
        NSLayoutConstraint.activate([
            label.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 11),
            label.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -11),
            label.topAnchor.constraint(equalTo: topAnchor, constant: 5),
            label.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -5),
        ])
        applyStyle()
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
        applyStyle()
    }

    @objc private func tapped() {
        onClick?()
    }

    private func applyStyle() {
        if isActive {
            label.font = Theme.font(11.5, .semibold)
            label.textColor = Theme.resolved(Theme.green)
            layer?.backgroundColor = Theme.green.withAlphaComponent(0.16).cgColor
            layer?.borderColor = Theme.green.withAlphaComponent(0.45).cgColor
        } else {
            label.font = Theme.font(11.5, .medium)
            label.textColor = Theme.resolved(Theme.color("muted"))
            layer?.backgroundColor = Theme.resolved(Theme.color("panelSolid")).withAlphaComponent(0.55).cgColor
            layer?.borderColor = Theme.resolved(Theme.color("lineStrong")).cgColor
        }
    }
}

private final class WorkspaceGlassPanel: NSView {
    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        layer?.cornerRadius = 16
        layer?.borderWidth = 1
        applyColors()
    }

    required init?(coder: NSCoder) { fatalError() }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        applyColors()
    }

    private func applyColors() {
        layer?.backgroundColor = Theme.color("panel").cgColor
        layer?.borderColor = Theme.color("lineStrong").cgColor
    }
}

private enum WorkspaceUtil {
    static func compactPill(_ text: String, tint: NSColor) -> Pill {
        let pill = Pill(text: text, tint: tint)
        pill.setContentHuggingPriority(.required, for: .horizontal)
        return pill
    }

    static func wrappingLabel(_ text: String, size: CGFloat = 12, color: NSColor? = nil, selectable: Bool = false) -> NSTextField {
        let label = paragraph(text, size: size, color: color)
        label.preferredMaxLayoutWidth = 0
        label.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        label.isSelectable = selectable
        return label
    }

    static func queryEncoded(_ value: String) -> String {
        var allowed = CharacterSet.urlQueryAllowed
        allowed.remove(charactersIn: "&=+?#/:")
        return value.addingPercentEncoding(withAllowedCharacters: allowed) ?? value
    }

    static func refreshScroll(_ pane: ScrollPane) {
        pane.needsLayout = true
        pane.layoutSubtreeIfNeeded()
    }

    static func loadingCard(title: String, caption: String = "加载中") -> GlassCard {
        let card = GlassCard(title: title, caption: caption)
        let placeholder = NSStackView()
        placeholder.orientation = .vertical
        placeholder.alignment = .leading
        placeholder.spacing = 8
        for ratio: CGFloat in [0.56, 0.78, 0.42] {
            let bar = SkeletonBar()
            bar.translatesAutoresizingMaskIntoConstraints = false
            NSLayoutConstraint.activate([
                bar.widthAnchor.constraint(equalToConstant: 320 * ratio),
                bar.heightAnchor.constraint(equalToConstant: 10),
            ])
            placeholder.addArrangedSubview(bar)
        }
        card.content.addArrangedSubview(placeholder)
        card.content.addArrangedSubview(paragraph("正在拉取本地数据…", size: 11, color: Theme.color("faint")))
        return card
    }

    static func fetchMerged(api: APIClient, paths: [String], done: @escaping (JSON) -> Void) {
        guard !paths.isEmpty else {
            done([:])
            return
        }
        if paths.count == 1 {
            api.get(paths[0]) { result in
                switch result {
                case .success(let payload):
                    done(payload)
                case .failure(let error):
                    done(["ok": false, "error": error.localizedDescription])
                }
            }
            return
        }
        let group = DispatchGroup()
        let lock = NSLock()
        var buckets: [JSON] = []
        var successes = 0
        var firstError = ""
        for path in paths {
            group.enter()
            api.get(path) { result in
                lock.lock()
                defer { lock.unlock() }
                switch result {
                case .success(let payload):
                    successes += 1
                    buckets.append(payload)
                case .failure(let error):
                    if firstError.isEmpty { firstError = error.localizedDescription }
                }
                group.leave()
            }
        }
        group.notify(queue: .main) {
            var merged: JSON = [:]
            for bucket in buckets {
                for (key, value) in bucket where key != "ok" {
                    merged[key] = value
                }
            }
            if successes == 0 {
                merged["ok"] = false
                merged["error"] = firstError.isEmpty ? "接口暂不可用" : firstError
            } else if !firstError.isEmpty {
                merged["partial_error"] = firstError
            }
            done(merged)
        }
    }

    static func buildPayloadCards(title: String, payload: JSON, emptyText: String) -> [NSView] {
        if let error = payload["error"] as? String, !error.isEmpty, payload["ok"] as? Bool != true {
            let card = GlassCard(title: title, caption: "暂不可用")
            card.content.addArrangedSubview(EmptyView(error))
            return [card]
        }

        var cards: [NSView] = []

        if let text = payload["text"] as? String, !text.isEmpty {
            let card = GlassCard(title: title, caption: "\(text.count) 字")
            card.content.addArrangedSubview(wrappingLabel(String(text.prefix(6000)), size: 12, selectable: true))
            cards.append(card)
        }

        let items = list(payload["items"])
        if !items.isEmpty {
            let card = GlassCard(title: title, caption: "\(items.count) 项")
            for (index, item) in items.prefix(60).enumerated() {
                if index > 0 {
                    let sep = NSBox()
                    sep.boxType = .separator
                    card.content.addArrangedSubview(sep)
                }
                let head = Pages.firstText(item, ["title", "name", "question", "term", "key"])
                let detail = Pages.firstText(item, ["detail", "content", "text", "answer", "desc", "summary", "value", "url"])
                let meta = Pages.firstText(item, ["time", "updated", "when", "chat", "who", "level", "url"])
                let box = NSStackView()
                box.orientation = .vertical
                box.alignment = .leading
                box.spacing = 3
                if !head.isEmpty {
                    box.addArrangedSubview(heading(head, size: 12, weight: .medium))
                }
                if !detail.isEmpty {
                    box.addArrangedSubview(wrappingLabel(detail, size: 11.5, color: Theme.color("muted")))
                }
                if !meta.isEmpty && meta != detail {
                    box.addArrangedSubview(wrappingLabel(meta, size: 10.5, color: Theme.color("faint")))
                }
                if box.arrangedSubviews.isEmpty {
                    box.addArrangedSubview(wrappingLabel(Pages.compactJSON(item), size: 10.5, color: Theme.color("muted")))
                }
                card.content.addArrangedSubview(box)
            }
            cards.append(card)
        }

        let stats = dict(payload["stats"])
        if !stats.isEmpty {
            let card = GlassCard(title: title + " · 统计")
            for key in stats.keys.sorted() {
                card.content.addArrangedSubview(KeyValueRow(key: key, value: Pages.readable(stats[key])))
            }
            cards.append(card)
        }

        let nestedKeys = payload.keys.sorted().filter { key in
            guard let value = payload[key] as? JSON, !value.isEmpty else { return false }
            return !["stats", "today", "month", "total", "budget"].contains(key)
        }
        for key in nestedKeys {
            let nested = dict(payload[key])
            let card = GlassCard(title: title + " · " + key)
            var rows = 0
            for inner in nested.keys.sorted() {
                let value = nested[inner]
                if value is JSON || value is [Any] { continue }
                card.content.addArrangedSubview(KeyValueRow(key: inner, value: Pages.readable(value)))
                rows += 1
            }
            for inner in nested.keys.sorted() {
                if let array = nested[inner] as? [Any], !array.isEmpty {
                    card.content.addArrangedSubview(KeyValueRow(key: inner, value: "\(array.count) 项"))
                    rows += 1
                }
            }
            if rows > 0 { cards.append(card) }
        }

        for key in payload.keys.sorted() where key != "items" {
            guard let array = payload[key] as? [Any], !array.isEmpty else { continue }
            let listText = array.map { str($0) }.filter { !$0.isEmpty }
            guard listText.count == array.count else { continue }
            let card = GlassCard(title: title + " · " + key, caption: "\(listText.count) 项")
            for entry in listText.prefix(40) {
                card.content.addArrangedSubview(wrappingLabel(entry, size: 11.5))
            }
            cards.append(card)
        }

        let scalars = payload.filter { key, value in
            guard !["ok", "items", "text", "stats", "partial_error"].contains(key) else { return false }
            return !(value is [Any]) && !(value is JSON)
        }
        if !scalars.isEmpty {
            let card = GlassCard(title: title + " · 概览")
            for key in scalars.keys.sorted() {
                card.content.addArrangedSubview(KeyValueRow(key: key, value: Pages.readable(scalars[key])))
            }
            if !card.content.arrangedSubviews.isEmpty { cards.append(card) }
        }

        if cards.isEmpty {
            let card = GlassCard(title: title)
            card.content.addArrangedSubview(EmptyView(emptyText))
            cards.append(card)
        }
        return cards
    }
}

// MARK: - 1. 会话工作台（ChatsHub + 双栏实时会话）

final class ChatsHubView: NSView, RefreshableWorkspace {
    private let context: PageContext
    private let segmented: SegmentedTabBar
    private let bodyHost = NSView()
    private var splitView: ChatsSplitWorkspaceView?
    private var takeoverView: HumanTakeoverView?
    private var tabRequestToken = 0

    func selectTab(_ index: Int) {
        segmented.select(index, notify: true)
    }

    func refreshWorkspace(silent: Bool) {
        reloadActiveTab()
    }

    init(context: PageContext, initialTab: Int = 0) {
        self.context = context
        let clamped = max(0, min(4, initialTab))
        self.segmented = SegmentedTabBar(
            labels: ["实时会话（双栏）", "人工介入 · 快捷回复", "撤回拦截", "上下文透视", "时间轴"],
            selected: clamped
        )
        super.init(frame: .zero)

        segmented.onSelect = { [weak self] idx in
            self?.renderTab(idx)
        }

        let refreshBtn = makeButton("刷新当前页", small: true) { [weak self] in
            self?.reloadActiveTab()
        }

        let topBar = NSStackView(views: [segmented, Pages.flexSpacer(), refreshBtn])
        topBar.orientation = .horizontal
        topBar.alignment = .centerY
        topBar.spacing = 10
        topBar.translatesAutoresizingMaskIntoConstraints = false

        bodyHost.translatesAutoresizingMaskIntoConstraints = false

        addSubview(topBar)
        addSubview(bodyHost)
        NSLayoutConstraint.activate([
            topBar.leadingAnchor.constraint(equalTo: leadingAnchor),
            topBar.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -34),
            topBar.topAnchor.constraint(equalTo: topAnchor, constant: 2),

            bodyHost.leadingAnchor.constraint(equalTo: leadingAnchor),
            bodyHost.trailingAnchor.constraint(equalTo: trailingAnchor),
            bodyHost.topAnchor.constraint(equalTo: topBar.bottomAnchor, constant: 12),
            bodyHost.bottomAnchor.constraint(equalTo: bottomAnchor),
        ])

        renderTab(clamped)
    }

    required init?(coder: NSCoder) { fatalError() }

    @objc private func tabChanged() {
        renderTab(segmented.selectedSegment)
    }

    private func reloadActiveTab() {
        let idx = segmented.selectedSegment
        if idx == 0 {
            splitView?.reloadChats()
        } else if idx == 1 {
            takeoverView?.loadTakeoverState(preserveSelection: true)
        } else {
            renderTab(idx)
        }
    }

    private func host(_ child: NSView) {
        if child.superview !== bodyHost {
            child.translatesAutoresizingMaskIntoConstraints = false
            bodyHost.addSubview(child)
            NSLayoutConstraint.activate([
                child.leadingAnchor.constraint(equalTo: bodyHost.leadingAnchor),
                child.trailingAnchor.constraint(equalTo: bodyHost.trailingAnchor),
                child.topAnchor.constraint(equalTo: bodyHost.topAnchor),
                child.bottomAnchor.constraint(equalTo: bodyHost.bottomAnchor),
            ])
        }
        for sub in bodyHost.subviews {
            if sub === child {
                sub.isHidden = false
            } else if sub === splitView || sub === takeoverView {
                // 保留实时会话与人工接管台常驻，0ms 瞬切不丢草稿和滚动位置
                sub.isHidden = true
            } else {
                sub.removeFromSuperview()
            }
        }
    }

    private func renderTab(_ index: Int) {
        tabRequestToken += 1
        let token = tabRequestToken

        if index == 0 {
            let split = splitView ?? ChatsSplitWorkspaceView(context: context)
            splitView = split
            host(split)
            return
        }

        if index == 1 {
            let isNew = (takeoverView == nil)
            let tv = takeoverView ?? HumanTakeoverView(context: context)
            takeoverView = tv
            host(tv)
            if !isNew {
                tv.loadTakeoverState(preserveSelection: true)
            }
            return
        }

        let column = ScrollColumn()
        let titles = ["实时会话", "人工介入 · 快捷回复", "撤回拦截", "上下文透视", "时间轴"]
        let title = titles[max(0, min(index, titles.count - 1))]
        column.set([WorkspaceUtil.loadingCard(title: title)])
        host(column)

        switch index {
        case 2:
            context.store.api.get("/api/replay") { [weak self, weak column] result in
                guard let self, let column, self.tabRequestToken == token else { return }
                switch result {
                case .success(let payload):
                    column.set(self.buildReplayCards(payload))
                case .failure(let error):
                    let card = GlassCard(title: "撤回拦截", caption: "加载失败")
                    card.content.addArrangedSubview(EmptyView(error.localizedDescription))
                    column.set([card])
                }
                WorkspaceUtil.refreshScroll(column)
            }
        case 3:
            context.store.api.get("/api/trace") { [weak self, weak column] result in
                guard let self, let column, self.tabRequestToken == token else { return }
                switch result {
                case .success(let payload):
                    column.set(WorkspaceUtil.buildPayloadCards(
                        title: "上下文透视",
                        payload: payload,
                        emptyText: "还没有上下文透视记录。bot 回复一轮对话后会自动记录所用的上下文。"
                    ))
                case .failure(let error):
                    let card = GlassCard(title: "上下文透视", caption: "加载失败")
                    card.content.addArrangedSubview(EmptyView(error.localizedDescription))
                    column.set([card])
                }
                WorkspaceUtil.refreshScroll(column)
            }
        default:
            WorkspaceUtil.fetchMerged(api: context.store.api, paths: ["/api/timeline/bounds", "/api/replay"]) { [weak self, weak column] payload in
                guard let self, let column, self.tabRequestToken == token else { return }
                column.set(self.buildTimelineCards(payload))
                WorkspaceUtil.refreshScroll(column)
            }
        }
    }

    private func buildReplayCards(_ payload: JSON) -> [NSView] {
        if let error = payload["error"] as? String, !error.isEmpty, payload["ok"] as? Bool != true {
            let card = GlassCard(title: "撤回拦截与回放", caption: "暂不可用")
            card.content.addArrangedSubview(EmptyView(error))
            return [card]
        }
        let stats = dict(payload["stats"])
        let head = GlassCard(title: "撤回拦截与回放", caption: str(payload["since_label"]))
        head.content.addArrangedSubview(KeyValueRow(key: "消息总数", value: "\(int(stats["messages"]))"))
        head.content.addArrangedSubview(KeyValueRow(key: "挑出重点", value: "\(int(stats["picked"]))"))
        head.content.addArrangedSubview(KeyValueRow(key: "未回复", value: "\(int(stats["unanswered"]))"))
        let text = str(payload["text"])
        let body = GlassCard(title: "拦截与回放正文", caption: "\(text.count) 字")
        if text.isEmpty {
            body.content.addArrangedSubview(EmptyView("这段时间还没有撤回或可回放的记录。"))
        } else {
            body.content.addArrangedSubview(WorkspaceUtil.wrappingLabel(String(text.prefix(6000)), size: 12, selectable: true))
        }
        return [head, body]
    }

    private func buildTimelineCards(_ payload: JSON) -> [NSView] {
        var cards: [NSView] = []
        let count = int(payload["count"])
        let boundsCard = GlassCard(title: "会话时间轴", caption: "\(count) 条")
        if count == 0 {
            boundsCard.content.addArrangedSubview(EmptyView("还没有可按时间回放的消息记录。"))
        } else {
            boundsCard.content.addArrangedSubview(KeyValueRow(key: "最早记录", value: clock(payload["min"])))
            boundsCard.content.addArrangedSubview(KeyValueRow(key: "最新记录", value: clock(payload["max"])))
        }
        cards.append(boundsCard)
        let text = str(payload["text"])
        if !text.isEmpty {
            let summary = GlassCard(title: "最近回放片段", caption: "\(text.count) 字")
            summary.content.addArrangedSubview(WorkspaceUtil.wrappingLabel(String(text.prefix(4000)), size: 12, selectable: true))
            cards.append(summary)
        }
        return cards
    }
}

final class ChatsSplitWorkspaceView: NSView {
    private let context: PageContext
    private let searchField = NSSearchField()
    private let listCountLabel = NSTextField(labelWithString: "加载中…")
    private let chatListPane = ScrollPane(
        spacing: 4,
        insets: NSEdgeInsets(top: 6, left: 6, bottom: 10, right: 6),
        showScroller: true
    )

    private let detailTitleLabel = heading("请选择一个会话", size: 14, weight: .semibold)
    private let detailKeyLabel = NSTextField(labelWithString: "从左侧列表选择群聊或好友")
    private let detailCountLabel = NSTextField(labelWithString: "")
    private let messagePane = ScrollPane(
        spacing: 8,
        insets: NSEdgeInsets(top: 10, left: 12, bottom: 16, right: 12),
        showScroller: true
    )

    private var allChats: [JSON] = []
    private var rowViews: [String: ChatListRowView] = [:]
    private var selectedKey: String?
    private var selectedName: String = ""
    private var messageRequestToken = 0

    init(context: PageContext) {
        self.context = context
        super.init(frame: .zero)

        let leftPanel = WorkspaceGlassPanel()
        leftPanel.translatesAutoresizingMaskIntoConstraints = false

        searchField.placeholderString = "筛选群名或好友…"
        searchField.font = Theme.font(12)
        searchField.controlSize = .regular
        searchField.target = self
        searchField.action = #selector(filterChanged)
        searchField.delegate = self
        searchField.translatesAutoresizingMaskIntoConstraints = false

        listCountLabel.font = Theme.font(10.5)
        listCountLabel.textColor = Theme.color("faint")
        listCountLabel.translatesAutoresizingMaskIntoConstraints = false

        let leftDivider = NSBox()
        leftDivider.boxType = .separator
        leftDivider.translatesAutoresizingMaskIntoConstraints = false

        chatListPane.translatesAutoresizingMaskIntoConstraints = false

        leftPanel.addSubview(searchField)
        leftPanel.addSubview(listCountLabel)
        leftPanel.addSubview(leftDivider)
        leftPanel.addSubview(chatListPane)
        NSLayoutConstraint.activate([
            searchField.leadingAnchor.constraint(equalTo: leftPanel.leadingAnchor, constant: 10),
            searchField.trailingAnchor.constraint(equalTo: leftPanel.trailingAnchor, constant: -10),
            searchField.topAnchor.constraint(equalTo: leftPanel.topAnchor, constant: 10),

            listCountLabel.leadingAnchor.constraint(equalTo: leftPanel.leadingAnchor, constant: 12),
            listCountLabel.trailingAnchor.constraint(equalTo: leftPanel.trailingAnchor, constant: -12),
            listCountLabel.topAnchor.constraint(equalTo: searchField.bottomAnchor, constant: 6),

            leftDivider.leadingAnchor.constraint(equalTo: leftPanel.leadingAnchor),
            leftDivider.trailingAnchor.constraint(equalTo: leftPanel.trailingAnchor),
            leftDivider.topAnchor.constraint(equalTo: listCountLabel.bottomAnchor, constant: 8),
            leftDivider.heightAnchor.constraint(equalToConstant: 1),

            chatListPane.leadingAnchor.constraint(equalTo: leftPanel.leadingAnchor),
            chatListPane.trailingAnchor.constraint(equalTo: leftPanel.trailingAnchor),
            chatListPane.topAnchor.constraint(equalTo: leftDivider.bottomAnchor),
            chatListPane.bottomAnchor.constraint(equalTo: leftPanel.bottomAnchor),
        ])

        let rightPanel = WorkspaceGlassPanel()
        rightPanel.translatesAutoresizingMaskIntoConstraints = false

        detailTitleLabel.lineBreakMode = .byTruncatingTail
        detailTitleLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        detailKeyLabel.font = NSFont.monospacedSystemFont(ofSize: 10.5, weight: .regular)
        detailKeyLabel.textColor = Theme.color("faint")
        detailKeyLabel.lineBreakMode = .byTruncatingMiddle
        detailKeyLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        detailCountLabel.font = Theme.font(10.5)
        detailCountLabel.textColor = Theme.color("faint")
        detailCountLabel.setContentHuggingPriority(.required, for: .horizontal)

        let titleStack = NSStackView(views: [detailTitleLabel, detailKeyLabel])
        titleStack.orientation = .vertical
        titleStack.alignment = .leading
        titleStack.spacing = 2

        let refreshChatBtn = makeButton("刷新聊天", small: true) { [weak self] in
            self?.refreshSelectedChat()
        }
        let promptsBtn = makeButton("分群人设", small: true) { [weak self] in
            self?.context.navigate("prompts")
        }

        let headerRow = NSStackView(views: [titleStack, Pages.flexSpacer(), detailCountLabel, refreshChatBtn, promptsBtn])
        headerRow.orientation = .horizontal
        headerRow.alignment = .centerY
        headerRow.spacing = 8
        headerRow.translatesAutoresizingMaskIntoConstraints = false

        let rightDivider = NSBox()
        rightDivider.boxType = .separator
        rightDivider.translatesAutoresizingMaskIntoConstraints = false

        messagePane.translatesAutoresizingMaskIntoConstraints = false

        rightPanel.addSubview(headerRow)
        rightPanel.addSubview(rightDivider)
        rightPanel.addSubview(messagePane)
        NSLayoutConstraint.activate([
            headerRow.leadingAnchor.constraint(equalTo: rightPanel.leadingAnchor, constant: 14),
            headerRow.trailingAnchor.constraint(equalTo: rightPanel.trailingAnchor, constant: -14),
            headerRow.topAnchor.constraint(equalTo: rightPanel.topAnchor, constant: 11),

            rightDivider.leadingAnchor.constraint(equalTo: rightPanel.leadingAnchor),
            rightDivider.trailingAnchor.constraint(equalTo: rightPanel.trailingAnchor),
            rightDivider.topAnchor.constraint(equalTo: headerRow.bottomAnchor, constant: 10),
            rightDivider.heightAnchor.constraint(equalToConstant: 1),

            messagePane.leadingAnchor.constraint(equalTo: rightPanel.leadingAnchor),
            messagePane.trailingAnchor.constraint(equalTo: rightPanel.trailingAnchor),
            messagePane.topAnchor.constraint(equalTo: rightDivider.bottomAnchor),
            messagePane.bottomAnchor.constraint(equalTo: rightPanel.bottomAnchor),
        ])

        addSubview(leftPanel)
        addSubview(rightPanel)
        NSLayoutConstraint.activate([
            leftPanel.leadingAnchor.constraint(equalTo: leadingAnchor),
            leftPanel.topAnchor.constraint(equalTo: topAnchor),
            leftPanel.bottomAnchor.constraint(equalTo: bottomAnchor),
            leftPanel.widthAnchor.constraint(equalToConstant: 250),

            rightPanel.leadingAnchor.constraint(equalTo: leftPanel.trailingAnchor, constant: 12),
            rightPanel.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -34),
            rightPanel.topAnchor.constraint(equalTo: topAnchor),
            rightPanel.bottomAnchor.constraint(equalTo: bottomAnchor),
        ])

        showMessagePlaceholder("请在左侧选择一个会话查看实时消息。")

        let cached = list(context.store.page?["items"])
        if !cached.isEmpty {
            applyChats(cached)
        } else {
            reloadChats()
        }
    }

    required init?(coder: NSCoder) { fatalError() }

    func reloadChats() {
        listCountLabel.stringValue = "刷新会话中…"
        context.store.api.get("/api/chats") { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(let payload):
                self.applyChats(list(payload["items"]))
            case .failure(let error):
                self.listCountLabel.stringValue = "加载失败"
                self.chatListPane.set([EmptyView(error.localizedDescription)])
                WorkspaceUtil.refreshScroll(self.chatListPane)
            }
        }
    }

    private func applyChats(_ items: [JSON]) {
        allChats = items
        rebuildChatList()
        if selectedKey == nil, let first = items.first {
            let key = str(first["key"])
            if !key.isEmpty {
                selectChat(first)
            }
        } else if let current = selectedKey, let match = items.first(where: { str($0["key"]) == current }) {
            selectChat(match)
        }
    }

    @objc private func filterChanged() {
        rebuildChatList()
    }

    private func rebuildChatList() {
        let query = searchField.stringValue
            .trimmingCharacters(in: .whitespacesAndNewlines)
            .lowercased()

        let filtered = allChats.filter { item in
            guard !query.isEmpty else { return true }
            let name = str(item["name"]).lowercased()
            let key = str(item["key"]).lowercased()
            return name.contains(query) || key.contains(query)
        }

        if query.isEmpty {
            listCountLabel.stringValue = "共 \(allChats.count) 个会话"
        } else {
            listCountLabel.stringValue = "匹配 \(filtered.count) / \(allChats.count) 个会话"
        }

        rowViews.removeAll()
        if filtered.isEmpty {
            let text = allChats.isEmpty ? "还没有会话记录。bot 收到消息后会出现在这里。" : "没有匹配的群名或好友。"
            chatListPane.set([EmptyView(text)])
            WorkspaceUtil.refreshScroll(chatListPane)
            return
        }

        var views: [NSView] = []
        for item in filtered {
            let key = str(item["key"])
            let row = ChatListRowView(item: item, selected: key == selectedKey)
            row.onSelect = { [weak self] in
                self?.selectChat(item)
            }
            rowViews[key] = row
            views.append(row)
        }
        chatListPane.set(views)
        WorkspaceUtil.refreshScroll(chatListPane)
    }

    private func selectChat(_ item: JSON) {
        let key = str(item["key"])
        guard !key.isEmpty else { return }
        let name = str(item["name"]).isEmpty ? key : str(item["name"])
        selectedKey = key
        selectedName = name
        for (rowKey, row) in rowViews {
            row.isSelected = (rowKey == key)
        }
        detailTitleLabel.stringValue = name
        detailKeyLabel.stringValue = key
        loadMessages(for: key)
    }

    private func refreshSelectedChat() {
        guard let key = selectedKey, !key.isEmpty else {
            reloadChats()
            return
        }
        loadMessages(for: key)
    }

    private func showMessagePlaceholder(_ text: String) {
        detailCountLabel.stringValue = ""
        messagePane.set([EmptyView(text)])
        WorkspaceUtil.refreshScroll(messagePane)
    }

    private func loadMessages(for key: String) {
        messageRequestToken += 1
        let token = messageRequestToken
        detailCountLabel.stringValue = "加载中…"
        showMessagePlaceholder("正在加载「\(selectedName)」的消息记录…")

        let encoded = WorkspaceUtil.queryEncoded(key)
        context.store.api.get("/api/chat?key=\(encoded)&limit=80") { [weak self] result in
            guard let self, self.messageRequestToken == token else { return }
            switch result {
            case .success(let payload):
                let items = list(payload["items"])
                self.renderMessages(items)
            case .failure(let error):
                self.detailCountLabel.stringValue = "加载失败"
                self.messagePane.set([EmptyView(error.localizedDescription)])
                WorkspaceUtil.refreshScroll(self.messagePane)
            }
        }
    }

    private func renderMessages(_ items: [JSON]) {
        detailCountLabel.stringValue = "\(items.count) 条消息"
        if items.isEmpty {
            messagePane.set([EmptyView("该会话暂时还没有可显示的聊天记录。")])
            WorkspaceUtil.refreshScroll(messagePane)
            return
        }

        let rows = items.map { ChatMessageRowView(item: $0) }
        messagePane.set(rows)
        WorkspaceUtil.refreshScroll(messagePane)

        // 自动滚到最新消息底部
        if let doc = messagePane.scroll.documentView {
            let maxY = max(0, doc.frame.height - messagePane.scroll.contentSize.height)
            messagePane.scroll.contentView.scroll(to: NSPoint(x: 0, y: maxY))
            messagePane.scroll.reflectScrolledClipView(messagePane.scroll.contentView)
        }
    }
}

extension ChatsSplitWorkspaceView: NSSearchFieldDelegate {
    func controlTextDidChange(_ notification: Notification) {
        rebuildChatList()
    }
}

private final class ChatListRowView: NSView {
    var onSelect: (() -> Void)?
    var isSelected: Bool { didSet { applyStyle() } }

    private let titleLabel = NSTextField(labelWithString: "")
    private let metaLabel = NSTextField(labelWithString: "")
    private let bar = NSView()

    init(item: JSON, selected: Bool) {
        self.isSelected = selected
        super.init(frame: .zero)
        wantsLayer = true
        layer?.cornerRadius = 10

        let key = str(item["key"])
        let name = str(item["name"]).isEmpty ? key : str(item["name"])
        let rawType = str(item["chat_type"]).isEmpty ? str(item["kind"]) : str(item["chat_type"])
        let isGroup = rawType == "group" || key.hasPrefix("group:")
        let count = int(item["count"])
        let lastTs = item["last_ts"] ?? item["updated"]

        titleLabel.stringValue = name
        titleLabel.font = Theme.font(12, selected ? .semibold : .medium)
        titleLabel.textColor = Theme.color("ink")
        titleLabel.lineBreakMode = .byTruncatingTail
        titleLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)

        let typePill = WorkspaceUtil.compactPill(isGroup ? "群" : "私聊", tint: isGroup ? Theme.green : Theme.color("muted"))

        var metaParts: [String] = []
        if count > 0 {
            metaParts.append("\(count) 条")
        }
        let timeText = num(lastTs) > 1000 ? clock(lastTs) : str(item["last"])
        if !timeText.isEmpty && timeText != "—" {
            metaParts.append(timeText)
        }
        metaLabel.stringValue = metaParts.isEmpty ? key : metaParts.joined(separator: " · ")
        metaLabel.font = Theme.font(10)
        metaLabel.textColor = Theme.color("faint")
        metaLabel.lineBreakMode = .byTruncatingTail
        metaLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)

        let topRow = NSStackView(views: [titleLabel, Pages.flexSpacer(), typePill])
        topRow.orientation = .horizontal
        topRow.alignment = .centerY
        topRow.spacing = 6

        let stack = NSStackView(views: [topRow, metaLabel])
        stack.orientation = .vertical
        stack.alignment = .width
        stack.spacing = 3
        stack.edgeInsets = NSEdgeInsets(top: 7, left: 10, bottom: 7, right: 8)
        stack.translatesAutoresizingMaskIntoConstraints = false

        bar.wantsLayer = true
        bar.layer?.cornerRadius = 1
        bar.translatesAutoresizingMaskIntoConstraints = false

        addSubview(stack)
        addSubview(bar)
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: leadingAnchor),
            stack.trailingAnchor.constraint(equalTo: trailingAnchor),
            stack.topAnchor.constraint(equalTo: topAnchor),
            stack.bottomAnchor.constraint(equalTo: bottomAnchor),

            bar.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 2),
            bar.topAnchor.constraint(equalTo: topAnchor, constant: 8),
            bar.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -8),
            bar.widthAnchor.constraint(equalToConstant: 2.5),
        ])

        addGestureRecognizer(NSClickGestureRecognizer(target: self, action: #selector(clicked)))
        applyStyle()
    }

    required init?(coder: NSCoder) { fatalError() }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        applyStyle()
    }

    @objc private func clicked() {
        onSelect?()
    }

    private func applyStyle() {
        layer?.backgroundColor = isSelected
            ? Theme.green.withAlphaComponent(0.16).cgColor
            : NSColor.clear.cgColor
        bar.layer?.backgroundColor = (isSelected ? Theme.green : NSColor.clear).cgColor
        titleLabel.font = Theme.font(12, isSelected ? .semibold : .medium)
    }
}

private final class ChatMessageRowView: NSView {
    private let isAssistant: Bool

    init(item: JSON) {
        let role = str(item["role"]).lowercased()
        let senderRaw = Pages.firstText(item, ["sender", "sender_name", "name", "from"])
        self.isAssistant = (role == "assistant" || role == "bot" || senderRaw.lowercased() == "bot")
        super.init(frame: .zero)

        wantsLayer = true
        layer?.cornerRadius = 12
        layer?.borderWidth = 1

        let senderName = senderRaw.isEmpty ? (isAssistant ? "机器人" : "对方") : senderRaw
        let senderLabel = NSTextField(labelWithString: senderName)
        senderLabel.font = Theme.font(12, .semibold)
        senderLabel.textColor = isAssistant ? Theme.resolved(Theme.green) : Theme.resolved(Theme.color("ink"))

        let timeLabel = NSTextField(labelWithString: clock(item["ts"]))
        timeLabel.font = Theme.font(10.5)
        timeLabel.textColor = Theme.color("faint")
        timeLabel.setContentHuggingPriority(.required, for: .horizontal)

        var headerViews: [NSView] = [senderLabel]
        if isAssistant {
            headerViews.append(WorkspaceUtil.compactPill("Bot", tint: Theme.green))
        }
        headerViews.append(Pages.flexSpacer())
        headerViews.append(timeLabel)

        let headRow = NSStackView(views: headerViews)
        headRow.orientation = .horizontal
        headRow.alignment = .centerY
        headRow.spacing = 6

        let bodyText = Pages.firstText(item, ["text", "content", "message"])
        let bodyLabel = WorkspaceUtil.wrappingLabel(
            bodyText.isEmpty ? "（空消息）" : bodyText,
            size: 12,
            color: Theme.color("ink"),
            selectable: true
        )

        let stack = NSStackView(views: [headRow, bodyLabel])
        stack.orientation = .vertical
        stack.alignment = .width
        stack.spacing = 4
        stack.translatesAutoresizingMaskIntoConstraints = false

        addSubview(stack)
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 12),
            stack.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -12),
            stack.topAnchor.constraint(equalTo: topAnchor, constant: 9),
            stack.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -9),
        ])

        applyColors()
    }

    required init?(coder: NSCoder) { fatalError() }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        applyColors()
    }

    private func applyColors() {
        if isAssistant {
            layer?.backgroundColor = Theme.green.withAlphaComponent(0.08).cgColor
            layer?.borderColor = Theme.green.withAlphaComponent(0.24).cgColor
        } else {
            layer?.backgroundColor = Theme.resolved(Theme.color("panelSolid")).withAlphaComponent(0.65).cgColor
            layer?.borderColor = Theme.resolved(Theme.color("line")).cgColor
        }
    }
}

// MARK: - 2. 记忆与外脑工作台（BrainHub + 表情包纠错馆）

private final class BrainHubView: NSView {
    private let context: PageContext
    private let segmented: SegmentedTabBar
    private let bodyHost = NSView()
    private var tabRequestToken = 0

    init(context: PageContext, initialTab: Int) {
        self.context = context
        let clamped = max(0, min(4, initialTab))
        self.segmented = SegmentedTabBar(
            labels: ["记忆大脑", "人物图谱", "表情包纠错馆", "知识库与链接", "文档与语音"],
            selected: clamped
        )
        super.init(frame: .zero)

        segmented.onSelect = { [weak self] idx in
            self?.renderTab(idx)
        }

        let refreshBtn = makeButton("刷新", small: true) { [weak self] in
            guard let self else { return }
            self.renderTab(self.segmented.selectedSegment)
        }

        let topBar = NSStackView(views: [segmented, Pages.flexSpacer(), refreshBtn])
        topBar.orientation = .horizontal
        topBar.alignment = .centerY
        topBar.spacing = 10
        topBar.translatesAutoresizingMaskIntoConstraints = false

        bodyHost.translatesAutoresizingMaskIntoConstraints = false

        addSubview(topBar)
        addSubview(bodyHost)
        NSLayoutConstraint.activate([
            topBar.leadingAnchor.constraint(equalTo: leadingAnchor),
            topBar.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -34),
            topBar.topAnchor.constraint(equalTo: topAnchor, constant: 2),

            bodyHost.leadingAnchor.constraint(equalTo: leadingAnchor),
            bodyHost.trailingAnchor.constraint(equalTo: trailingAnchor),
            bodyHost.topAnchor.constraint(equalTo: topBar.bottomAnchor, constant: 12),
            bodyHost.bottomAnchor.constraint(equalTo: bottomAnchor),
        ])

        renderTab(clamped)
    }

    required init?(coder: NSCoder) { fatalError() }

    @objc private func tabChanged() {
        renderTab(segmented.selectedSegment)
    }

    private func host(_ child: NSView) {
        bodyHost.subviews.forEach { $0.removeFromSuperview() }
        child.translatesAutoresizingMaskIntoConstraints = false
        bodyHost.addSubview(child)
        NSLayoutConstraint.activate([
            child.leadingAnchor.constraint(equalTo: bodyHost.leadingAnchor),
            child.trailingAnchor.constraint(equalTo: bodyHost.trailingAnchor),
            child.topAnchor.constraint(equalTo: bodyHost.topAnchor),
            child.bottomAnchor.constraint(equalTo: bodyHost.bottomAnchor),
        ])
    }

    private func renderTab(_ index: Int) {
        tabRequestToken += 1
        let token = tabRequestToken

        if index == 2 {
            host(Workspaces.stickerStudio(context))
            return
        }

        let column = ScrollColumn()
        host(column)

        switch index {
        case 0:
            renderMemoryTab(into: column, token: token)
        case 1:
            renderPeopleTab(into: column, token: token)
        case 3:
            renderKnowledgeLinksTab(into: column, token: token)
        default:
            renderDocsMediaTab(into: column, token: token)
        }
    }

    private func renderMemoryTab(into column: ScrollColumn, token: Int) {
        let initialBrain = dict(context.store.state["brain"])
        let initialMemory = dict(context.store.state["memory"])
        let initialFacts = list(dict(context.store.state["facts"])["items"])
        column.set(buildMemoryCards(brain: initialBrain, memory: initialMemory, facts: initialFacts))
        WorkspaceUtil.refreshScroll(column)

        let group = DispatchGroup()
        var latestBrain = initialBrain
        var latestFacts = initialFacts
        group.enter()
        context.store.api.get("/api/brain") { result in
            if case .success(let payload) = result { latestBrain = payload }
            group.leave()
        }
        group.enter()
        context.store.api.get("/api/facts") { result in
            if case .success(let payload) = result { latestFacts = list(payload["items"]) }
            group.leave()
        }
        group.notify(queue: .main) { [weak self, weak column] in
            guard let self, let column, self.tabRequestToken == token else { return }
            column.set(self.buildMemoryCards(brain: latestBrain, memory: initialMemory, facts: latestFacts))
            WorkspaceUtil.refreshScroll(column)
        }
    }

    private func buildMemoryCards(brain: JSON, memory: JSON, facts: [JSON]) -> [NSView] {
        let stats = dict(brain["stats"])
        let tiles = NSStackView(views: [
            StatTile(name: "记忆条目", value: "\(int(stats["total"]))", accent: true),
            StatTile(name: "图片档案", value: "\(int(stats["images"]))"),
            StatTile(name: "语音档案", value: "\(int(stats["voices"]))"),
            StatTile(name: "占用空间", value: bytes(stats["bytes"])),
        ])
        tiles.orientation = .horizontal
        tiles.distribution = .fillEqually
        tiles.spacing = 10

        var cards: [NSView] = [tiles]

        let digestCard = GlassCard(title: "记忆摘要与条目", caption: "\(int(memory["count"])) 条")
        let digest = str(memory["digest"])
        let memItems = list(memory["items"])
        if !digest.isEmpty {
            digestCard.content.addArrangedSubview(WorkspaceUtil.wrappingLabel(digest, size: 12, selectable: true))
        }
        if !memItems.isEmpty {
            for item in memItems.prefix(20) {
                let text = Pages.firstText(item, ["text", "content", "summary", "value"])
                let who = Pages.firstText(item, ["who", "chat", "key", "title"])
                if !who.isEmpty && !text.isEmpty {
                    digestCard.content.addArrangedSubview(KeyValueRow(key: who, value: text))
                } else if !text.isEmpty {
                    digestCard.content.addArrangedSubview(WorkspaceUtil.wrappingLabel(text, size: 11.5))
                }
            }
        }
        if digest.isEmpty && memItems.isEmpty {
            digestCard.content.addArrangedSubview(EmptyView("还没有沉淀长期记忆摘要。持续对话后会自动归纳。"))
        }
        cards.append(digestCard)

        let factsCard = GlassCard(title: "事实卡汇总", caption: "\(facts.count) 条")
        if facts.isEmpty {
            factsCard.content.addArrangedSubview(EmptyView("聊到「我住在…」「我不吃…」等个人信息时会自动记录。"))
        } else {
            for fact in facts.prefix(20) {
                let key = Pages.firstText(fact, ["who", "person", "subject", "key"])
                let val = Pages.firstText(fact, ["value", "fact", "text", "detail"])
                factsCard.content.addArrangedSubview(KeyValueRow(key: key.isEmpty ? "事实" : key, value: val))
            }
        }
        cards.append(factsCard)
        return cards
    }

    private func renderPeopleTab(into column: ScrollColumn, token: Int) {
        column.set([WorkspaceUtil.loadingCard(title: "人物图谱")])
        context.store.api.get("/api/lifeos") { [weak self, weak column] result in
            guard let self, let column, self.tabRequestToken == token else { return }
            switch result {
            case .success(let payload):
                let people = list(payload["people"])
                let card = GlassCard(title: "人物图谱", caption: "\(people.count) 位联系人")
                if people.isEmpty {
                    card.content.addArrangedSubview(EmptyView("还没有建立人物记忆图谱。持续对话后会自动沉淀人物事实、变化与承诺。"))
                } else {
                    for person in people.prefix(30) {
                        let name = str(person["person"])
                        let factsCount = int(person["facts_count"])
                        let changesCount = int(person["changes_count"])
                        let commitmentsCount = int(person["commitments_count"])
                        let row = NSStackView(views: [
                            heading(name.isEmpty ? "未命名" : name, size: 12.5, weight: .medium),
                            Pages.flexSpacer(),
                            WorkspaceUtil.compactPill("事实 \(factsCount)", tint: Theme.green),
                            WorkspaceUtil.compactPill("变化 \(changesCount)", tint: changesCount > 0 ? Theme.color("warn") : Theme.color("muted")),
                            WorkspaceUtil.compactPill("承诺 \(commitmentsCount)", tint: commitmentsCount > 0 ? Theme.color("ok") : Theme.color("faint")),
                        ])
                        row.orientation = .horizontal
                        row.alignment = .centerY
                        row.spacing = 6
                        card.content.addArrangedSubview(row)
                    }
                }
                let pushBtn = makeButton("推送今日情报海报", kind: .primary) { [weak self] in
                    self?.pushIntelPoster()
                }
                let actionRow = NSStackView(views: [pushBtn, Pages.flexSpacer()])
                actionRow.orientation = .horizontal
                actionRow.alignment = .centerY
                card.content.addArrangedSubview(actionRow)
                column.set([card])
            case .failure(let error):
                let card = GlassCard(title: "人物图谱", caption: "加载失败")
                card.content.addArrangedSubview(EmptyView(error.localizedDescription))
                column.set([card])
            }
            WorkspaceUtil.refreshScroll(column)
        }
    }

    private func pushIntelPoster() {
        context.store.api.post("/api/lifeos/action", ["action": "send_intel"]) { [weak self] result in
            switch result {
            case .success(let res):
                let msg = str(res["message"])
                self?.context.toast(msg.isEmpty ? "已推送今日情报海报" : msg, true)
            case .failure(let error):
                self?.context.toast(error.localizedDescription, false)
            }
        }
    }

    private func renderKnowledgeLinksTab(into column: ScrollColumn, token: Int) {
        column.set([WorkspaceUtil.loadingCard(title: "知识库与链接")])
        let endpoints: [(title: String, path: String, empty: String)] = [
            ("群知识库", "/api/kb", "还没有知识条目。在群里发「记住 关键词：内容」即可收录。"),
            ("重复问题 (FAQ)", "/api/faq", "还没有整理出的常见问题。"),
            ("群内黑话", "/api/slang", "还没有记录群内黑话与梗。"),
            ("链接仓库", "/api/links", "还没有收集到群聊分享的链接。"),
        ]

        let group = DispatchGroup()
        let lock = NSLock()
        var results: [String: JSON] = [:]
        for ep in endpoints {
            group.enter()
            context.store.api.get(ep.path) { result in
                lock.lock()
                switch result {
                case .success(let payload): results[ep.path] = payload
                case .failure(let error): results[ep.path] = ["ok": false, "error": error.localizedDescription]
                }
                lock.unlock()
                group.leave()
            }
        }
        group.notify(queue: .main) { [weak self, weak column] in
            guard let self, let column, self.tabRequestToken == token else { return }
            var cards: [NSView] = []
            for ep in endpoints {
                let payload = results[ep.path] ?? [:]
                cards.append(contentsOf: WorkspaceUtil.buildPayloadCards(title: ep.title, payload: payload, emptyText: ep.empty))
            }
            column.set(cards)
            WorkspaceUtil.refreshScroll(column)
        }
    }

    private func renderDocsMediaTab(into column: ScrollColumn, token: Int) {
        column.set([WorkspaceUtil.loadingCard(title: "文档与语音")])
        let group = DispatchGroup()
        var docsPayload: JSON = [:]
        var mediaPayload: JSON = [:]

        group.enter()
        context.store.api.get("/api/docs") { result in
            switch result {
            case .success(let payload): docsPayload = payload
            case .failure(let error): docsPayload = ["ok": false, "error": error.localizedDescription]
            }
            group.leave()
        }
        group.enter()
        context.store.api.get("/api/media") { result in
            switch result {
            case .success(let payload): mediaPayload = payload
            case .failure(let error): mediaPayload = ["ok": false, "error": error.localizedDescription]
            }
            group.leave()
        }
        group.notify(queue: .main) { [weak self, weak column] in
            guard let self, let column, self.tabRequestToken == token else { return }
            var cards: [NSView] = []
            cards.append(contentsOf: WorkspaceUtil.buildPayloadCards(
                title: "文档理解",
                payload: docsPayload,
                emptyText: "还没有群文件解析记录。"
            ))

            let voices = list(mediaPayload["items"]).isEmpty ? list(self.context.store.state["voices"]) : list(mediaPayload["items"])
            let voiceCard = GlassCard(title: "语音与克隆音色", caption: "\(voices.count) 个音色")
            if voices.isEmpty {
                voiceCard.content.addArrangedSubview(EmptyView("还没有克隆音色。可通过 VoiceStudio 上传音频或从微信语音学习。"))
            } else {
                for voice in voices.prefix(20) {
                    voiceCard.content.addArrangedSubview(KeyValueRow(
                        key: Pages.firstText(voice, ["name", "id", "title"]),
                        value: Pages.firstText(voice, ["detail", "status", "desc"])
                    ))
                }
            }
            cards.append(voiceCard)

            let mediaCard = GlassCard(
                title: "媒体与语音素材",
                caption: "\(int(mediaPayload["count"])) 个 · \(bytes(mediaPayload["bytes"]))"
            )
            let dir = str(mediaPayload["dir"]).isEmpty ? str(dict(self.context.store.state["media"])["dir"]) : str(mediaPayload["dir"])
            if !dir.isEmpty {
                mediaCard.content.addArrangedSubview(WorkspaceUtil.wrappingLabel("目录：" + dir, size: 10.5, color: Theme.color("faint")))
            }
            let files = strings(mediaPayload["files"])
            if files.isEmpty {
                mediaCard.content.addArrangedSubview(EmptyView("还没有媒体或语音素材文件。"))
            } else {
                for name in files.prefix(30) {
                    mediaCard.content.addArrangedSubview(WorkspaceUtil.wrappingLabel(name, size: 11.5))
                }
            }
            cards.append(mediaCard)

            column.set(cards)
            WorkspaceUtil.refreshScroll(column)
        }
    }
}

// MARK: - 2B. 表情包纠错馆（StickerStudio）

private final class StickerStudioView: NSView {
    private let context: PageContext
    private let searchField = NSSearchField()
    private let countLabel = NSTextField(labelWithString: "")
    private let listColumn = ScrollColumn()
    private var entries: [JSON] = []

    init(context: PageContext) {
        self.context = context
        super.init(frame: .zero)

        let toolbarCard = GlassCard(title: "表情包纠错馆", caption: "人工纠错优先于 AI 识别")
        searchField.placeholderString = "搜索表情名称、key 或说明…"
        searchField.font = Theme.font(12)
        searchField.target = self
        searchField.action = #selector(filterChanged)
        searchField.delegate = self

        countLabel.font = Theme.font(11)
        countLabel.textColor = Theme.color("faint")
        countLabel.setContentHuggingPriority(.required, for: .horizontal)

        let refreshBtn = makeButton("刷新表情库", small: true) { [weak self] in
            self?.fetchStickers()
        }

        let barRow = NSStackView(views: [searchField, countLabel, refreshBtn])
        barRow.orientation = .horizontal
        barRow.alignment = .centerY
        barRow.spacing = 8
        toolbarCard.content.addArrangedSubview(barRow)
        toolbarCard.translatesAutoresizingMaskIntoConstraints = false

        listColumn.translatesAutoresizingMaskIntoConstraints = false

        addSubview(toolbarCard)
        addSubview(listColumn)
        NSLayoutConstraint.activate([
            toolbarCard.leadingAnchor.constraint(equalTo: leadingAnchor),
            toolbarCard.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -34),
            toolbarCard.topAnchor.constraint(equalTo: topAnchor),

            listColumn.leadingAnchor.constraint(equalTo: leadingAnchor),
            listColumn.trailingAnchor.constraint(equalTo: trailingAnchor),
            listColumn.topAnchor.constraint(equalTo: toolbarCard.bottomAnchor, constant: 12),
            listColumn.bottomAnchor.constraint(equalTo: bottomAnchor),
        ])

        let cached = list(dict(context.store.state["stickers"])["entries"])
        if !cached.isEmpty {
            entries = cached
            renderRows()
        } else {
            listColumn.set([WorkspaceUtil.loadingCard(title: "表情包列表")])
        }
        fetchStickers()
    }

    required init?(coder: NSCoder) { fatalError() }

    private func fetchStickers() {
        context.store.api.get("/api/stickers") { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(let payload):
                self.entries = list(payload["entries"])
                self.renderRows()
            case .failure(let error):
                if self.entries.isEmpty {
                    let card = GlassCard(title: "表情包列表", caption: "加载失败")
                    card.content.addArrangedSubview(EmptyView(error.localizedDescription))
                    self.listColumn.set([card])
                    WorkspaceUtil.refreshScroll(self.listColumn)
                }
            }
        }
    }

    @objc private func filterChanged() {
        renderRows()
    }

    private func renderRows() {
        let query = searchField.stringValue
            .trimmingCharacters(in: .whitespacesAndNewlines)
            .lowercased()

        let filtered = entries.filter { entry in
            guard !query.isEmpty else { return true }
            let name = str(entry["name"]).lowercased()
            let key = str(entry["key"]).lowercased()
            let desc = (str(entry["description"]).isEmpty ? str(entry["desc"]) : str(entry["description"])).lowercased()
            return name.contains(query) || key.contains(query) || desc.contains(query)
        }

        let shown = Array(filtered.prefix(40))
        if query.isEmpty {
            countLabel.stringValue = "共 \(entries.count) 个（显示前 \(shown.count) 个）"
        } else {
            countLabel.stringValue = "匹配 \(filtered.count) 个"
        }

        let card = GlassCard(title: "表情词典", caption: "\(shown.count) 条")
        if shown.isEmpty {
            let text = entries.isEmpty
                ? "还没有收录的表情包。群里出现新表情后会自动归档到这里。"
                : "没有找到匹配「\(query)」的表情包。"
            card.content.addArrangedSubview(EmptyView(text))
        } else {
            for (index, entry) in shown.enumerated() {
                if index > 0 {
                    let sep = NSBox()
                    sep.boxType = .separator
                    card.content.addArrangedSubview(sep)
                }
                let row = StickerRowView(entry: entry) { [weak self] key, newDesc, onSuccess in
                    self?.saveCorrection(key: key, description: newDesc, onSuccess: onSuccess)
                }
                card.content.addArrangedSubview(row)
            }
        }

        listColumn.set([card])
        WorkspaceUtil.refreshScroll(listColumn)
    }

    private func saveCorrection(key: String, description: String, onSuccess: @escaping () -> Void) {
        let trimmed = description.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !key.isEmpty, !trimmed.isEmpty else {
            context.toast("表情说明不能为空", false)
            return
        }
        context.store.api.post("/api/stickers", [
            "action": "correct",
            "key": key,
            "description": trimmed,
        ]) { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(let res):
                if let idx = self.entries.firstIndex(where: { str($0["key"]) == key }) {
                    var updated = self.entries[idx]
                    updated["description"] = trimmed
                    updated["verified"] = true
                    self.entries[idx] = updated
                }
                onSuccess()
                let msg = str(res["message"])
                self.context.toast(msg.isEmpty ? "已保存并锁定表情说明" : msg, true)
            case .failure(let error):
                self.context.toast(error.localizedDescription, false)
            }
        }
    }
}

extension StickerStudioView: NSSearchFieldDelegate {
    func controlTextDidChange(_ notification: Notification) {
        renderRows()
    }
}

private final class StickerRowView: NSView {
    private let badge: Pill
    private let inputField = NSTextField()

    init(entry: JSON, onSave: @escaping (String, String, @escaping () -> Void) -> Void) {
        let verified = flag(entry["verified"])
        self.badge = WorkspaceUtil.compactPill(
            verified ? "✓ 已锁定" : "AI 识别",
            tint: verified ? Theme.color("ok") : Theme.color("muted")
        )
        super.init(frame: .zero)

        let key = str(entry["key"])
        let name = str(entry["name"])
        let path = str(entry["path"])
        let desc = str(entry["description"]).isEmpty ? str(entry["desc"]) : str(entry["description"])

        let thumb = NSImageView()
        thumb.wantsLayer = true
        thumb.layer?.cornerRadius = 8
        thumb.layer?.masksToBounds = true
        thumb.layer?.borderWidth = 1
        thumb.layer?.borderColor = Theme.resolved(Theme.color("lineStrong")).cgColor
        thumb.layer?.backgroundColor = Theme.resolved(Theme.color("panelSolid")).cgColor
        thumb.imageScaling = .scaleProportionallyUpOrDown
        thumb.translatesAutoresizingMaskIntoConstraints = false
        NSLayoutConstraint.activate([
            thumb.widthAnchor.constraint(equalToConstant: 44),
            thumb.heightAnchor.constraint(equalToConstant: 44),
        ])

        if !path.isEmpty, FileManager.default.fileExists(atPath: path), let image = NSImage(contentsOfFile: path) {
            thumb.image = image
        } else {
            let fallback = NSImage(systemSymbolName: "face.smiling", accessibilityDescription: nil)
            thumb.image = fallback
            thumb.contentTintColor = Theme.color("muted")
            thumb.imageScaling = .scaleProportionallyDown
        }

        let titleText = name.isEmpty ? (key.isEmpty ? "未命名表情" : key) : name
        let titleLabel = heading(titleText, size: 12, weight: .semibold)
        titleLabel.lineBreakMode = .byTruncatingMiddle
        titleLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)

        let keyLabel = NSTextField(labelWithString: name.isEmpty ? "" : key)
        keyLabel.font = NSFont.monospacedSystemFont(ofSize: 10, weight: .regular)
        keyLabel.textColor = Theme.color("faint")
        keyLabel.lineBreakMode = .byTruncatingMiddle
        keyLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)

        var headerViews: [NSView] = [titleLabel]
        if !name.isEmpty && !key.isEmpty {
            headerViews.append(keyLabel)
        }
        headerViews.append(Pages.flexSpacer())
        headerViews.append(badge)
        let headerRow = NSStackView(views: headerViews)
        headerRow.orientation = .horizontal
        headerRow.alignment = .centerY
        headerRow.spacing = 6

        inputField.font = Theme.font(12)
        inputField.stringValue = desc
        inputField.placeholderString = "输入准确的表情含义…"

        let saveBtn = makeButton("保存并锁定", kind: .primary, small: true) { [weak self] in
            guard let self else { return }
            onSave(key, self.inputField.stringValue) { [weak self] in
                self?.badge.update("✓ 已锁定", tint: Theme.color("ok"))
            }
        }

        let editRow = NSStackView(views: [inputField, saveBtn])
        editRow.orientation = .horizontal
        editRow.alignment = .centerY
        editRow.spacing = 8

        let rightCol = NSStackView(views: [headerRow, editRow])
        rightCol.orientation = .vertical
        rightCol.alignment = .width
        rightCol.spacing = 6

        let outer = NSStackView(views: [thumb, rightCol])
        outer.orientation = .horizontal
        outer.alignment = .centerY
        outer.spacing = 12
        outer.translatesAutoresizingMaskIntoConstraints = false

        addSubview(outer)
        NSLayoutConstraint.activate([
            outer.leadingAnchor.constraint(equalTo: leadingAnchor),
            outer.trailingAnchor.constraint(equalTo: trailingAnchor),
            outer.topAnchor.constraint(equalTo: topAnchor, constant: 4),
            outer.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -4),
        ])
    }

    required init?(coder: NSCoder) { fatalError() }
}

// MARK: - 3. 群聊工具聚合工作台（GroupsHub：21 工具 -> 4 分类）

private final class GroupsHubView: NSView {
    private struct ToolDef {
        let id: String
        let label: String
    }

    private struct CategoryDef {
        let title: String
        let tools: [ToolDef]
    }

    private static let categories: [CategoryDef] = [
        CategoryDef(title: "简报与日报", tools: [
            ToolDef(id: "digest", label: "日报与简报"),
            ToolDef(id: "morning", label: "晨间简报"),
            ToolDef(id: "weekly", label: "群周报"),
            ToolDef(id: "replay", label: "错过回放"),
            ToolDef(id: "minutes", label: "群聊纪要"),
        ]),
        CategoryDef(title: "洞察与待办", tools: [
            ToolDef(id: "radar", label: "重要消息"),
            ToolDef(id: "triage", label: "待处理"),
            ToolDef(id: "followups", label: "话题跟进"),
            ToolDef(id: "insights", label: "群内洞察"),
            ToolDef(id: "graph", label: "群内关系"),
            ToolDef(id: "threads", label: "话题脉络"),
            ToolDef(id: "decisions", label: "决策账本"),
        ]),
        CategoryDef(title: "群务与投票", tools: [
            ToolDef(id: "groups", label: "群务"),
            ToolDef(id: "livepoll", label: "投票与接龙"),
            ToolDef(id: "agenda", label: "周会准备"),
            ToolDef(id: "bulletin", label: "公告草稿"),
        ]),
        CategoryDef(title: "规则与知识", tools: [
            ToolDef(id: "knowledge", label: "知识库"),
            ToolDef(id: "faq", label: "重复问题"),
            ToolDef(id: "guide", label: "新人指南"),
            ToolDef(id: "slang", label: "群内黑话"),
            ToolDef(id: "links", label: "链接仓库"),
        ]),
    ]

    private let context: PageContext
    private let categorySegment: SegmentedTabBar
    private let toolPillBar = NSStackView()
    private let contentColumn = ScrollColumn()
    private var pillButtons: [String: WorkspacePillButton] = [:]
    private var activeCategoryIndex = 0
    private var activeToolId = "digest"
    private var requestToken = 0

    init(context: PageContext, initialSubpage: String?) {
        self.context = context
        self.categorySegment = SegmentedTabBar(
            labels: GroupsHubView.categories.map(\.title),
            selected: 0
        )
        super.init(frame: .zero)

        if let sub = initialSubpage,
           let catIdx = GroupsHubView.categories.firstIndex(where: { $0.tools.contains { $0.id == sub } }) {
            activeCategoryIndex = catIdx
            activeToolId = sub
        } else {
            activeCategoryIndex = 0
            activeToolId = GroupsHubView.categories[0].tools[0].id
        }

        categorySegment.select(activeCategoryIndex, notify: false)
        categorySegment.onSelect = { [weak self] _ in
            self?.categoryChanged()
        }

        let refreshBtn = makeButton("刷新", small: true) { [weak self] in
            guard let self else { return }
            self.loadTool(self.activeToolId)
        }

        let topRow = NSStackView(views: [categorySegment, Pages.flexSpacer(), refreshBtn])
        topRow.orientation = .horizontal
        topRow.alignment = .centerY
        topRow.spacing = 10
        topRow.translatesAutoresizingMaskIntoConstraints = false

        toolPillBar.orientation = .horizontal
        toolPillBar.alignment = .centerY
        toolPillBar.spacing = 6
        toolPillBar.translatesAutoresizingMaskIntoConstraints = false

        contentColumn.translatesAutoresizingMaskIntoConstraints = false

        addSubview(topRow)
        addSubview(toolPillBar)
        addSubview(contentColumn)
        NSLayoutConstraint.activate([
            topRow.leadingAnchor.constraint(equalTo: leadingAnchor),
            topRow.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -34),
            topRow.topAnchor.constraint(equalTo: topAnchor, constant: 2),

            toolPillBar.leadingAnchor.constraint(equalTo: leadingAnchor),
            toolPillBar.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -34),
            toolPillBar.topAnchor.constraint(equalTo: topRow.bottomAnchor, constant: 10),

            contentColumn.leadingAnchor.constraint(equalTo: leadingAnchor),
            contentColumn.trailingAnchor.constraint(equalTo: trailingAnchor),
            contentColumn.topAnchor.constraint(equalTo: toolPillBar.bottomAnchor, constant: 12),
            contentColumn.bottomAnchor.constraint(equalTo: bottomAnchor),
        ])

        rebuildToolPills()
        loadTool(activeToolId)
    }

    required init?(coder: NSCoder) { fatalError() }

    @objc private func categoryChanged() {
        let idx = categorySegment.selectedSegment
        guard idx >= 0, idx < GroupsHubView.categories.count else { return }
        activeCategoryIndex = idx
        activeToolId = GroupsHubView.categories[idx].tools[0].id
        rebuildToolPills()
        loadTool(activeToolId)
    }

    private func rebuildToolPills() {
        toolPillBar.arrangedSubviews.forEach {
            toolPillBar.removeArrangedSubview($0)
            $0.removeFromSuperview()
        }
        pillButtons.removeAll()
        let tools = GroupsHubView.categories[activeCategoryIndex].tools
        for tool in tools {
            let pill = WorkspacePillButton(title: tool.label, active: tool.id == activeToolId)
            pill.onClick = { [weak self] in
                self?.selectTool(tool.id)
            }
            pillButtons[tool.id] = pill
            toolPillBar.addArrangedSubview(pill)
        }
        toolPillBar.addArrangedSubview(Pages.flexSpacer())
    }

    private func selectTool(_ toolId: String) {
        activeToolId = toolId
        for (id, pill) in pillButtons {
            pill.isActive = (id == toolId)
        }
        loadTool(toolId)
    }

    private func toolLabel(for id: String) -> String {
        for cat in GroupsHubView.categories {
            if let hit = cat.tools.first(where: { $0.id == id }) {
                return hit.label
            }
        }
        return Navigation.item(id)?.label ?? id
    }

    private func loadTool(_ toolId: String) {
        requestToken += 1
        let token = requestToken
        let title = toolLabel(for: toolId)
        contentColumn.set([WorkspaceUtil.loadingCard(title: title)])
        WorkspaceUtil.refreshScroll(contentColumn)

        let paths = Store.paths(for: toolId)
        WorkspaceUtil.fetchMerged(api: context.store.api, paths: paths) { [weak self] payload in
            guard let self, self.requestToken == token else { return }
            self.contentColumn.set(self.renderToolPayload(toolId: toolId, title: title, payload: payload))
            WorkspaceUtil.refreshScroll(self.contentColumn)
        }
    }

    private func renderToolPayload(toolId: String, title: String, payload: JSON) -> [NSView] {
        if toolId == "insights" {
            let pulse = dict(payload["pulse"])
            let card = GlassCard(title: "群内洞察", caption: "最近 \(int(pulse["days"])) 天")
            card.content.addArrangedSubview(KeyValueRow(key: "消息总数", value: "\(int(pulse["total"]))"))
            let counts = (pulse["counts"] as? [Any])?.map { int($0) } ?? []
            let labels = strings(pulse["labels"])
            for (idx, count) in counts.enumerated() where idx < labels.count {
                card.content.addArrangedSubview(KeyValueRow(key: labels[idx], value: "\(count) 条"))
            }
            let hotspots = list(payload["hotspots"])
            let hotCard = GlassCard(title: "热点话题", caption: "\(hotspots.count) 个")
            if hotspots.isEmpty {
                hotCard.content.addArrangedSubview(EmptyView("还没有形成热点话题。"))
            } else {
                for item in hotspots.prefix(12) {
                    let head = Pages.firstText(item, ["title", "key", "topic", "name"])
                    hotCard.content.addArrangedSubview(heading(head.isEmpty ? "话题" : head, size: 12, weight: .medium))
                }
            }
            return [card, hotCard]
        }

        if toolId == "replay" {
            if let error = payload["error"] as? String, !error.isEmpty, payload["ok"] as? Bool != true {
                let card = GlassCard(title: title, caption: "暂不可用")
                card.content.addArrangedSubview(EmptyView(error))
                return [card]
            }
            let stats = dict(payload["stats"])
            let head = GlassCard(title: "错过回放", caption: str(payload["since_label"]))
            head.content.addArrangedSubview(KeyValueRow(key: "消息", value: "\(int(stats["messages"]))"))
            head.content.addArrangedSubview(KeyValueRow(key: "挑出", value: "\(int(stats["picked"]))"))
            head.content.addArrangedSubview(KeyValueRow(key: "未回复", value: "\(int(stats["unanswered"]))"))
            let text = str(payload["text"])
            let body = GlassCard(title: "回放文本", caption: "\(text.count) 字")
            body.content.addArrangedSubview(WorkspaceUtil.wrappingLabel(
                text.isEmpty ? "这段时间没有可回放的内容。" : String(text.prefix(6000)),
                size: 12,
                selectable: true
            ))
            return [head, body]
        }

        return WorkspaceUtil.buildPayloadCards(
            title: title,
            payload: payload,
            emptyText: Pages.emptyHint(toolId)
        )
    }
}

// MARK: - 4. 系统与运维工作台（SystemHub + 实时日志）

private final class SystemHubView: NSView {
    private let context: PageContext
    private let segmented: SegmentedTabBar
    private let bodyHost = NSView()
    private var tabRequestToken = 0

    init(context: PageContext, initialTab: Int) {
        self.context = context
        let clamped = max(0, min(4, initialTab))
        self.segmented = SegmentedTabBar(
            labels: ["运行与部署", "实时日志", "偏移与 MCP", "用量与花费", "体检与备份"],
            selected: clamped
        )
        super.init(frame: .zero)

        segmented.onSelect = { [weak self] idx in
            self?.renderTab(idx)
        }

        let refreshBtn = makeButton("刷新", small: true) { [weak self] in
            guard let self else { return }
            self.renderTab(self.segmented.selectedSegment)
        }

        let topBar = NSStackView(views: [segmented, Pages.flexSpacer(), refreshBtn])
        topBar.orientation = .horizontal
        topBar.alignment = .centerY
        topBar.spacing = 10
        topBar.translatesAutoresizingMaskIntoConstraints = false

        bodyHost.translatesAutoresizingMaskIntoConstraints = false

        addSubview(topBar)
        addSubview(bodyHost)
        NSLayoutConstraint.activate([
            topBar.leadingAnchor.constraint(equalTo: leadingAnchor),
            topBar.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -34),
            topBar.topAnchor.constraint(equalTo: topAnchor, constant: 2),

            bodyHost.leadingAnchor.constraint(equalTo: leadingAnchor),
            bodyHost.trailingAnchor.constraint(equalTo: trailingAnchor),
            bodyHost.topAnchor.constraint(equalTo: topBar.bottomAnchor, constant: 12),
            bodyHost.bottomAnchor.constraint(equalTo: bottomAnchor),
        ])

        renderTab(clamped)
    }

    required init?(coder: NSCoder) { fatalError() }

    @objc private func tabChanged() {
        renderTab(segmented.selectedSegment)
    }

    private func host(_ child: NSView) {
        bodyHost.subviews.forEach { $0.removeFromSuperview() }
        child.translatesAutoresizingMaskIntoConstraints = false
        bodyHost.addSubview(child)
        NSLayoutConstraint.activate([
            child.leadingAnchor.constraint(equalTo: bodyHost.leadingAnchor),
            child.trailingAnchor.constraint(equalTo: bodyHost.trailingAnchor),
            child.topAnchor.constraint(equalTo: bodyHost.topAnchor),
            child.bottomAnchor.constraint(equalTo: bodyHost.bottomAnchor),
        ])
    }

    private func renderTab(_ index: Int) {
        tabRequestToken += 1
        let token = tabRequestToken

        if index == 1 {
            host(Workspaces.liveLogs(context))
            return
        }

        let column = ScrollColumn()
        host(column)

        switch index {
        case 0:
            renderRuntimeDeployTab(into: column, token: token)
        case 2:
            renderOffsetsMCPTab(into: column, token: token)
        case 3:
            renderUsageTab(into: column, token: token)
        default:
            renderHealthBackupTab(into: column, token: token)
        }
    }

    private func sendControl(_ action: String) {
        context.store.api.post("/api/control", ["action": action]) { [weak self] result in
            guard let self else { return }
            switch result {
            case .success:
                self.context.toast("已发送 \(action)", true)
                self.context.store.load { [weak self] in
                    guard let self else { return }
                    if self.segmented.selectedSegment == 0 {
                        self.renderTab(0)
                    }
                }
            case .failure(let error):
                self.context.toast(error.localizedDescription, false)
            }
        }
    }

    private func renderRuntimeDeployTab(into column: ScrollColumn, token: Int) {
        let components = context.store.components
        let running = flag(dict(components["bot"])["running"])

        let controlCard = GlassCard(title: "服务运行控制", caption: running ? "bot 运行中" : "bot 已停止")
        let headline = NSTextField(labelWithString: running ? "链路在线" : "链路已停止")
        headline.font = Theme.roundedFont(22, .bold)
        headline.textColor = running ? Theme.green : Theme.color("ink")
        controlCard.content.addArrangedSubview(headline)
        controlCard.content.addArrangedSubview(paragraph(
            running
                ? "微信、OneBot 与模型链路已就绪，可随时停止或重启。"
                : "点击「启动 bot」拉起整条服务链路；已登录的微信会自动复用。",
            size: 12
        ))

        let startBtn = makeButton("启动 bot", kind: .primary) { [weak self] in self?.sendControl("start") }
        let stopBtn = makeButton("停止", kind: .danger) { [weak self] in self?.sendControl("stop") }
        let restartBtn = makeButton("重启整条链路") { [weak self] in self?.sendControl("restart") }
        startBtn.isEnabled = !running
        stopBtn.isEnabled = running
        let btnRow = NSStackView(views: [startBtn, stopBtn, restartBtn, Pages.flexSpacer()])
        btnRow.orientation = .horizontal
        btnRow.alignment = .centerY
        btnRow.spacing = 8
        controlCard.content.addArrangedSubview(btnRow)

        let chainCard = GlassCard(title: "组件链路状态", caption: "实时")
        for key in ["wechat", "gadget", "onebot", "bot", "model", "send"] {
            let item = dict(components[key])
            guard !item.isEmpty else { continue }
            let on = flag(item["running"])
            chainCard.content.addArrangedSubview(KeyValueRow(
                key: str(item["label"]),
                value: str(item["detail"]),
                valueColor: on ? Theme.color("ok") : Theme.color("muted")
            ))
        }
        if chainCard.content.arrangedSubviews.isEmpty {
            chainCard.content.addArrangedSubview(EmptyView("暂无链路状态数据。"))
        }

        let deployPlaceholder = WorkspaceUtil.loadingCard(title: "本地部署与依赖")
        column.set([controlCard, chainCard, deployPlaceholder])
        WorkspaceUtil.refreshScroll(column)

        context.store.api.get("/api/deploy") { [weak self, weak column] result in
            guard let self, let column, self.tabRequestToken == token else { return }
            let deployCard: GlassCard
            let upgradeCard: GlassCard
            switch result {
            case .success(let payload):
                let deps = dict(payload["components"])
                deployCard = GlassCard(title: "本地部署依赖", caption: str(payload["platform"]))
                if deps.isEmpty {
                    deployCard.content.addArrangedSubview(EmptyView("没有可显示的本地依赖信息。"))
                } else {
                    for (key, value) in deps.sorted(by: { $0.key < $1.key }) {
                        let item = dict(value)
                        let ok = flag(item["ok"])
                        deployCard.content.addArrangedSubview(KeyValueRow(
                            key: key,
                            value: (ok ? "✓ " : "可选 · ") + str(item["detail"]),
                            valueColor: ok ? Theme.color("ok") : Theme.color("warn")
                        ))
                    }
                }
                upgradeCard = GlassCard(title: "版本升级", caption: str(payload["patched"]))
            case .failure(let error):
                deployCard = GlassCard(title: "本地部署依赖", caption: "加载失败")
                deployCard.content.addArrangedSubview(EmptyView(error.localizedDescription))
                upgradeCard = GlassCard(title: "版本升级")
            }

            let statusText = WorkspaceUtil.wrappingLabel("升级前会检查工作区状态，并自动保留配置与本地档案。", size: 11.5, color: Theme.color("muted"))
            let checkBtn = makeButton("检查升级") { [weak self, weak upgradeCard, weak statusText, weak column] in
                upgradeCard?.setCaption("检查中…")
                self?.context.store.api.get("/api/upgrade/plan") { planResult in
                    switch planResult {
                    case .success(let val):
                        upgradeCard?.setCaption("可以升级")
                        let branch = str(val["branch"])
                        statusText?.stringValue = branch.isEmpty ? "当前工作区干净，可以安全升级。" : "当前分支：\(branch)（工作区干净，可以安全升级）。"
                        statusText?.textColor = Theme.resolved(Theme.color("ok"))
                        self?.context.toast("升级检查通过", true)
                    case .failure(let err):
                        upgradeCard?.setCaption("暂不可升级")
                        statusText?.stringValue = err.localizedDescription
                        statusText?.textColor = Theme.resolved(Theme.color("warn"))
                        self?.context.toast(err.localizedDescription, false)
                    }
                    if let column { WorkspaceUtil.refreshScroll(column) }
                }
            }
            upgradeCard.content.addArrangedSubview(statusText)
            let upRow = NSStackView(views: [checkBtn, Pages.flexSpacer()])
            upRow.orientation = .horizontal
            upgradeCard.content.addArrangedSubview(upRow)

            column.set([controlCard, chainCard, deployCard, upgradeCard])
            WorkspaceUtil.refreshScroll(column)
        }
    }

    private func renderOffsetsMCPTab(into column: ScrollColumn, token: Int) {
        column.set([WorkspaceUtil.loadingCard(title: "偏移库与 MCP")])
        context.store.api.get("/api/lifeos") { [weak self, weak column] result in
            guard let self, let column, self.tabRequestToken == token else { return }
            switch result {
            case .success(let payload):
                column.set(self.buildOffsetsMCPCards(payload: payload, column: column))
            case .failure(let error):
                let card = GlassCard(title: "偏移库与 MCP", caption: "加载失败")
                card.content.addArrangedSubview(EmptyView(error.localizedDescription))
                column.set([card])
            }
            WorkspaceUtil.refreshScroll(column)
        }
    }

    private func postLifeosAction(_ body: JSON, fallback: String) {
        context.store.api.post("/api/lifeos/action", body) { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(let res):
                let msg = str(res["message"])
                self.context.toast(msg.isEmpty ? fallback : msg, true)
                if self.segmented.selectedSegment == 2 {
                    self.renderTab(2)
                }
            case .failure(let error):
                self.context.toast(error.localizedDescription, false)
            }
        }
    }

    private func buildOffsetsMCPCards(payload: JSON, column: ScrollColumn) -> [NSView] {
        // Card 1: 微信偏移库
        let offsets = list(payload["offsets"])
        let validCount = offsets.filter { flag($0["valid"]) }.count
        let offsetCard = GlassCard(
            title: "微信本地偏移库 (wechat_version/*.json)",
            caption: "\(offsets.count) 份 · 有效 \(validCount) 份"
        )
        if offsets.isEmpty {
            offsetCard.content.addArrangedSubview(EmptyView("当前未检测到本地 wechat_version/*.json 偏移配置文件。"))
        } else {
            for off in offsets {
                let file = str(off["file"])
                let ver = str(off["version"])
                let keys = int(off["keys_count"])
                let valid = flag(off["valid"])
                offsetCard.content.addArrangedSubview(KeyValueRow(
                    key: file.isEmpty ? "偏移配置" : file,
                    value: "v\(ver.isEmpty ? "—" : ver) · \(keys) keys · \(valid ? "有效" : "待更新")",
                    valueColor: valid ? Theme.color("ok") : Theme.color("warn")
                ))
            }
        }
        let refreshOffBtn = makeButton("刷新偏移库", kind: .primary, small: true) { [weak self] in
            self?.postLifeosAction(["action": "check_offsets"], fallback: "已刷新微信偏移库")
        }
        let offActionRow = NSStackView(views: [refreshOffBtn, Pages.flexSpacer()])
        offActionRow.orientation = .horizontal
        offsetCard.content.addArrangedSubview(offActionRow)

        // Card 2: MCP 与五层防线
        let mcp = dict(payload["mcp"])
        let mcpServers = mcp["servers"] as? [Any] ?? []
        let mcpTools = int(mcp["tool_count"])
        let firewall = dict(payload["firewall"])
        let guardOn = flag(firewall["guard_enabled"])
        let privacyOn = flag(firewall["privacy_mask"])
        let remoteOn = flag(payload["remote_ops_enabled"])
        let channels = list(payload["channels"])

        let mcpCard = GlassCard(
            title: "MCP 服务与安全防线",
            caption: "\(mcpServers.count) 服务 / \(mcpTools) 工具"
        )
        let pills = NSStackView(views: [
            WorkspaceUtil.compactPill("MCP：\(mcpServers.count) 服务 · \(mcpTools) 工具", tint: mcpServers.isEmpty ? Theme.color("muted") : Theme.green),
            WorkspaceUtil.compactPill(guardOn ? "五层防线：开启" : "五层防线：关闭", tint: guardOn ? Theme.color("ok") : Theme.color("warn")),
            WorkspaceUtil.compactPill(privacyOn ? "隐私脱敏：开启" : "隐私脱敏：关闭", tint: privacyOn ? Theme.color("ok") : Theme.color("muted")),
            WorkspaceUtil.compactPill(remoteOn ? "远程运维：启用" : "远程运维：关闭", tint: remoteOn ? Theme.color("ok") : Theme.color("faint")),
            Pages.flexSpacer(),
        ])
        pills.orientation = .horizontal
        pills.alignment = .centerY
        pills.spacing = 6
        mcpCard.content.addArrangedSubview(pills)

        for server in mcpServers.prefix(12) {
            if let serverDict = server as? JSON {
                let name = Pages.firstText(serverDict, ["name", "id", "url"])
                let ok = flag(serverDict["ok"]) || flag(serverDict["connected"])
                mcpCard.content.addArrangedSubview(KeyValueRow(
                    key: name.isEmpty ? "MCP Server" : name,
                    value: ok ? "已连接" : Pages.firstText(serverDict, ["status", "detail"]),
                    valueColor: ok ? Theme.color("ok") : Theme.color("muted")
                ))
            } else {
                let name = str(server)
                if !name.isEmpty {
                    mcpCard.content.addArrangedSubview(KeyValueRow(key: "MCP Server", value: name))
                }
            }
        }

        if !channels.isEmpty {
            for ch in channels.prefix(8) {
                let chName = str(ch["channel"])
                let chKind = str(ch["kind"])
                let chOk = flag(ch["ok"])
                mcpCard.content.addArrangedSubview(KeyValueRow(
                    key: chKind.isEmpty ? chName : "\(chName) · \(chKind)",
                    value: chOk ? "在线" : "离线",
                    valueColor: chOk ? Theme.color("ok") : Theme.color("bad")
                ))
            }
        }

        // Card 3: 远程审批工单
        let approvals = list(payload["approvals"])
        let approvalCard = GlassCard(title: "远程审批工单", caption: "\(approvals.count) 个待审批")
        if approvals.isEmpty {
            approvalCard.content.addArrangedSubview(EmptyView("当前没有待审批的远程运维工单。"))
        } else {
            for (index, item) in approvals.enumerated() {
                if index > 0 {
                    let sep = NSBox()
                    sep.boxType = .separator
                    approvalCard.content.addArrangedSubview(sep)
                }
                let appId = str(item["id"])
                let summary = str(item["summary"])
                let confirmBtn = makeButton("确认放行", kind: .primary, small: true) { [weak self] in
                    self?.postLifeosAction(["action": "remote_confirm", "id": appId], fallback: "已放行工单 #\(appId)")
                }
                let cancelBtn = makeButton("取消", kind: .danger, small: true) { [weak self] in
                    self?.postLifeosAction(["action": "remote_cancel", "id": appId], fallback: "已取消工单 #\(appId)")
                }
                let row = NSStackView(views: [
                    WorkspaceUtil.compactPill("#\(appId.isEmpty ? "\(index + 1)" : appId)", tint: Theme.color("warn")),
                    heading(summary.isEmpty ? "待审批远程操作" : summary, size: 12, weight: .medium),
                    Pages.flexSpacer(),
                    confirmBtn,
                    cancelBtn,
                ])
                row.orientation = .horizontal
                row.alignment = .centerY
                row.spacing = 8
                approvalCard.content.addArrangedSubview(row)
            }
        }

        _ = column
        return [offsetCard, mcpCard, approvalCard]
    }

    private func renderUsageTab(into column: ScrollColumn, token: Int) {
        column.set([WorkspaceUtil.loadingCard(title: "用量与花费")])
        context.store.api.get("/api/usage") { [weak self, weak column] result in
            guard let self, let column, self.tabRequestToken == token else { return }
            switch result {
            case .success(let payload):
                let today = dict(payload["today"])
                let month = dict(payload["month"])
                let total = dict(payload["total"])

                let headline = GlassCard(title: "今日用量概览", caption: "实时统计")
                let tiles = NSStackView(views: [
                    StatTile(name: "今日调用", value: "\(int(today["calls"]))", accent: true),
                    StatTile(name: "今日 Tokens", value: "\(int(today["prompt_tokens"]) + int(today["completion_tokens"]))"),
                    StatTile(name: "今日花费", value: String(format: "%.3f 元", num(today["cost"]))),
                    StatTile(name: "失败次数", value: "\(int(today["failed"]))"),
                ])
                tiles.orientation = .horizontal
                tiles.distribution = .fillEqually
                tiles.spacing = 10
                headline.content.addArrangedSubview(tiles)

                let periods = GlassCard(title: "周期用量与花费对比", caption: "今天 / 本月 / 累计")
                for (label, bucket) in [("今天", today), ("本月", month), ("累计", total)] {
                    let tokens = int(bucket["prompt_tokens"]) + int(bucket["completion_tokens"])
                    periods.content.addArrangedSubview(KeyValueRow(
                        key: label,
                        value: "\(int(bucket["calls"])) 次 · \(tokens) tokens · \(String(format: "%.3f", num(bucket["cost"]))) 元 · 均 \(Int(num(bucket["avg_ms"])))ms"
                    ))
                }
                column.set([headline, periods])
            case .failure(let error):
                let card = GlassCard(title: "用量与花费", caption: "加载失败")
                card.content.addArrangedSubview(EmptyView(error.localizedDescription))
                column.set([card])
            }
            WorkspaceUtil.refreshScroll(column)
        }
    }

    private func renderHealthBackupTab(into column: ScrollColumn, token: Int) {
        column.set([WorkspaceUtil.loadingCard(title: "体检与备份")])

        let group = DispatchGroup()
        let lock = NSLock()
        var buckets: [String: JSON] = [:]
        let paths = ["/api/health", "/api/doctor", "/api/backups", "/api/schedule", "/api/tasks"]
        for path in paths {
            group.enter()
            context.store.api.get(path) { result in
                lock.lock()
                if case .success(let payload) = result { buckets[path] = payload }
                lock.unlock()
                group.leave()
            }
        }

        group.notify(queue: .main) { [weak self, weak column] in
            guard let self, let column, self.tabRequestToken == token else { return }
            var cards: [NSView] = []

            let health = buckets["/api/health"] ?? [:]
            let doctor = buckets["/api/doctor"] ?? [:]
            let healthScore = int(doctor["score"]) > 0 ? int(doctor["score"]) : int(health["score"])
            let diagItems = list(doctor["items"]).isEmpty ? list(health["items"]) : list(doctor["items"])

            let diagCard = GlassCard(title: "健康体检与启动自检", caption: "评分 \(healthScore)")
            diagCard.content.addArrangedSubview(StatTile(name: "综合健康分", value: "\(healthScore)", accent: true))
            if diagItems.isEmpty {
                diagCard.content.addArrangedSubview(EmptyView("没有发现配置或环境问题。"))
            } else {
                for item in diagItems.prefix(15) {
                    let level = str(item["level"])
                    let color = level == "error" ? Theme.color("bad") : (level == "warn" ? Theme.color("warn") : Theme.color("muted"))
                    let title = heading(str(item["title"]), size: 12, weight: .medium)
                    let detail = WorkspaceUtil.wrappingLabel(str(item["detail"]), size: 11.5)
                    let fix = str(item["fix"])
                    var sub: [NSView] = [title, detail]
                    if !fix.isEmpty {
                        sub.append(WorkspaceUtil.wrappingLabel("修复：" + fix, size: 11, color: Theme.color("warn")))
                    }
                    let box = NSStackView(views: sub)
                    box.orientation = .vertical
                    box.alignment = .leading
                    box.spacing = 3
                    let row = NSStackView(views: [Dot(color: color, size: 7), box])
                    row.orientation = .horizontal
                    row.alignment = .top
                    row.spacing = 9
                    diagCard.content.addArrangedSubview(row)
                }
            }
            cards.append(diagCard)

            let backups = list(buckets["/api/backups"]?["items"])
            let backupCard = GlassCard(title: "配置备份", caption: "\(backups.count) 份")
            if backups.isEmpty {
                backupCard.content.addArrangedSubview(EmptyView("还没有配置备份。保存设置时会自动留档。"))
            } else {
                for item in backups.prefix(12) {
                    let name = Pages.firstText(item, ["name", "title", "file", "path"])
                    let when = item["mtime"] ?? item["time"] ?? item["created"]
                    backupCard.content.addArrangedSubview(KeyValueRow(
                        key: name,
                        value: "\(bytes(item["size"])) · \(clock(when))"
                    ))
                }
            }
            cards.append(backupCard)

            let schedPayload = buckets["/api/schedule"] ?? [:]
            let schedItems = list(schedPayload["items"])
            let schedCard = GlassCard(title: "定时提醒", caption: "\(int(schedPayload["pending"])) 个待发")
            if schedItems.isEmpty {
                schedCard.content.addArrangedSubview(EmptyView("当前没有待发送的定时提醒。"))
            } else {
                for item in schedItems.prefix(12) {
                    schedCard.content.addArrangedSubview(KeyValueRow(
                        key: Pages.firstText(item, ["text", "title", "name"]),
                        value: "\(clock(item["due"] ?? item["at"] ?? item["time"])) · \(str(item["chat"]))"
                    ))
                }
            }
            cards.append(schedCard)

            let tasksPayload = buckets["/api/tasks"] ?? [:]
            let taskItems = list(tasksPayload["items"])
            let tasksCard = GlassCard(
                title: "后台任务",
                caption: "\(int(tasksPayload["active"]))/\(int(tasksPayload["total"])) 运行中"
            )
            if taskItems.isEmpty {
                tasksCard.content.addArrangedSubview(EmptyView("暂时没有后台任务记录。"))
            } else {
                for item in taskItems.prefix(12) {
                    let state = str(item["state"]).isEmpty ? str(item["status"]) : str(item["state"])
                    let tint = state == "done" ? Theme.color("ok") : (state == "failed" ? Theme.color("bad") : Theme.color("muted"))
                    tasksCard.content.addArrangedSubview(KeyValueRow(
                        key: Pages.firstText(item, ["name", "title", "id"]),
                        value: "\(state) · \(clock(item["started"] ?? item["started_at"]))",
                        valueColor: tint
                    ))
                }
            }
            cards.append(tasksCard)

            column.set(cards)
            WorkspaceUtil.refreshScroll(column)
        }
    }
}

// MARK: - 4B. 实时日志工作台（LiveLogs）

private final class LiveLogsView: NSView {
    private enum LogFilter: Int, CaseIterable {
        case all = 0
        case incoming
        case outgoing
        case evolve
        case guardBlock
        case errorsOnly

        var title: String {
            switch self {
            case .all: return "全部"
            case .incoming: return "收消息 [in]"
            case .outgoing: return "发消息 [out]"
            case .evolve: return "自我进化 [evolve]"
            case .guardBlock: return "安全拦截 [guard]"
            case .errorsOnly: return "仅报错"
            }
        }

        func matches(_ line: String) -> Bool {
            switch self {
            case .all:
                return true
            case .incoming:
                return line.contains("[in]")
            case .outgoing:
                return line.contains("[out]")
            case .evolve:
                return line.contains("[evolve]")
            case .guardBlock:
                return line.contains("[guard]")
            case .errorsOnly:
                let lower = line.lowercased()
                return lower.contains("error")
                    || lower.contains("exception")
                    || lower.contains("traceback")
                    || lower.contains("[err")
                    || lower.contains("failed")
                    || line.contains("报错")
                    || line.contains("失败")
            }
        }
    }

    private let context: PageContext
    private let searchField = NSSearchField()
    private var filterPills: [LogFilter: WorkspacePillButton] = [:]
    private var activeFilter: LogFilter = .all
    private let logCard = GlassCard(title: "实时日志输出", caption: "加载中…")
    private let textView = NSTextView()
    private let textScroll = NSScrollView()
    private var rawLines: [String] = []
    private var filteredLines: [String] = []

    init(context: PageContext) {
        self.context = context
        super.init(frame: .zero)

        let toolbarCard = GlassCard(title: "日志筛选与操作", caption: "最近 300 行")

        var pillViews: [NSView] = []
        for filter in LogFilter.allCases {
            let pill = WorkspacePillButton(title: filter.title, active: filter == activeFilter)
            pill.onClick = { [weak self] in
                self?.selectFilter(filter)
            }
            filterPills[filter] = pill
            pillViews.append(pill)
        }
        pillViews.append(Pages.flexSpacer())
        let pillsRow = NSStackView(views: pillViews)
        pillsRow.orientation = .horizontal
        pillsRow.alignment = .centerY
        pillsRow.spacing = 6
        toolbarCard.content.addArrangedSubview(pillsRow)

        searchField.placeholderString = "关键词实时过滤日志…"
        searchField.font = Theme.font(12)
        searchField.target = self
        searchField.action = #selector(keywordChanged)
        searchField.delegate = self

        let copyBtn = makeButton("复制最近 50 行", small: true) { [weak self] in
            self?.copyLast50Lines()
        }
        let refreshBtn = makeButton("刷新日志", kind: .primary, small: true) { [weak self] in
            self?.fetchLogs(showToast: true)
        }

        let controlsRow = NSStackView(views: [searchField, copyBtn, refreshBtn])
        controlsRow.orientation = .horizontal
        controlsRow.alignment = .centerY
        controlsRow.spacing = 8
        toolbarCard.content.addArrangedSubview(controlsRow)

        textView.isEditable = false
        textView.isSelectable = true
        textView.isRichText = false
        textView.drawsBackground = false
        textView.font = NSFont.monospacedSystemFont(ofSize: 11, weight: .regular)
        textView.textColor = Theme.resolved(Theme.color("ink"))
        textView.textContainerInset = NSSize(width: 8, height: 8)
        textView.isHorizontallyResizable = false
        textView.isVerticallyResizable = true
        textView.autoresizingMask = [.width]
        textView.textContainer?.widthTracksTextView = true

        textScroll.documentView = textView
        textScroll.hasVerticalScroller = true
        textScroll.drawsBackground = true
        textScroll.backgroundColor = Theme.resolved(Theme.color("panelSolid"))
        textScroll.wantsLayer = true
        textScroll.layer?.cornerRadius = 10
        textScroll.layer?.borderWidth = 1
        textScroll.layer?.borderColor = Theme.resolved(Theme.color("line")).cgColor
        textScroll.translatesAutoresizingMaskIntoConstraints = false
        textScroll.heightAnchor.constraint(greaterThanOrEqualToConstant: 420).isActive = true

        logCard.content.addArrangedSubview(textScroll)

        toolbarCard.translatesAutoresizingMaskIntoConstraints = false
        logCard.translatesAutoresizingMaskIntoConstraints = false

        addSubview(toolbarCard)
        addSubview(logCard)
        NSLayoutConstraint.activate([
            toolbarCard.leadingAnchor.constraint(equalTo: leadingAnchor),
            toolbarCard.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -34),
            toolbarCard.topAnchor.constraint(equalTo: topAnchor),

            logCard.leadingAnchor.constraint(equalTo: leadingAnchor),
            logCard.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -34),
            logCard.topAnchor.constraint(equalTo: toolbarCard.bottomAnchor, constant: 12),
            logCard.bottomAnchor.constraint(equalTo: bottomAnchor),
        ])

        let cachedText = str(context.store.page?["text"])
        if !cachedText.isEmpty {
            rawLines = cachedText.components(separatedBy: .newlines)
            applyLogFilter()
        }
        fetchLogs(showToast: false)
    }

    required init?(coder: NSCoder) { fatalError() }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        textView.textColor = Theme.resolved(Theme.color("ink"))
        textScroll.backgroundColor = Theme.resolved(Theme.color("panelSolid"))
        textScroll.layer?.borderColor = Theme.resolved(Theme.color("line")).cgColor
    }

    private func selectFilter(_ filter: LogFilter) {
        activeFilter = filter
        for (item, pill) in filterPills {
            pill.isActive = (item == filter)
        }
        applyLogFilter()
    }

    @objc private func keywordChanged() {
        applyLogFilter()
    }

    private func fetchLogs(showToast: Bool) {
        logCard.setCaption("拉取日志中…")
        context.store.api.get("/api/log?lines=300") { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(let payload):
                let text = str(payload["text"])
                self.rawLines = text.isEmpty ? [] : text.components(separatedBy: .newlines)
                self.applyLogFilter()
                if showToast {
                    self.context.toast("已刷新日志（\(self.rawLines.count) 行）", true)
                }
            case .failure(let error):
                self.logCard.setCaption("加载失败")
                if self.rawLines.isEmpty {
                    self.textView.string = "无法读取日志：\(error.localizedDescription)"
                }
                if showToast {
                    self.context.toast(error.localizedDescription, false)
                }
            }
        }
    }

    private func applyLogFilter() {
        let keyword = searchField.stringValue
            .trimmingCharacters(in: .whitespacesAndNewlines)
            .lowercased()

        filteredLines = rawLines.filter { line in
            guard activeFilter.matches(line) else { return false }
            if keyword.isEmpty { return true }
            return line.lowercased().contains(keyword)
        }

        if filteredLines.isEmpty {
            textView.string = rawLines.isEmpty ? "（日志文件当前为空）" : "（当前过滤条件下没有匹配的日志行）"
        } else {
            textView.string = filteredLines.joined(separator: "\n")
        }
        logCard.setCaption("显示 \(filteredLines.count) / \(rawLines.count) 行")

        DispatchQueue.main.async { [weak self] in
            self?.textView.scrollToEndOfDocument(nil)
        }
    }

    private func copyLast50Lines() {
        let source = filteredLines.isEmpty ? rawLines : filteredLines
        let tail = source.suffix(50).joined(separator: "\n")
        guard !tail.isEmpty else {
            context.toast("没有可复制的日志内容", false)
            return
        }
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(tail, forType: .string)
        context.toast("已复制最近 \(min(50, source.count)) 行日志", true)
    }
}

extension LiveLogsView: NSSearchFieldDelegate {
    func controlTextDidChange(_ notification: Notification) {
        applyLogFilter()
    }
}
