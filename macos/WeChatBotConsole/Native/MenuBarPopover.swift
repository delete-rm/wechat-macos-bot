// 菜单栏常驻迷你工作台：点击图标弹出 360×440 原生 NSPopover，实时状态、三灯健康、草稿直审与一键控制。

import AppKit

final class MenuBarWorkbench: NSObject {
    private let api: APIClient
    private let onOpenMain: () -> Void
    private let onNavigate: (String) -> Void
    private let onCommandPalette: () -> Void
    private let onQuit: () -> Void

    private var statusItem: NSStatusItem?
    private var popover: NSPopover?
    private var contentController: MenuBarPopoverViewController?

    init(
        api: APIClient,
        onOpenMain: @escaping () -> Void,
        onNavigate: @escaping (String) -> Void,
        onCommandPalette: @escaping () -> Void,
        onQuit: @escaping () -> Void
    ) {
        self.api = api
        self.onOpenMain = onOpenMain
        self.onNavigate = onNavigate
        self.onCommandPalette = onCommandPalette
        self.onQuit = onQuit
        super.init()
    }

    func install() {
        guard statusItem == nil else { return }

        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        if let button = item.button {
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
            button.target = self
            button.action = #selector(togglePopover(_:))
        }

        let pop = NSPopover()
        pop.contentSize = NSSize(width: 360, height: 440)
        pop.behavior = .transient
        pop.animates = true

        let vc = MenuBarPopoverViewController(
            api: api,
            onClose: { [weak pop] in pop?.performClose(nil) },
            onOpenMain: onOpenMain,
            onNavigate: onNavigate,
            onCommandPalette: onCommandPalette,
            onQuit: onQuit
        )
        pop.contentViewController = vc

        statusItem = item
        popover = pop
        contentController = vc
    }

    func teardown() {
        popover?.performClose(nil)
        popover = nil
        contentController = nil
        if let item = statusItem {
            NSStatusBar.system.removeStatusItem(item)
            statusItem = nil
        }
    }

    @objc private func togglePopover(_ sender: Any?) {
        guard let popover, let button = statusItem?.button else { return }
        if popover.isShown {
            popover.performClose(sender)
            return
        }
        NSApp.activate(ignoringOtherApps: true)
        popover.show(relativeTo: button.bounds, of: button, preferredEdge: .minY)
        contentController?.refresh()
    }
}

// MARK: - Popover 主视图控制器

private final class MenuBarPopoverViewController: NSViewController {
    private let api: APIClient
    private let onClose: () -> Void
    private let onOpenMain: () -> Void
    private let onNavigate: (String) -> Void
    private let onCommandPalette: () -> Void
    private let onQuit: () -> Void

    private let statusPill = Pill(text: "读取中", tint: Theme.color("muted"))
    private let wechatDot = Dot(color: Theme.color("faint"), size: 7)
    private let onebotDot = Dot(color: Theme.color("faint"), size: 7)
    private let botDot = Dot(color: Theme.color("faint"), size: 7)
    private let mutePill = Pill(text: "正常", tint: Theme.color("ok"))

    private let muteButton = ActionButton("静音 1h")
    private let draftsCaption = NSTextField(labelWithString: "加载中")
    private let draftsStack = FillStack()
    private let toastLabel = NSTextField(labelWithString: "")

    private var healthBox: NSView?
    private var draftsBox: NSView?
    private var isMuted = false
    private var toastWork: DispatchWorkItem?
    private var dynamicButtons: [PopoverClosureButton] = []

    init(
        api: APIClient,
        onClose: @escaping () -> Void,
        onOpenMain: @escaping () -> Void,
        onNavigate: @escaping (String) -> Void,
        onCommandPalette: @escaping () -> Void,
        onQuit: @escaping () -> Void
    ) {
        self.api = api
        self.onClose = onClose
        self.onOpenMain = onOpenMain
        self.onNavigate = onNavigate
        self.onCommandPalette = onCommandPalette
        self.onQuit = onQuit
        super.init(nibName: nil, bundle: nil)
    }

    required init?(coder: NSCoder) { fatalError() }

    override func loadView() {
        let root = NSView(frame: NSRect(x: 0, y: 0, width: 360, height: 440))
        root.wantsLayer = true
        self.view = root
        buildUI(in: root)
    }

    private func buildUI(in root: NSView) {
        // 1. 顶部品牌栏
        let mark = NSView()
        mark.wantsLayer = true
        mark.layer?.cornerRadius = 8
        mark.layer?.backgroundColor = Theme.greenDeep.cgColor
        mark.translatesAutoresizingMaskIntoConstraints = false
        NSLayoutConstraint.activate([
            mark.widthAnchor.constraint(equalToConstant: 28),
            mark.heightAnchor.constraint(equalToConstant: 28),
        ])
        let markIcon = NSImageView()
        if let img = NSImage(systemSymbolName: "bubble.left.and.text.bubble.right.fill", accessibilityDescription: nil) {
            markIcon.image = img
        }
        markIcon.contentTintColor = .white
        markIcon.translatesAutoresizingMaskIntoConstraints = false
        mark.addSubview(markIcon)
        NSLayoutConstraint.activate([
            markIcon.centerXAnchor.constraint(equalTo: mark.centerXAnchor),
            markIcon.centerYAnchor.constraint(equalTo: mark.centerYAnchor),
            markIcon.widthAnchor.constraint(equalToConstant: 15),
            markIcon.heightAnchor.constraint(equalToConstant: 15),
        ])

        let title = NSTextField(labelWithString: "微信机器人")
        title.font = Theme.font(13.5, .semibold)
        title.textColor = Theme.color("ink")

        let subtitle = NSTextField(labelWithString: "数字外脑")
        subtitle.font = Theme.font(10.5)
        subtitle.textColor = Theme.color("faint")

        let brandText = NSStackView(views: [title, subtitle])
        brandText.orientation = .vertical
        brandText.alignment = .leading
        brandText.spacing = 1

        let brandSpacer = NSView()
        brandSpacer.setContentHuggingPriority(.defaultLow, for: .horizontal)

        statusPill.setContentHuggingPriority(.required, for: .horizontal)

        let refreshBtn = ActionButton("刷新", target: self, action: #selector(refreshTapped))
        refreshBtn.controlSize = .small
        refreshBtn.font = Theme.font(11, .medium)

        let headerRow = NSStackView(views: [mark, brandText, brandSpacer, statusPill, refreshBtn])
        headerRow.orientation = .horizontal
        headerRow.alignment = .centerY
        headerRow.spacing = 8
        headerRow.translatesAutoresizingMaskIntoConstraints = false

        // 2. 三灯健康条 + 静音状态
        let healthContainer = NSView()
        healthContainer.wantsLayer = true
        healthContainer.layer?.cornerRadius = 11
        healthContainer.layer?.borderWidth = 1
        healthContainer.translatesAutoresizingMaskIntoConstraints = false
        self.healthBox = healthContainer

        let lampWeChat = makeLamp(dot: wechatDot, title: "补丁微信")
        let lampOneBot = makeLamp(dot: onebotDot, title: "OneBot")
        let lampBot = makeLamp(dot: botDot, title: "Bot")
        let lampSpacer = NSView()
        lampSpacer.setContentHuggingPriority(.defaultLow, for: .horizontal)
        mutePill.setContentHuggingPriority(.required, for: .horizontal)

        let healthRow = NSStackView(views: [lampWeChat, lampOneBot, lampBot, lampSpacer, mutePill])
        healthRow.orientation = .horizontal
        healthRow.alignment = .centerY
        healthRow.spacing = 10
        healthRow.translatesAutoresizingMaskIntoConstraints = false
        healthContainer.addSubview(healthRow)
        NSLayoutConstraint.activate([
            healthRow.leadingAnchor.constraint(equalTo: healthContainer.leadingAnchor, constant: 10),
            healthRow.trailingAnchor.constraint(equalTo: healthContainer.trailingAnchor, constant: -10),
            healthRow.topAnchor.constraint(equalTo: healthContainer.topAnchor, constant: 7),
            healthRow.bottomAnchor.constraint(equalTo: healthContainer.bottomAnchor, constant: -7),
        ])

        // 3. 快捷控制行
        muteButton.controlSize = .small
        muteButton.font = Theme.font(11.5, .medium)
        muteButton.target = self
        muteButton.action = #selector(toggleMuteTapped)

        let restartBtn = ActionButton("重启 Bot", target: self, action: #selector(restartBotTapped))
        restartBtn.controlSize = .small
        restartBtn.font = Theme.font(11.5, .medium)

        let tourBtn = ActionButton("新手引导", target: self, action: #selector(tourTapped))
        tourBtn.controlSize = .small
        tourBtn.font = Theme.font(11.5, .medium)

        let quickRow = NSStackView(views: [muteButton, restartBtn, tourBtn])
        quickRow.orientation = .horizontal
        quickRow.distribution = .fillEqually
        quickRow.alignment = .centerY
        quickRow.spacing = 8
        quickRow.translatesAutoresizingMaskIntoConstraints = false

        // 4. 待审批草稿箱
        let draftsTitle = NSTextField(labelWithString: "待审批草稿")
        draftsTitle.font = Theme.font(12, .semibold)
        draftsTitle.textColor = Theme.color("ink")

        draftsCaption.font = Theme.font(10.5)
        draftsCaption.textColor = Theme.color("faint")
        draftsCaption.alignment = .right

        let draftsHeadSpacer = NSView()
        draftsHeadSpacer.setContentHuggingPriority(.defaultLow, for: .horizontal)

        let draftsHeader = NSStackView(views: [draftsTitle, draftsHeadSpacer, draftsCaption])
        draftsHeader.orientation = .horizontal
        draftsHeader.alignment = .centerY
        draftsHeader.spacing = 8
        draftsHeader.translatesAutoresizingMaskIntoConstraints = false

        let draftsContainer = NSView()
        draftsContainer.wantsLayer = true
        draftsContainer.layer?.cornerRadius = 12
        draftsContainer.layer?.borderWidth = 1
        draftsContainer.translatesAutoresizingMaskIntoConstraints = false
        self.draftsBox = draftsContainer

        draftsStack.orientation = .vertical
        draftsStack.alignment = .width
        draftsStack.spacing = 8
        draftsStack.translatesAutoresizingMaskIntoConstraints = false
        draftsContainer.addSubview(draftsStack)
        NSLayoutConstraint.activate([
            draftsStack.leadingAnchor.constraint(equalTo: draftsContainer.leadingAnchor, constant: 10),
            draftsStack.trailingAnchor.constraint(equalTo: draftsContainer.trailingAnchor, constant: -10),
            draftsStack.topAnchor.constraint(equalTo: draftsContainer.topAnchor, constant: 10),
            draftsStack.bottomAnchor.constraint(lessThanOrEqualTo: draftsContainer.bottomAnchor, constant: -10),
        ])

        // 5. 内联状态提示行
        toastLabel.font = Theme.font(11, .medium)
        toastLabel.textColor = Theme.color("faint")
        toastLabel.lineBreakMode = .byTruncatingTail
        toastLabel.stringValue = "就绪 · 点击上方按钮可即时控制"
        toastLabel.translatesAutoresizingMaskIntoConstraints = false

        // 6. 底部工具栏
        let footerDivider = NSBox()
        footerDivider.boxType = .separator
        footerDivider.translatesAutoresizingMaskIntoConstraints = false

        let intelBtn = ActionButton("推送今日情报", kind: .primary, target: self, action: #selector(sendIntelTapped))
        intelBtn.controlSize = .small
        intelBtn.font = Theme.font(11.5, .medium)

        let openMainBtn = ActionButton("打开主控台", target: self, action: #selector(openMainTapped))
        openMainBtn.controlSize = .small
        openMainBtn.font = Theme.font(11.5, .medium)

        let cmdKBtn = ActionButton("⌘K", target: self, action: #selector(commandPaletteTapped))
        cmdKBtn.controlSize = .small
        cmdKBtn.font = Theme.font(11.5, .medium)

        let quitBtn = ActionButton("退出", kind: .danger, target: self, action: #selector(quitTapped))
        quitBtn.controlSize = .small
        quitBtn.font = Theme.font(11.5, .medium)

        let footerRow = NSStackView(views: [intelBtn, openMainBtn, cmdKBtn, quitBtn])
        footerRow.orientation = .horizontal
        footerRow.alignment = .centerY
        footerRow.spacing = 6
        footerRow.translatesAutoresizingMaskIntoConstraints = false

        root.addSubview(headerRow)
        root.addSubview(healthContainer)
        root.addSubview(quickRow)
        root.addSubview(draftsHeader)
        root.addSubview(draftsContainer)
        root.addSubview(toastLabel)
        root.addSubview(footerDivider)
        root.addSubview(footerRow)

        NSLayoutConstraint.activate([
            headerRow.leadingAnchor.constraint(equalTo: root.leadingAnchor, constant: 14),
            headerRow.trailingAnchor.constraint(equalTo: root.trailingAnchor, constant: -14),
            headerRow.topAnchor.constraint(equalTo: root.topAnchor, constant: 14),

            healthContainer.leadingAnchor.constraint(equalTo: root.leadingAnchor, constant: 14),
            healthContainer.trailingAnchor.constraint(equalTo: root.trailingAnchor, constant: -14),
            healthContainer.topAnchor.constraint(equalTo: headerRow.bottomAnchor, constant: 11),

            quickRow.leadingAnchor.constraint(equalTo: root.leadingAnchor, constant: 14),
            quickRow.trailingAnchor.constraint(equalTo: root.trailingAnchor, constant: -14),
            quickRow.topAnchor.constraint(equalTo: healthContainer.bottomAnchor, constant: 9),

            draftsHeader.leadingAnchor.constraint(equalTo: root.leadingAnchor, constant: 15),
            draftsHeader.trailingAnchor.constraint(equalTo: root.trailingAnchor, constant: -15),
            draftsHeader.topAnchor.constraint(equalTo: quickRow.bottomAnchor, constant: 12),

            draftsContainer.leadingAnchor.constraint(equalTo: root.leadingAnchor, constant: 14),
            draftsContainer.trailingAnchor.constraint(equalTo: root.trailingAnchor, constant: -14),
            draftsContainer.topAnchor.constraint(equalTo: draftsHeader.bottomAnchor, constant: 6),
            draftsContainer.bottomAnchor.constraint(equalTo: toastLabel.topAnchor, constant: -8),

            toastLabel.leadingAnchor.constraint(equalTo: root.leadingAnchor, constant: 15),
            toastLabel.trailingAnchor.constraint(equalTo: root.trailingAnchor, constant: -15),
            toastLabel.bottomAnchor.constraint(equalTo: footerDivider.topAnchor, constant: -8),
            toastLabel.heightAnchor.constraint(equalToConstant: 16),

            footerDivider.leadingAnchor.constraint(equalTo: root.leadingAnchor, constant: 14),
            footerDivider.trailingAnchor.constraint(equalTo: root.trailingAnchor, constant: -14),
            footerDivider.bottomAnchor.constraint(equalTo: footerRow.topAnchor, constant: -9),
            footerDivider.heightAnchor.constraint(equalToConstant: 1),

            footerRow.leadingAnchor.constraint(equalTo: root.leadingAnchor, constant: 14),
            footerRow.trailingAnchor.constraint(equalTo: root.trailingAnchor, constant: -14),
            footerRow.bottomAnchor.constraint(equalTo: root.bottomAnchor, constant: -12),
        ])

        applySurfaceColors()
        renderDrafts([], copilotMode: "off")
    }

    private func makeLamp(dot: Dot, title: String) -> NSView {
        let label = NSTextField(labelWithString: title)
        label.font = Theme.font(11, .medium)
        label.textColor = Theme.color("muted")
        let row = NSStackView(views: [dot, label])
        row.orientation = .horizontal
        row.alignment = .centerY
        row.spacing = 5
        return row
    }

    private func applySurfaceColors() {
        let panelBg = Theme.resolved(Theme.color("panel")).cgColor
        let border = Theme.resolved(Theme.color("lineStrong")).cgColor
        healthBox?.layer?.backgroundColor = panelBg
        healthBox?.layer?.borderColor = border
        draftsBox?.layer?.backgroundColor = panelBg
        draftsBox?.layer?.borderColor = border
    }

    // MARK: - 数据刷新与渲染

    func refresh() {
        applySurfaceColors()
        api.get("/api/lifeos") { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(let payload):
                self.render(payload)
            case .failure(let error):
                self.statusPill.update("未启动", tint: Theme.color("bad"))
                self.wechatDot.setColor(Theme.color("bad"))
                self.onebotDot.setColor(Theme.color("bad"))
                self.botDot.setColor(Theme.color("bad"))
                self.draftsCaption.stringValue = "连接失败"
                self.showInlineToast(error.localizedDescription, ok: false)
            }
        }
    }

    private func render(_ payload: JSON) {
        let comps = dict(payload["components"])
        let wechatOn = componentReady(comps["wechat"])
        let onebotOn = componentReady(comps["onebot"])
        let botOn = componentReady(comps["bot"])

        wechatDot.setColor(wechatOn ? Theme.color("ok") : Theme.color("bad"))
        onebotDot.setColor(onebotOn ? Theme.color("ok") : Theme.color("bad"))
        botDot.setColor(botOn ? Theme.color("ok") : Theme.color("bad"))

        if wechatOn && onebotOn && botOn {
            statusPill.update("在线", tint: Theme.color("ok"))
        } else if wechatOn || onebotOn || botOn {
            statusPill.update("部分离线", tint: Theme.color("warn"))
        } else {
            statusPill.update("未启动", tint: Theme.color("bad"))
        }

        isMuted = flag(payload["muted"])
        mutePill.update(isMuted ? "静音中" : "正常", tint: isMuted ? Theme.color("warn") : Theme.color("ok"))
        muteButton.title = isMuted ? "取消静音" : "静音 1h"

        let drafts = list(payload["drafts"])
        let mode = str(payload["copilot_mode"])
        renderDrafts(drafts, copilotMode: mode)
    }

    private func componentReady(_ raw: Any?) -> Bool {
        if flag(raw) { return true }
        let obj = dict(raw)
        return flag(obj["running"]) || flag(obj["ok"])
    }

    private func renderDrafts(_ drafts: [JSON], copilotMode: String) {
        draftsStack.arrangedSubviews.forEach { $0.removeFromSuperview() }
        dynamicButtons.removeAll()

        let modeLabel = copilotMode.isEmpty ? "off" : copilotMode
        draftsCaption.stringValue = "\(drafts.count) 条待审 · \(modeLabel)"

        guard !drafts.isEmpty else {
            let empty = NSTextField(labelWithString: "暂无待审草稿 · 驾驶舱可一键开启影子副驾")
            empty.font = Theme.font(11.5)
            empty.textColor = Theme.color("faint")
            empty.alignment = .center
            empty.lineBreakMode = .byTruncatingTail
            let wrapper = NSView()
            empty.translatesAutoresizingMaskIntoConstraints = false
            wrapper.addSubview(empty)
            NSLayoutConstraint.activate([
                empty.leadingAnchor.constraint(equalTo: wrapper.leadingAnchor, constant: 4),
                empty.trailingAnchor.constraint(equalTo: wrapper.trailingAnchor, constant: -4),
                empty.topAnchor.constraint(equalTo: wrapper.topAnchor, constant: 44),
                empty.bottomAnchor.constraint(equalTo: wrapper.bottomAnchor, constant: -44),
            ])
            draftsStack.addArrangedSubview(wrapper)
            return
        }

        for (index, draft) in drafts.prefix(3).enumerated() {
            if index > 0 {
                let sep = NSBox()
                sep.boxType = .separator
                draftsStack.addArrangedSubview(sep)
            }

            let draftId = str(draft["id"])
            let chatName = str(draft["chat_name"])
            let variants = list(draft["variants"])
            let firstVariant = variants.first ?? [:]
            let previewRaw = str(firstVariant["text"]).trimmingCharacters(in: .whitespacesAndNewlines)
            let fallbackTrigger = str(draft["trigger_text"]).trimmingCharacters(in: .whitespacesAndNewlines)
            let previewText = !previewRaw.isEmpty ? previewRaw : (fallbackTrigger.isEmpty ? "（无草稿内容）" : fallbackTrigger)

            let nameLabel = NSTextField(labelWithString: chatName.isEmpty ? "未命名会话" : chatName)
            nameLabel.font = Theme.font(12, .semibold)
            nameLabel.textColor = Theme.resolved(Theme.color("ink"))
            nameLabel.lineBreakMode = .byTruncatingTail
            nameLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)

            let headSpacer = NSView()
            headSpacer.setContentHuggingPriority(.defaultLow, for: .horizontal)

            let approveBtn = PopoverClosureButton(title: "发", kind: .primary) { [weak self] in
                self?.approveDraft(id: draftId)
            }
            let rejectBtn = PopoverClosureButton(title: "忽略", kind: .danger) { [weak self] in
                self?.rejectDraft(id: draftId)
            }
            dynamicButtons.append(approveBtn)
            dynamicButtons.append(rejectBtn)

            let headRow = NSStackView(views: [nameLabel, headSpacer, approveBtn, rejectBtn])
            headRow.orientation = .horizontal
            headRow.alignment = .centerY
            headRow.spacing = 5

            let preview = NSTextField(labelWithString: previewText)
            preview.font = Theme.font(11)
            preview.textColor = Theme.resolved(Theme.color("muted"))
            preview.maximumNumberOfLines = 2
            preview.lineBreakMode = .byTruncatingTail
            preview.preferredMaxLayoutWidth = 310

            let itemStack = NSStackView(views: [headRow, preview])
            itemStack.orientation = .vertical
            itemStack.alignment = .width
            itemStack.spacing = 3
            draftsStack.addArrangedSubview(itemStack)
        }
    }

    // MARK: - 交互动作

    private func approveDraft(id: String) {
        showInlineToast("正在发送草稿 #\(id)…", ok: true)
        api.post("/api/lifeos/action", ["action": "copilot_approve", "id": id, "variant_index": 0]) { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(let res):
                let msg = str(res["message"])
                self.showInlineToast(msg.isEmpty ? "已发送草稿 #\(id)" : msg, ok: true)
                self.refresh()
            case .failure(let error):
                self.showInlineToast(error.localizedDescription, ok: false)
            }
        }
    }

    private func rejectDraft(id: String) {
        showInlineToast("正在忽略草稿 #\(id)…", ok: true)
        api.post("/api/lifeos/action", ["action": "copilot_reject", "id": id]) { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(let res):
                let msg = str(res["message"])
                self.showInlineToast(msg.isEmpty ? "已忽略草稿 #\(id)" : msg, ok: true)
                self.refresh()
            case .failure(let error):
                self.showInlineToast(error.localizedDescription, ok: false)
            }
        }
    }

    @objc private func refreshTapped() {
        showInlineToast("正在刷新状态…", ok: true)
        refresh()
    }

    @objc private func toggleMuteTapped() {
        let targetText = isMuted ? "正在取消静音…" : "正在开启 1 小时静音…"
        showInlineToast(targetText, ok: true)
        api.post("/api/lifeos/action", ["action": "toggle_mute", "seconds": 3600]) { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(let res):
                let msg = str(res["message"])
                self.showInlineToast(msg.isEmpty ? "已更新静音状态" : msg, ok: true)
                self.refresh()
            case .failure(let error):
                self.showInlineToast(error.localizedDescription, ok: false)
            }
        }
    }

    @objc private func restartBotTapped() {
        showInlineToast("正在重启 Bot…", ok: true)
        api.post("/api/control", ["action": "restart"]) { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(let res):
                let msg = str(res["message"])
                self.showInlineToast(msg.isEmpty ? "已重启 Bot" : msg, ok: true)
                self.refresh()
            case .failure(let error):
                self.showInlineToast(error.localizedDescription, ok: false)
            }
        }
    }

    @objc private func sendIntelTapped() {
        showInlineToast("正在生成并推送今日情报海报…", ok: true)
        api.post("/api/lifeos/action", ["action": "send_intel"]) { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(let res):
                let msg = str(res["message"])
                self.showInlineToast(msg.isEmpty ? "已推送今日情报海报卡片" : msg, ok: true)
            case .failure(let error):
                self.showInlineToast(error.localizedDescription, ok: false)
            }
        }
    }

    @objc private func tourTapped() {
        onClose()
        onOpenMain()
        onNavigate("tour")
    }

    @objc private func openMainTapped() {
        onClose()
        onOpenMain()
    }

    @objc private func commandPaletteTapped() {
        onClose()
        onOpenMain()
        onCommandPalette()
    }

    @objc private func quitTapped() {
        onClose()
        onQuit()
    }

    private func showInlineToast(_ text: String, ok: Bool) {
        toastWork?.cancel()
        toastLabel.stringValue = text
        toastLabel.textColor = Theme.resolved(ok ? Theme.color("ok") : Theme.color("bad"))
        let work = DispatchWorkItem { [weak self] in
            self?.toastLabel.textColor = Theme.resolved(Theme.color("faint"))
        }
        toastWork = work
        DispatchQueue.main.asyncAfter(deadline: .now() + 4.5, execute: work)
    }
}

// MARK: - 轻量闭包按钮

private final class PopoverClosureButton: NSButton {
    private let handler: () -> Void

    init(title: String, kind: ActionButton.Kind, handler: @escaping () -> Void) {
        self.handler = handler
        super.init(frame: .zero)
        self.title = title
        self.bezelStyle = .rounded
        self.controlSize = .mini
        self.font = Theme.font(10.5, .medium)
        self.target = self
        self.action = #selector(clicked)
        self.setContentHuggingPriority(.required, for: .horizontal)
        self.setContentCompressionResistancePriority(.required, for: .horizontal)
        if #available(macOS 14.0, *) {
            bezelColor = kind == .primary ? Theme.green : nil
        }
        if kind == .primary {
            contentTintColor = .white
        } else if kind == .danger {
            contentTintColor = Theme.color("bad")
        }
    }

    required init?(coder: NSCoder) { fatalError() }

    @objc private func clicked() {
        handler()
    }
}
