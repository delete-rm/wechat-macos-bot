// 人工介入与真人级 AI 帮拟工作台：
// 双栏实时会话（4 秒无感刷新）+ 一键接管暂停 AI + 真人语感克隆 AI 3 候选帮拟 + 快捷回复一键直发。

import AppKit

final class HumanTakeoverView: NSView, NSSearchFieldDelegate, NSTextFieldDelegate {
    private let context: PageContext
    private let searchField = NSSearchField()
    private let activeCountPill = Pill(text: "0 接管中", tint: Theme.color("muted"))
    private let releaseAllBtn = ActionButton("全部交还", kind: .normal)
    private let chatListScroll = ScrollPane(spacing: 5, insets: NSEdgeInsets(top: 6, left: 6, bottom: 10, right: 6), showScroller: true)

    private let chatTitleLabel = heading("请从左侧选择会话", size: 15, weight: .semibold)
    private let takeoverStatusPill = Pill(text: "未选择", tint: Theme.color("faint"))
    private let takeoverToggleBtn = ActionButton("接管 30 分钟", kind: .primary)
    private let refreshChatBtn = ActionButton("刷新")

    private let transcriptScroll = ScrollPane(spacing: 8, insets: NSEdgeInsets(top: 10, left: 12, bottom: 12, right: 12), showScroller: true)

    // 真人级 AI 帮拟候选托盘
    private let draftTray = TakeoverDraftTray()
    private let draftHeaderLabel = NSTextField(labelWithString: "✨ AI 帮拟候选")
    private let draftMetaLabel = NSTextField(labelWithString: "")
    private let draftRerollBtn = ActionButton("换一批", kind: .normal)
    private let draftCloseBtn = ActionButton("收起", kind: .normal)
    private let draftCardsStack = NSStackView()

    // 语气选择条
    private let toneItems: [(id: String, label: String)] = [
        ("self", "像我本人"),
        ("brief", "超短速回"),
        ("eq", "高情商"),
        ("casual", "轻松幽默"),
        ("work", "职场得体"),
    ]
    private var selectedTone = "self"
    private var toneButtons: [String: ActionButton] = [:]
    private let personaBadge = Pill(text: "实时语感", tint: Theme.color("faint"))
    private let trainPersonaBtn = ActionButton("导入语料", kind: .normal)
    private var lastDraftTexts: [String] = []
    private var draftLoading = false

    private let quickRepliesHost = NSStackView()
    private let newQuickInput = NSTextField()
    private let addQuickBtn = ActionButton("+ 添加快捷语")

    private let composerField = NSTextField()
    private let aiDraftBtn = ActionButton("✨ AI 帮拟", kind: .normal)
    private let autoTakeoverCheck = NSButton(checkboxWithTitle: "发送后自动接管 30 分钟（防 AI 抢答）", target: nil, action: nil)
    private let sendBtn = ActionButton("直接发送", kind: .primary)

    private let leftPanel = TakeoverGlassBox()
    private let rightPanel = TakeoverGlassBox()

    private var allChats: [JSON] = []
    private var quickReplies: [JSON] = []
    private var selectedKey: String = ""
    private var selectedChat: JSON?
    private var chatRows: [String: TakeoverChatRow] = [:]
    private var msgToken = 0
    private var lastTranscriptSig = ""
    private var pollTimer: Timer?

    init(context: PageContext) {
        self.context = context
        super.init(frame: .zero)
        buildLayout()
        loadTakeoverState()
        startLivePoll()
    }

    required init?(coder: NSCoder) { fatalError() }

    deinit {
        pollTimer?.invalidate()
    }

    private func startLivePoll() {
        pollTimer?.invalidate()
        pollTimer = Timer.scheduledTimer(withTimeInterval: 4.0, repeats: true) { [weak self] _ in
            guard let self, self.window != nil, !self.isHiddenOrHasHiddenAncestor else { return }
            guard !self.selectedKey.isEmpty else { return }
            self.loadTranscript(for: self.selectedKey, silent: true)
        }
    }

    private func buildLayout() {
        leftPanel.translatesAutoresizingMaskIntoConstraints = false
        rightPanel.translatesAutoresizingMaskIntoConstraints = false
        addSubview(leftPanel)
        addSubview(rightPanel)

        // Left pane
        let leftTitle = heading("人工接管台", size: 13.5, weight: .semibold)
        releaseAllBtn.controlSize = .mini
        releaseAllBtn.isHidden = true
        releaseAllBtn.onTap = { [weak self] in self?.releaseAllTakeovers() }

        let leftHead = NSStackView(views: [leftTitle, Pages.flexSpacer(), activeCountPill, releaseAllBtn])
        leftHead.orientation = .horizontal
        leftHead.alignment = .centerY
        leftHead.spacing = 5
        leftHead.translatesAutoresizingMaskIntoConstraints = false

        searchField.placeholderString = "筛选群聊或好友…"
        searchField.font = Theme.font(12)
        searchField.controlSize = .small
        searchField.delegate = self
        searchField.translatesAutoresizingMaskIntoConstraints = false

        chatListScroll.translatesAutoresizingMaskIntoConstraints = false

        leftPanel.addSubview(leftHead)
        leftPanel.addSubview(searchField)
        leftPanel.addSubview(chatListScroll)

        NSLayoutConstraint.activate([
            leftHead.leadingAnchor.constraint(equalTo: leftPanel.leadingAnchor, constant: 12),
            leftHead.trailingAnchor.constraint(equalTo: leftPanel.trailingAnchor, constant: -10),
            leftHead.topAnchor.constraint(equalTo: leftPanel.topAnchor, constant: 12),

            searchField.leadingAnchor.constraint(equalTo: leftPanel.leadingAnchor, constant: 10),
            searchField.trailingAnchor.constraint(equalTo: leftPanel.trailingAnchor, constant: -10),
            searchField.topAnchor.constraint(equalTo: leftHead.bottomAnchor, constant: 8),

            chatListScroll.leadingAnchor.constraint(equalTo: leftPanel.leadingAnchor, constant: 4),
            chatListScroll.trailingAnchor.constraint(equalTo: leftPanel.trailingAnchor, constant: -4),
            chatListScroll.topAnchor.constraint(equalTo: searchField.bottomAnchor, constant: 6),
            chatListScroll.bottomAnchor.constraint(equalTo: leftPanel.bottomAnchor, constant: -6),
        ])

        // Right pane header
        chatTitleLabel.lineBreakMode = .byTruncatingTail
        chatTitleLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        takeoverStatusPill.setContentHuggingPriority(.required, for: .horizontal)

        takeoverToggleBtn.controlSize = .small
        takeoverToggleBtn.onTap = { [weak self] in self?.toggleSelectedTakeover() }

        refreshChatBtn.controlSize = .small
        refreshChatBtn.onTap = { [weak self] in
            self?.lastTranscriptSig = ""
            self?.loadTakeoverState(preserveSelection: true)
        }

        let rightHead = NSStackView(views: [
            chatTitleLabel,
            takeoverStatusPill,
            Pages.flexSpacer(),
            takeoverToggleBtn,
            refreshChatBtn,
        ])
        rightHead.orientation = .horizontal
        rightHead.alignment = .centerY
        rightHead.spacing = 8
        rightHead.translatesAutoresizingMaskIntoConstraints = false

        let div1 = hairline()
        transcriptScroll.translatesAutoresizingMaskIntoConstraints = false

        // AI Draft Tray (默认隐藏，点击「✨ AI 帮拟」后平滑展开在底部区上方)
        draftHeaderLabel.font = Theme.font(12, .semibold)
        draftHeaderLabel.textColor = Theme.resolved(Theme.green)
        draftMetaLabel.font = Theme.font(10.5)
        draftMetaLabel.textColor = Theme.resolved(Theme.color("muted"))
        draftMetaLabel.lineBreakMode = .byTruncatingTail
        draftMetaLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)

        draftRerollBtn.controlSize = .mini
        draftRerollBtn.onTap = { [weak self] in self?.requestAIDrafts(reroll: true) }

        draftCloseBtn.controlSize = .mini
        draftCloseBtn.onTap = { [weak self] in self?.draftTray.isHidden = true }

        let draftHead = NSStackView(views: [
            draftHeaderLabel,
            draftMetaLabel,
            Pages.flexSpacer(),
            draftRerollBtn,
            draftCloseBtn,
        ])
        draftHead.orientation = .horizontal
        draftHead.alignment = .centerY
        draftHead.spacing = 8

        draftCardsStack.orientation = .vertical
        draftCardsStack.alignment = .width
        draftCardsStack.spacing = 6

        let draftInner = NSStackView(views: [draftHead, draftCardsStack])
        draftInner.orientation = .vertical
        draftInner.alignment = .width
        draftInner.spacing = 8
        draftInner.translatesAutoresizingMaskIntoConstraints = false
        draftTray.addSubview(draftInner)
        NSLayoutConstraint.activate([
            draftInner.leadingAnchor.constraint(equalTo: draftTray.leadingAnchor, constant: 12),
            draftInner.trailingAnchor.constraint(equalTo: draftTray.trailingAnchor, constant: -12),
            draftInner.topAnchor.constraint(equalTo: draftTray.topAnchor, constant: 10),
            draftInner.bottomAnchor.constraint(equalTo: draftTray.bottomAnchor, constant: -10),
        ])
        draftTray.isHidden = true

        // Quick Replies section
        let qrLabel = NSTextField(labelWithString: "⚡ 一键快捷回复（点一下直接发进当前会话）")
        qrLabel.font = Theme.font(11.5, .semibold)
        qrLabel.textColor = Theme.resolved(Theme.color("muted"))

        quickRepliesHost.orientation = .vertical
        quickRepliesHost.alignment = .leading
        quickRepliesHost.spacing = 6

        newQuickInput.placeholderString = "输入新的常用快捷语（回车或点右侧保存）…"
        newQuickInput.font = Theme.font(11.5)
        newQuickInput.bezelStyle = .roundedBezel
        newQuickInput.target = self
        newQuickInput.action = #selector(addQuickReply)

        addQuickBtn.controlSize = .mini
        addQuickBtn.onTap = { [weak self] in self?.addQuickReply() }

        let addRow = NSStackView(views: [newQuickInput, addQuickBtn])
        addRow.orientation = .horizontal
        addRow.alignment = .centerY
        addRow.spacing = 8

        let qrSection = NSStackView(views: [qrLabel, quickRepliesHost, addRow])
        qrSection.orientation = .vertical
        qrSection.alignment = .width
        qrSection.spacing = 7

        // AI 帮拟语气条 + 输入框
        let toneCaption = NSTextField(labelWithString: "✨ 拟稿口吻")
        toneCaption.font = Theme.font(11, .semibold)
        toneCaption.textColor = Theme.resolved(Theme.color("muted"))
        var toneViews: [NSView] = [toneCaption]
        for item in toneItems {
            let btn = ActionButton(item.label, kind: item.id == selectedTone ? .primary : .normal)
            btn.controlSize = .mini
            let tid = item.id
            btn.onTap = { [weak self] in self?.selectTone(tid) }
            toneButtons[tid] = btn
            toneViews.append(btn)
        }
        trainPersonaBtn.controlSize = .mini
        trainPersonaBtn.toolTip = "选择微信发言蒸馏数据目录或 .jsonl 文件，本地训练专属本人语感库"
        trainPersonaBtn.onTap = { [weak self] in self?.pickAndTrainPersona() }
        toneViews.append(Pages.flexSpacer())
        toneViews.append(personaBadge)
        toneViews.append(trainPersonaBtn)
        let toneRow = NSStackView(views: toneViews)
        toneRow.orientation = .horizontal
        toneRow.alignment = .centerY
        toneRow.spacing = 5

        composerField.placeholderString = "输入回复，或写个简短意图（如「婉拒」「说明天再看」）点「✨ AI 帮拟」…"
        composerField.font = Theme.font(12.5)
        composerField.bezelStyle = .roundedBezel
        composerField.delegate = self
        composerField.target = self
        composerField.action = #selector(sendComposerText)

        aiDraftBtn.controlSize = .regular
        aiDraftBtn.toolTip = "结合你的真实微信语感、本会话记录与输入框意图，生成 3 条真人级候选回复"
        aiDraftBtn.onTap = { [weak self] in self?.requestAIDrafts(reroll: false) }

        sendBtn.controlSize = .regular
        sendBtn.onTap = { [weak self] in self?.sendComposerText() }

        autoTakeoverCheck.state = .on
        autoTakeoverCheck.font = Theme.font(11)

        let composerRow = NSStackView(views: [composerField, aiDraftBtn, sendBtn])
        composerRow.orientation = .horizontal
        composerRow.alignment = .centerY
        composerRow.spacing = 8

        let composerWrap = NSStackView(views: [toneRow, composerRow, autoTakeoverCheck])
        composerWrap.orientation = .vertical
        composerWrap.alignment = .width
        composerWrap.spacing = 7

        // 底部容器统一装在垂直栈中，draftTray 隐藏时自动零高度收起
        let bottomDock = NSStackView(views: [draftTray, hairline(), qrSection, hairline(), composerWrap])
        bottomDock.orientation = .vertical
        bottomDock.alignment = .width
        bottomDock.spacing = 9
        bottomDock.translatesAutoresizingMaskIntoConstraints = false

        rightPanel.addSubview(rightHead)
        rightPanel.addSubview(div1)
        rightPanel.addSubview(transcriptScroll)
        rightPanel.addSubview(bottomDock)

        NSLayoutConstraint.activate([
            leftPanel.leadingAnchor.constraint(equalTo: leadingAnchor),
            leftPanel.topAnchor.constraint(equalTo: topAnchor),
            leftPanel.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -10),
            leftPanel.widthAnchor.constraint(equalToConstant: 256),

            rightPanel.leadingAnchor.constraint(equalTo: leftPanel.trailingAnchor, constant: 12),
            rightPanel.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -24),
            rightPanel.topAnchor.constraint(equalTo: topAnchor),
            rightPanel.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -10),

            rightHead.leadingAnchor.constraint(equalTo: rightPanel.leadingAnchor, constant: 16),
            rightHead.trailingAnchor.constraint(equalTo: rightPanel.trailingAnchor, constant: -16),
            rightHead.topAnchor.constraint(equalTo: rightPanel.topAnchor, constant: 12),

            div1.leadingAnchor.constraint(equalTo: rightPanel.leadingAnchor, constant: 14),
            div1.trailingAnchor.constraint(equalTo: rightPanel.trailingAnchor, constant: -14),
            div1.topAnchor.constraint(equalTo: rightHead.bottomAnchor, constant: 10),
            div1.heightAnchor.constraint(equalToConstant: 1),

            transcriptScroll.leadingAnchor.constraint(equalTo: rightPanel.leadingAnchor, constant: 6),
            transcriptScroll.trailingAnchor.constraint(equalTo: rightPanel.trailingAnchor, constant: -6),
            transcriptScroll.topAnchor.constraint(equalTo: div1.bottomAnchor, constant: 4),
            transcriptScroll.bottomAnchor.constraint(equalTo: bottomDock.topAnchor, constant: -6),
            transcriptScroll.heightAnchor.constraint(greaterThanOrEqualToConstant: 140),

            bottomDock.leadingAnchor.constraint(equalTo: rightPanel.leadingAnchor, constant: 16),
            bottomDock.trailingAnchor.constraint(equalTo: rightPanel.trailingAnchor, constant: -16),
            bottomDock.bottomAnchor.constraint(equalTo: rightPanel.bottomAnchor, constant: -12),
        ])
    }

    private func hairline() -> NSView {
        let v = NSView()
        v.wantsLayer = true
        v.layer?.backgroundColor = Theme.resolved(Theme.color("line")).cgColor
        v.translatesAutoresizingMaskIntoConstraints = false
        v.heightAnchor.constraint(equalToConstant: 1).isActive = true
        return v
    }

    // MARK: - Data loading

    func loadTakeoverState(preserveSelection: Bool = false) {
        context.store.api.get("/api/takeover") { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(let payload):
                self.allChats = list(payload["chats"])
                self.quickReplies = list(payload["quick_replies"])
                let activeCount = int(payload["active_count"])
                self.activeCountPill.update(
                    activeCount > 0 ? "\(activeCount) 接管中" : "0 接管中",
                    tint: activeCount > 0 ? Theme.color("warn") : Theme.color("faint")
                )
                self.releaseAllBtn.isHidden = (activeCount == 0)
                self.updatePersonaBadge(dict(payload["persona"]))
                self.renderQuickReplies()
                self.renderChatList()
                if preserveSelection, !self.selectedKey.isEmpty,
                   let hit = self.allChats.first(where: { str($0["key"]) == self.selectedKey }) {
                    self.selectChat(hit, keepDrafts: true)
                } else if self.selectedKey.isEmpty, let first = self.allChats.first {
                    self.selectChat(first, keepDrafts: false)
                } else if !self.selectedKey.isEmpty {
                    self.loadTranscript(for: self.selectedKey, silent: false)
                }
            case .failure(let error):
                self.context.toast("读取人工接管台失败：\(error.localizedDescription)", false)
            }
        }
    }

    private func renderChatList() {
        let q = searchField.stringValue.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        let filtered = q.isEmpty ? allChats : allChats.filter {
            str($0["name"]).lowercased().contains(q) || str($0["key"]).lowercased().contains(q)
        }
        chatRows.removeAll()
        if filtered.isEmpty {
            chatListScroll.set([EmptyView(allChats.isEmpty ? "暂无会话记录" : "没有匹配的会话")])
            return
        }
        var views: [NSView] = []
        for chat in filtered.prefix(60) {
            let key = str(chat["key"])
            let row = TakeoverChatRow(chat: chat, selected: key == selectedKey)
            row.onClick = { [weak self] in self?.selectChat(chat, keepDrafts: false) }
            chatRows[key] = row
            views.append(row)
        }
        chatListScroll.set(views)
    }

    private func selectChat(_ chat: JSON, keepDrafts: Bool = false) {
        let prevKey = selectedKey
        selectedChat = chat
        selectedKey = str(chat["key"])
        for (k, row) in chatRows {
            row.isSelected = (k == selectedKey)
        }
        let name = str(chat["name"]).isEmpty ? selectedKey : str(chat["name"])
        chatTitleLabel.stringValue = name
        updateTakeoverBanner(
            active: flag(chat["takeover"]),
            remain: int(chat["takeover_remain"])
        )
        if !keepDrafts && prevKey != selectedKey {
            lastTranscriptSig = ""
            lastDraftTexts = []
            draftTray.isHidden = true
        }
        loadTranscript(for: selectedKey, silent: false)
    }

    private func updateTakeoverBanner(active: Bool, remain: Int) {
        if selectedKey.isEmpty {
            takeoverStatusPill.update("未选择", tint: Theme.color("faint"))
            takeoverToggleBtn.isEnabled = false
            return
        }
        takeoverToggleBtn.isEnabled = true
        if active {
            let mins = max(1, (remain + 59) / 60)
            takeoverStatusPill.update("● 人工接管中 · 剩 \(mins) 分钟", tint: Theme.color("warn"))
            takeoverToggleBtn.title = "交还给 AI"
            takeoverToggleBtn.setKind(.normal)
        } else {
            takeoverStatusPill.update("AI 自动托管中", tint: Theme.color("ok"))
            takeoverToggleBtn.title = "接管 30 分钟"
            takeoverToggleBtn.setKind(.primary)
        }
    }

    private func loadTranscript(for key: String, silent: Bool) {
        guard !key.isEmpty else { return }
        msgToken += 1
        let token = msgToken
        let encoded = key.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? key
        context.store.api.get("/api/chat?key=\(encoded)&limit=60") { [weak self] result in
            guard let self, self.msgToken == token, self.selectedKey == key else { return }
            switch result {
            case .success(let payload):
                let items = list(payload["items"]).filter { str($0["role"]) != "skip" }
                let lastText = items.last.map { str($0["text"]) } ?? ""
                let lastTs = items.last.map { str($0["ts"]) } ?? ""
                let sig = "\(key)|\(items.count)|\(lastTs)|\(lastText.prefix(40))"
                if silent && sig == self.lastTranscriptSig {
                    return
                }
                self.lastTranscriptSig = sig
                if items.isEmpty {
                    self.transcriptScroll.set([EmptyView("该会话暂无文字记录。")])
                    return
                }
                var bubbles: [NSView] = []
                for row in items {
                    bubbles.append(self.buildMessageRow(row))
                }
                self.transcriptScroll.set(bubbles)
                DispatchQueue.main.async {
                    let clip = self.transcriptScroll.scroll.contentView
                    let docH = self.transcriptScroll.stack.frame.height
                    let visH = clip.bounds.height
                    if docH > visH {
                        clip.scroll(to: NSPoint(x: 0, y: docH - visH))
                        self.transcriptScroll.scroll.reflectScrolledClipView(clip)
                    }
                }
            case .failure(let error):
                if !silent {
                    self.transcriptScroll.set([EmptyView("读取记录失败：\(error.localizedDescription)")])
                }
            }
        }
    }

    private func buildMessageRow(_ item: JSON) -> NSView {
        let role = str(item["role"])
        let isBot = (role == "assistant" || role == "bot" || role == "out")
        let sender = str(item["sender"]).isEmpty ? (isBot ? "我 / 机器人" : "对方") : str(item["sender"])
        let text = str(item["text"])
        let ts = clock(item["ts"])

        let who = NSTextField(labelWithString: sender)
        who.font = Theme.font(11.5, .semibold)
        who.textColor = Theme.resolved(isBot ? Theme.green : Theme.color("ink"))

        let timeLabel = NSTextField(labelWithString: ts)
        timeLabel.font = Theme.font(10)
        timeLabel.textColor = Theme.resolved(Theme.color("faint"))

        let head = NSStackView(views: [who, timeLabel, Pages.flexSpacer()])
        head.orientation = .horizontal
        head.alignment = .centerY
        head.spacing = 8

        let body = paragraph(text.isEmpty ? "（非文本消息）" : text, size: 12, color: Theme.color("ink"))
        body.isSelectable = true
        body.preferredMaxLayoutWidth = 560

        let wrap = NSView()
        wrap.wantsLayer = true
        wrap.layer?.cornerRadius = 10
        wrap.layer?.borderWidth = 1
        let dark = effectiveAppearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        wrap.layer?.backgroundColor = (isBot
            ? Theme.greenDeep.withAlphaComponent(dark ? 0.12 : 0.08)
            : Theme.resolved(Theme.color("panelSolid"))
        ).cgColor
        wrap.layer?.borderColor = (isBot
            ? Theme.green.withAlphaComponent(0.28)
            : Theme.resolved(Theme.color("line"))
        ).cgColor

        let stack = NSStackView(views: [head, body])
        stack.orientation = .vertical
        stack.alignment = .width
        stack.spacing = 4
        stack.translatesAutoresizingMaskIntoConstraints = false
        wrap.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: wrap.leadingAnchor, constant: 11),
            stack.trailingAnchor.constraint(equalTo: wrap.trailingAnchor, constant: -11),
            stack.topAnchor.constraint(equalTo: wrap.topAnchor, constant: 8),
            stack.bottomAnchor.constraint(equalTo: wrap.bottomAnchor, constant: -8),
        ])
        return wrap
    }

    // MARK: - 真人级 AI 帮拟回复

    private func updatePersonaBadge(_ info: JSON) {
        let trained = flag(info["trained"])
        let pairs = int(info["indexed_pairs"])
        if trained {
            let label = pairs > 0 ? "专属语感库 · \(pairs) 轮" : "专属语感蓝图"
            personaBadge.update(label, tint: Theme.green)
            let phrases = (info["top_phrases"] as? [Any])?.compactMap { $0 as? String }.joined(separator: " / ") ?? ""
            personaBadge.toolTip = phrases.isEmpty ? "已加载本地蒸馏语感库" : "高频口癖：\(phrases)"
        } else {
            personaBadge.update("实时语感", tint: Theme.color("faint"))
            personaBadge.toolTip = "点右侧「导入语料」可用你的历史聊天数据训练专属本人语感库"
        }
    }

    private func pickAndTrainPersona() {
        let panel = NSOpenPanel()
        panel.title = "选择微信发言蒸馏数据目录或 .jsonl 文件"
        panel.canChooseFiles = true
        panel.canChooseDirectories = true
        panel.allowsMultipleSelection = false
        guard panel.runModal() == .OK, let url = panel.url else { return }

        trainPersonaBtn.isEnabled = false
        trainPersonaBtn.title = "训练中…"
        context.toast("正在清洗语料、建索引并蒸馏本人语感，请稍候 10~20 秒…", true)
        context.store.api.post(
            "/api/takeover",
            ["action": "train_persona", "path": url.path, "use_llm_distill": true]
        ) { [weak self] result in
            guard let self else { return }
            self.trainPersonaBtn.isEnabled = true
            self.trainPersonaBtn.title = "导入语料"
            switch result {
            case .success(let res):
                self.updatePersonaBadge(dict(res["persona"]))
                let msg = str(res["message"])
                self.context.toast(msg.isEmpty ? "专属语感训练完成" : msg, true)
            case .failure(let error):
                self.context.toast("语感训练失败：\(error.localizedDescription)", false)
            }
        }
    }

    private func selectTone(_ id: String) {
        selectedTone = id
        for (k, btn) in toneButtons {
            btn.setKind(k == id ? .primary : .normal)
        }
        // 若候选面板已经展开，切口吻时直接按新口吻重生成一批
        if !draftTray.isHidden && !selectedKey.isEmpty && !draftLoading {
            requestAIDrafts(reroll: false)
        }
    }

    private func requestAIDrafts(reroll: Bool) {
        guard !selectedKey.isEmpty else {
            context.toast("请先在左侧选择一个会话", false)
            return
        }
        guard !draftLoading else { return }
        draftLoading = true
        aiDraftBtn.isEnabled = false
        aiDraftBtn.title = "拟稿中…"
        draftRerollBtn.isEnabled = false

        let hint = composerField.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
        let chatName = str(selectedChat?["name"])
        var body: JSON = [
            "action": "draft",
            "chat_key": selectedKey,
            "chat_name": chatName,
            "tone": selectedTone,
            "hint": hint,
        ]
        if reroll && !lastDraftTexts.isEmpty {
            body["avoid"] = lastDraftTexts
        }

        // 立刻展开加载态，给用户明确反馈
        draftTray.isHidden = false
        draftMetaLabel.stringValue = "正在克隆你的微信语感并结合上下文拟稿…"
        draftCardsStack.arrangedSubviews.forEach {
            draftCardsStack.removeArrangedSubview($0)
            $0.removeFromSuperview()
        }
        draftCardsStack.addArrangedSubview(paragraph("正在琢磨怎么回最像真人，请稍候 1~3 秒…", size: 11.5, color: Theme.color("muted")))

        context.store.api.post("/api/takeover", body) { [weak self] result in
            guard let self else { return }
            self.draftLoading = false
            self.aiDraftBtn.isEnabled = true
            self.aiDraftBtn.title = "✨ AI 帮拟"
            self.draftRerollBtn.isEnabled = true

            switch result {
            case .success(let res):
                let drafts = list(res["drafts"])
                if drafts.isEmpty {
                    self.draftTray.isHidden = true
                    self.context.toast("模型未返回候选回复，请重试", false)
                    return
                }
                self.lastDraftTexts = drafts.map { str($0["text"]) }.filter { !$0.isEmpty }
                let style = dict(res["style"])
                let samples = int(style["sample_count"])
                let personaTrained = flag(style["persona_trained"])
                let retrieved = int(style["retrieved_count"])
                let ms = int(res["elapsed_ms"])
                let toneLabel = str(res["tone_label"]).isEmpty ? "像我本人" : str(res["tone_label"])
                let styleHint: String
                if personaTrained {
                    styleHint = retrieved > 0
                        ? "专属语感库命中 \(retrieved) 条相似历史 · \(toneLabel) · \(ms)ms"
                        : "专属语感蓝图 · \(toneLabel) · \(ms)ms"
                } else if samples > 0 {
                    styleHint = "已克隆你 \(samples) 条真实语感 · \(toneLabel) · \(ms)ms"
                } else {
                    styleHint = "真人口语模式 · \(toneLabel) · \(ms)ms"
                }
                self.draftMetaLabel.stringValue = styleHint
                self.renderDraftCards(drafts)
            case .failure(let error):
                self.draftTray.isHidden = true
                self.context.toast(error.localizedDescription, false)
            }
        }
    }

    private func renderDraftCards(_ drafts: [JSON]) {
        draftCardsStack.arrangedSubviews.forEach {
            draftCardsStack.removeArrangedSubview($0)
            $0.removeFromSuperview()
        }
        for (idx, item) in drafts.prefix(3).enumerated() {
            let label = str(item["label"]).isEmpty ? "候选 \(idx + 1)" : str(item["label"])
            let text = str(item["text"])
            let why = str(item["why"])
            guard !text.isEmpty else { continue }

            let card = NSView()
            card.wantsLayer = true
            card.layer?.cornerRadius = 9
            card.layer?.borderWidth = 1
            card.layer?.backgroundColor = Theme.resolved(Theme.color("panelSolid")).cgColor
            card.layer?.borderColor = (idx == 0 ? Theme.green.withAlphaComponent(0.36) : Theme.resolved(Theme.color("line"))).cgColor

            let tag = Pill(text: label, tint: idx == 0 ? Theme.green : Theme.color("muted"))
            let whyLabel = NSTextField(labelWithString: why)
            whyLabel.font = Theme.font(10.5)
            whyLabel.textColor = Theme.resolved(Theme.color("faint"))
            whyLabel.lineBreakMode = .byTruncatingTail
            whyLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)

            let fillBtn = ActionButton("填入微调", kind: .normal)
            fillBtn.controlSize = .mini
            fillBtn.onTap = { [weak self] in
                guard let self else { return }
                self.composerField.stringValue = text
                self.window?.makeFirstResponder(self.composerField)
                self.context.toast("已填入输入框，改完按回车发送", true)
            }

            let fireBtn = ActionButton("一键直发", kind: idx == 0 ? .primary : .normal)
            fireBtn.controlSize = .mini
            fireBtn.onTap = { [weak self] in
                self?.sendManualReply(text, sourceHint: "AI 拟稿「\(label)」") { ok in
                    if ok { self?.draftTray.isHidden = true }
                }
            }

            let top = NSStackView(views: [tag, whyLabel, Pages.flexSpacer(), fillBtn, fireBtn])
            top.orientation = .horizontal
            top.alignment = .centerY
            top.spacing = 6

            let body = paragraph(text, size: 12.5, color: Theme.color("ink"))
            body.isSelectable = true
            body.preferredMaxLayoutWidth = 580

            let stack = NSStackView(views: [top, body])
            stack.orientation = .vertical
            stack.alignment = .width
            stack.spacing = 5
            stack.translatesAutoresizingMaskIntoConstraints = false
            card.addSubview(stack)
            NSLayoutConstraint.activate([
                stack.leadingAnchor.constraint(equalTo: card.leadingAnchor, constant: 10),
                stack.trailingAnchor.constraint(equalTo: card.trailingAnchor, constant: -10),
                stack.topAnchor.constraint(equalTo: card.topAnchor, constant: 8),
                stack.bottomAnchor.constraint(equalTo: card.bottomAnchor, constant: -8),
            ])
            draftCardsStack.addArrangedSubview(card)
        }
    }

    private func renderQuickReplies() {
        quickRepliesHost.arrangedSubviews.forEach {
            quickRepliesHost.removeArrangedSubview($0)
            $0.removeFromSuperview()
        }
        guard !quickReplies.isEmpty else {
            quickRepliesHost.addArrangedSubview(paragraph("还没有快捷回复，在下方输入框添加一条吧。", size: 11, color: Theme.color("faint")))
            return
        }

        // 每行放 3 个快捷回复芯片，整洁不拥挤
        var idx = 0
        while idx < quickReplies.count {
            let row = NSStackView()
            row.orientation = .horizontal
            row.alignment = .centerY
            row.spacing = 7
            let end = min(idx + 3, quickReplies.count)
            for i in idx..<end {
                let qr = quickReplies[i]
                let qid = str(qr["id"])
                let title = str(qr["title"]).isEmpty ? String(str(qr["text"]).prefix(10)) : str(qr["title"])
                let text = str(qr["text"])

                let chip = ActionButton(title, kind: .normal)
                chip.controlSize = .small
                chip.toolTip = text
                chip.onTap = { [weak self] in
                    self?.sendQuickText(text, label: title)
                }

                // 超过 1 条时每条都支持删除，方便完全自定义
                if quickReplies.count > 1 {
                    let del = ActionButton("×", kind: .danger)
                    del.controlSize = .mini
                    del.toolTip = "删除快捷语「\(title)」"
                    del.onTap = { [weak self] in self?.deleteQuickReply(qid) }
                    let pair = NSStackView(views: [chip, del])
                    pair.orientation = .horizontal
                    pair.alignment = .centerY
                    pair.spacing = 2
                    row.addArrangedSubview(pair)
                } else {
                    row.addArrangedSubview(chip)
                }
            }
            row.addArrangedSubview(Pages.flexSpacer())
            quickRepliesHost.addArrangedSubview(row)
            idx = end
        }
    }

    // MARK: - Actions

    private func toggleSelectedTakeover() {
        guard !selectedKey.isEmpty else {
            context.toast("请先在左侧选择一个会话", false)
            return
        }
        let currentlyActive = flag(selectedChat?["takeover"])
        let action = currentlyActive ? "release" : "takeover"
        takeoverToggleBtn.isEnabled = false
        context.store.api.post(
            "/api/takeover",
            ["action": action, "chat_key": selectedKey, "seconds": 1800]
        ) { [weak self] result in
            guard let self else { return }
            self.takeoverToggleBtn.isEnabled = true
            switch result {
            case .success(let res):
                let active = flag(res["takeover"])
                let remain = int(res["remain"])
                self.updateTakeoverBanner(active: active, remain: remain)
                self.context.toast(str(res["message"]).isEmpty ? "已更新接管状态" : str(res["message"]), true)
                self.loadTakeoverState(preserveSelection: true)
            case .failure(let error):
                self.context.toast(error.localizedDescription, false)
            }
        }
    }

    private func releaseAllTakeovers() {
        releaseAllBtn.isEnabled = false
        context.store.api.post("/api/takeover", ["action": "release_all"]) { [weak self] result in
            guard let self else { return }
            self.releaseAllBtn.isEnabled = true
            switch result {
            case .success(let res):
                self.context.toast(str(res["message"]).isEmpty ? "已全部交还 AI" : str(res["message"]), true)
                self.loadTakeoverState(preserveSelection: true)
            case .failure(let error):
                self.context.toast(error.localizedDescription, false)
            }
        }
    }

    private func sendQuickText(_ text: String, label: String) {
        sendManualReply(text, sourceHint: "快捷回复「\(label)」")
    }

    @objc private func sendComposerText() {
        let text = composerField.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else {
            context.toast("先输入回复内容，或点「✨ AI 帮拟」/ 快捷回复", false)
            return
        }
        sendManualReply(text, sourceHint: "人工回复") { [weak self] ok in
            if ok {
                self?.composerField.stringValue = ""
                self?.draftTray.isHidden = true
            }
        }
    }

    private func sendManualReply(_ text: String, sourceHint: String, done: ((Bool) -> Void)? = nil) {
        guard !selectedKey.isEmpty else {
            context.toast("请先在左侧选择一个会话", false)
            done?(false)
            return
        }
        sendBtn.isEnabled = false
        sendBtn.title = "发送中…"
        let autoTakeover = (autoTakeoverCheck.state == .on)
        context.store.api.post(
            "/api/takeover",
            [
                "action": "send",
                "chat_key": selectedKey,
                "text": text,
                "auto_takeover": autoTakeover,
                "seconds": 1800,
            ]
        ) { [weak self] result in
            guard let self else { return }
            self.sendBtn.isEnabled = true
            self.sendBtn.title = "直接发送"
            switch result {
            case .success(let res):
                let msg = str(res["message"])
                self.context.toast(msg.isEmpty ? "\(sourceHint)已发出" : msg, true)
                self.lastTranscriptSig = ""
                self.loadTakeoverState(preserveSelection: true)
                done?(true)
            case .failure(let error):
                self.context.toast("发送失败：\(error.localizedDescription)", false)
                done?(false)
            }
        }
    }

    @objc private func addQuickReply() {
        let text = newQuickInput.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else {
            context.toast("请先输入要保存的快捷回复文字", false)
            return
        }
        context.store.api.post(
            "/api/takeover",
            ["action": "add_quick", "text": text]
        ) { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(let res):
                self.newQuickInput.stringValue = ""
                self.quickReplies = list(res["quick_replies"])
                self.renderQuickReplies()
                self.context.toast(str(res["message"]).isEmpty ? "已添加快捷回复" : str(res["message"]), true)
            case .failure(let error):
                self.context.toast(error.localizedDescription, false)
            }
        }
    }

    private func deleteQuickReply(_ id: String) {
        context.store.api.post(
            "/api/takeover",
            ["action": "delete_quick", "id": id]
        ) { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(let res):
                self.quickReplies = list(res["quick_replies"])
                self.renderQuickReplies()
                self.context.toast("已删除快捷回复", true)
            case .failure(let error):
                self.context.toast(error.localizedDescription, false)
            }
        }
    }

    // MARK: - Search Delegate

    func controlTextDidChange(_ obj: Notification) {
        if (obj.object as? NSSearchField) === searchField {
            renderChatList()
        }
    }
}

private final class TakeoverDraftTray: NSView {
    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        layer?.cornerRadius = 11
        layer?.borderWidth = 1
        applyColors()
    }

    required init?(coder: NSCoder) { fatalError() }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        applyColors()
    }

    private func applyColors() {
        let dark = effectiveAppearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        layer?.backgroundColor = Theme.greenDeep.withAlphaComponent(dark ? 0.10 : 0.06).cgColor
        layer?.borderColor = Theme.green.withAlphaComponent(0.32).cgColor
    }
}

private final class TakeoverGlassBox: NSView {
    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        layer?.cornerRadius = 14
        layer?.borderWidth = 1
        applyColors()
    }

    required init?(coder: NSCoder) { fatalError() }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        applyColors()
    }

    private func applyColors() {
        layer?.backgroundColor = Theme.resolved(Theme.color("panel")).cgColor
        layer?.borderColor = Theme.resolved(Theme.color("lineStrong")).cgColor
    }
}

private final class TakeoverChatRow: NSView {
    var onClick: (() -> Void)?
    var isSelected: Bool { didSet { applyStyle() } }
    private var hovered = false { didSet { applyStyle() } }
    private var tracking: NSTrackingArea?
    private let nameLabel: NSTextField
    private let kindPill: Pill
    private let takeoverPill: Pill?

    init(chat: JSON, selected: Bool) {
        self.isSelected = selected
        let key = str(chat["key"])
        let name = str(chat["name"]).isEmpty ? key : str(chat["name"])
        let isGroup = key.hasPrefix("group:") || str(chat["chat_type"]) == "group"
        let active = flag(chat["takeover"])

        self.nameLabel = NSTextField(labelWithString: name)
        self.kindPill = Pill(text: isGroup ? "群" : "私聊", tint: isGroup ? Theme.green : Theme.color("muted"))
        self.takeoverPill = active ? Pill(text: "接管中", tint: Theme.color("warn")) : nil
        super.init(frame: .zero)

        wantsLayer = true
        layer?.cornerRadius = 9
        layer?.borderWidth = 1

        nameLabel.font = Theme.font(12, .medium)
        nameLabel.lineBreakMode = .byTruncatingTail
        nameLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)

        var views: [NSView] = [nameLabel, Pages.flexSpacer()]
        if let tp = takeoverPill { views.append(tp) }
        views.append(kindPill)

        let row = NSStackView(views: views)
        row.orientation = .horizontal
        row.alignment = .centerY
        row.spacing = 5
        row.translatesAutoresizingMaskIntoConstraints = false
        addSubview(row)
        NSLayoutConstraint.activate([
            row.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 10),
            row.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -8),
            row.topAnchor.constraint(equalTo: topAnchor, constant: 8),
            row.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -8),
        ])
        applyStyle()
    }

    required init?(coder: NSCoder) { fatalError() }

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        if let tracking { removeTrackingArea(tracking) }
        let area = NSTrackingArea(
            rect: bounds,
            options: [.mouseEnteredAndExited, .activeAlways, .inVisibleRect],
            owner: self,
            userInfo: nil
        )
        addTrackingArea(area)
        tracking = area
    }

    override func resetCursorRects() {
        super.resetCursorRects()
        addCursorRect(bounds, cursor: .pointingHand)
    }

    override func mouseEntered(with event: NSEvent) { hovered = true }
    override func mouseExited(with event: NSEvent) { hovered = false }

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

    private func applyStyle() {
        if isSelected {
            layer?.backgroundColor = Theme.greenDeep.withAlphaComponent(0.18).cgColor
            layer?.borderColor = Theme.green.withAlphaComponent(0.42).cgColor
            nameLabel.textColor = Theme.resolved(Theme.color("ink"))
            nameLabel.font = Theme.font(12, .semibold)
        } else if hovered {
            layer?.backgroundColor = Theme.resolved(Theme.color("navItemHover")).cgColor
            layer?.borderColor = Theme.resolved(Theme.color("line")).cgColor
            nameLabel.textColor = Theme.resolved(Theme.color("ink"))
            nameLabel.font = Theme.font(12, .medium)
        } else {
            layer?.backgroundColor = NSColor.clear.cgColor
            layer?.borderColor = NSColor.clear.cgColor
            nameLabel.textColor = Theme.resolved(Theme.color("muted"))
            nameLabel.font = Theme.font(12, .medium)
        }
    }
}
