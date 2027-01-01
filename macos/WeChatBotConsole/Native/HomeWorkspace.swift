// 驾驶舱（首页）与新手引导与操作手册。纯原生 AppKit。

import AppKit

enum HomeWorkspace {
    private static let tourCollapsedKey = "wxbot.tourCollapsed"

    // MARK: - 驾驶舱首页

    static func home(_ context: PageContext) -> NSView {
        ActionProxy.shared.resetDynamic()
        let column = ScrollColumn()

        guard let payload = context.store.page else {
            column.set([skeletonCard(title: "驾驶舱", message: "正在读取运行状态、新手引导与待办草稿…")])
            return column
        }

        if let error = payload["error"] as? String, !error.isEmpty, payload["ok"] as? Bool != true {
            let errCard = GlassCard(title: "驾驶舱", caption: "暂不可用")
            errCard.content.addArrangedSubview(EmptyView(error))
            let retry = ActionProxy.shared.bind(ActionButton("重试", kind: .primary)) {
                context.reload()
            }
            retry.setContentHuggingPriority(.required, for: .horizontal)
            let row = NSStackView(views: [retry, Pages.flexSpacer()])
            row.orientation = .horizontal
            row.alignment = .centerY
            errCard.content.addArrangedSubview(row)
            column.set([errCard])
            return column
        }

        let tourCard = buildHomeTourCard(payload: payload, context: context)
        let healthCard = buildHealthControlCard(payload: payload, context: context)
        let presetsCard = buildPresetsCard(payload: payload, context: context)
        let pendingCard = buildPendingCard(payload: payload, context: context)

        column.set([tourCard, healthCard, presetsCard, pendingCard])
        return column
    }

    // MARK: - 新手引导与操作手册

    static func tour(_ context: PageContext) -> NSView {
        ActionProxy.shared.resetDynamic()
        let column = ScrollColumn()

        let payload = context.store.page ?? [:]
        let checklistCard = buildFullChecklistCard(payload: payload, context: context)
        let scenariosCard = buildSixScenariosCard(context: context)
        let shortcutsCard = buildShortcutsCard()

        column.set([checklistCard, scenariosCard, shortcutsCard])
        return column
    }

    // MARK: - Card 1: 首屏交互式新手引导

    private static func buildHomeTourCard(payload: JSON, context: PageContext) -> GlassCard {
        let tutorial = dict(payload["tutorial"])
        let steps = resolvedSteps(from: tutorial)
        let completed = tutorial["completed"] != nil
            ? int(tutorial["completed"])
            : steps.filter { flag($0["ok"]) }.count
        let total = max(int(tutorial["total"]), steps.count)
        let allReady = flag(tutorial["all_ready"]) || (total > 0 && completed >= total)

        let defaults = UserDefaults.standard
        let hasPref = defaults.object(forKey: tourCollapsedKey) != nil
        let isCollapsed: Bool
        if hasPref {
            isCollapsed = defaults.bool(forKey: tourCollapsedKey)
        } else {
            // 未全部完成且从未显式收起时，始终展开。
            isCollapsed = allReady
        }

        let card = GlassCard(
            title: "新手上手引导 · 已完成 \(completed)/\(total) 步",
            caption: allReady ? "全部就绪" : "按步骤点右侧按钮即可"
        )

        let toggleBtn = ActionProxy.shared.bind(ActionButton(isCollapsed ? "展开引导" : "收起引导")) {
            UserDefaults.standard.set(!isCollapsed, forKey: tourCollapsedKey)
            context.store.onChange?()
        }
        toggleBtn.controlSize = .small
        toggleBtn.setContentHuggingPriority(.required, for: .horizontal)

        let fullTourBtn = ActionProxy.shared.bind(ActionButton("完整教程")) {
            context.navigate("tour")
        }
        fullTourBtn.controlSize = .small
        fullTourBtn.setContentHuggingPriority(.required, for: .horizontal)

        let summaryText = allReady
            ? "5 步核心准备已全部完成，随时可以按 ⌘K 搜索任意功能或查看完整手册。"
            : "照着下面未变绿的步骤依次点一次，2 分钟内即可让微信机器人与数字外脑顺利开跑。"
        let summaryLabel = paragraph(summaryText, size: 11.5, color: Theme.color("muted"))
        summaryLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)

        let bar = NSStackView(views: [summaryLabel, Pages.flexSpacer(), toggleBtn, fullTourBtn])
        bar.orientation = .horizontal
        bar.alignment = .centerY
        bar.spacing = 8
        card.content.addArrangedSubview(bar)
        card.content.addArrangedSubview(LinearProgressBar(progress: total > 0 ? Double(completed) / Double(total) : 0))

        if !isCollapsed {
            appendChecklistSteps(steps, into: card, context: context)
        }
        return card
    }

    // MARK: - Card 2: 三灯健康与快捷控制台

    private static func buildHealthControlCard(payload: JSON, context: PageContext) -> GlassCard {
        let comps = dict(payload["components"])
        let wechatOk = comps["wechat"] != nil
            ? flag(comps["wechat"])
            : flag(context.store.component("wechat")["running"])
        let onebotOk = comps["onebot"] != nil
            ? flag(comps["onebot"])
            : flag(context.store.component("onebot")["running"])
        let botOk = comps["bot"] != nil
            ? flag(comps["bot"])
            : flag(context.store.component("bot")["running"])

        let muted = flag(payload["muted"])
        let muteRemain = int(payload["mute_remain"])
        let firewall = dict(payload["firewall"])
        let guardEnabled = firewall["guard_enabled"] != nil ? flag(firewall["guard_enabled"]) : true
        let mcp = dict(payload["mcp"])
        let mcpServers = (mcp["servers"] as? [Any])?.count ?? 0
        let mcpTools = int(mcp["tool_count"])

        let allOnline = wechatOk && onebotOk && botOk
        let card = GlassCard(
            title: "运行状态与一键控制",
            caption: allOnline ? "三灯全绿" : (botOk ? "Bot 运行中" : "待启动")
        )

        let muteMinutes = max(1, (muteRemain + 59) / 60)
        let muteText = muted ? "全局静音 · 剩 \(muteMinutes) 分钟" : "全局静音 · 关"
        let pillsRow = NSStackView(views: [
            compactPill(wechatOk ? "补丁微信 · 在线" : "补丁微信 · 未启动", tint: wechatOk ? Theme.color("ok") : Theme.color("bad")),
            compactPill(onebotOk ? "OneBot · 在线" : "OneBot · 离线", tint: onebotOk ? Theme.color("ok") : Theme.color("bad")),
            compactPill(botOk ? "Bot · 运行中" : "Bot · 已停止", tint: botOk ? Theme.color("ok") : Theme.color("bad")),
            compactPill(muteText, tint: muted ? Theme.color("warn") : Theme.color("ok")),
            compactPill(guardEnabled ? "五层防线 · 开" : "五层防线 · 关", tint: guardEnabled ? Theme.color("ok") : Theme.color("warn")),
            compactPill("MCP · \(mcpServers) 服务 / \(mcpTools) 工具", tint: mcpServers > 0 ? Theme.green : Theme.color("muted")),
            Pages.flexSpacer(),
        ])
        pillsRow.orientation = .horizontal
        pillsRow.alignment = .centerY
        pillsRow.spacing = 6
        card.content.addArrangedSubview(pillsRow)

        let startBtn = ActionProxy.shared.bind(ActionButton("一键启动", kind: .primary)) {
            Pages.control("start", context)
        }
        startBtn.setContentHuggingPriority(.required, for: .horizontal)

        let restartBtn = ActionProxy.shared.bind(ActionButton("重启 Bot")) {
            Pages.control("restart", context)
        }
        restartBtn.setContentHuggingPriority(.required, for: .horizontal)

        let stopBtn = ActionProxy.shared.bind(ActionButton("停止", kind: .danger)) {
            Pages.control("stop", context)
        }
        stopBtn.setContentHuggingPriority(.required, for: .horizontal)

        let muteBtn = ActionProxy.shared.bind(ActionButton(muted ? "取消静音" : "静音 1 小时")) {
            postLifeOSAction(
                ["action": "toggle_mute", "seconds": 3600],
                fallback: muted ? "已取消全局静音" : "已开启全局静音 60 分钟",
                context: context
            )
        }
        muteBtn.setContentHuggingPriority(.required, for: .horizontal)

        let intelBtn = ActionProxy.shared.bind(ActionButton("推送今日情报海报")) {
            postLifeOSAction(
                ["action": "send_intel"],
                fallback: "已推送今日情报海报卡片",
                context: context
            )
        }
        intelBtn.setContentHuggingPriority(.required, for: .horizontal)

        let actionsRow = NSStackView(views: [startBtn, restartBtn, stopBtn, muteBtn, intelBtn, Pages.flexSpacer()])
        actionsRow.orientation = .horizontal
        actionsRow.alignment = .centerY
        actionsRow.spacing = 8
        card.content.addArrangedSubview(actionsRow)

        return card
    }

    // MARK: - Card 3: 4 大可并行叠加的核心能力模块

    private static func buildPresetsCard(payload: JSON, context: PageContext) -> GlassCard {
        let serverModes = list(payload["modes"])
        let modes = serverModes.isEmpty ? defaultModes : serverModes
        let activeCount = modes.filter { flag($0["enabled"]) }.count

        let card = GlassCard(
            title: "核心能力模块 · 支持并行叠加",
            caption: "已开启 \(activeCount) / \(modes.count) 个"
        )
        card.content.addArrangedSubview(paragraph(
            "每一项都是独立开关，互不冲突——例如可以同时开启「记忆记录仪 + 影子副驾 + 群聊全能助手 + 铁壁隐私防线」。",
            size: 11.5,
            color: Theme.color("muted")
        ))

        var index = 0
        while index < modes.count {
            let row = NSStackView()
            row.orientation = .horizontal
            row.alignment = .top
            row.distribution = .fillEqually
            row.spacing = 12

            let left = buildModeTile(modes[index], context: context)
            row.addArrangedSubview(left)

            if index + 1 < modes.count {
                let right = buildModeTile(modes[index + 1], context: context)
                row.addArrangedSubview(right)
                left.heightAnchor.constraint(equalTo: right.heightAnchor).isActive = true
            } else {
                let filler = NSView()
                row.addArrangedSubview(filler)
            }
            card.content.addArrangedSubview(row)
            index += 2
        }

        return card
    }

    private static func buildModeTile(_ item: JSON, context: PageContext) -> NSView {
        let id = str(item["id"])
        let title = str(item["title"])
        let badge = str(item["badge"])
        let subtitle = str(item["subtitle"])
        let enabled = flag(item["enabled"])

        return ModeToggleTile(
            id: id,
            title: title.isEmpty ? id : title,
            badge: badge,
            subtitle: subtitle,
            enabled: enabled
        ) { nextState, tile in
            tile.setBusy(true)
            context.store.api.post(
                "/api/lifeos/action",
                ["action": "toggle_mode", "mode": id, "enabled": nextState]
            ) { result in
                tile.setBusy(false)
                switch result {
                case .success(let res):
                    let finalEnabled = res["enabled"] != nil ? flag(res["enabled"]) : nextState
                    tile.setEnabledState(finalEnabled)
                    let msg = str(res["message"])
                    context.toast(
                        msg.isEmpty ? "已\(finalEnabled ? "开启" : "关闭")「\(title)」" : msg,
                        true
                    )
                    context.store.load()
                    context.reload()
                case .failure(let error):
                    tile.setEnabledState(!nextState)
                    context.toast(error.localizedDescription, false)
                }
            }
        }
    }

    // MARK: - Card 4: 待你拍板（影子副驾草稿 + 远程审批工单）

    private static func buildPendingCard(payload: JSON, context: PageContext) -> GlassCard {
        let drafts = list(payload["drafts"])
        let approvals = list(payload["approvals"])
        let copilotMode = str(payload["copilot_mode"])
        let totalPending = drafts.count + approvals.count

        let card = GlassCard(
            title: "待你拍板",
            caption: totalPending == 0 ? "已全部清空" : "\(drafts.count) 条草稿 · \(approvals.count) 个工单"
        )

        if drafts.isEmpty && approvals.isEmpty {
            let modeDesc = (copilotMode.isEmpty || copilotMode == "off")
                ? "当前影子副驾尚未开启，点下方按钮一键启用「个人数字外脑」，以后 AI 拟好的群聊回复会先送到这里等你点头。也可以随时按 ⌘K 搜任何功能。"
                : "影子副驾（\(copilotMode)）运行中，目前没有待审草稿或远程审批工单。随时按 ⌘K 快速搜索任意页面或配置。"
            card.content.addArrangedSubview(EmptyView(modeDesc))

            var buttons: [NSView] = []
            if copilotMode.isEmpty || copilotMode == "off" {
                let enableBtn = ActionProxy.shared.bind(ActionButton("一键开启影子副驾", kind: .primary)) {
                    postLifeOSAction(
                        ["action": "apply_preset", "preset": "lifeos"],
                        fallback: "已启用「个人数字外脑」并开启影子副驾",
                        reloadStore: true,
                        context: context
                    )
                }
                enableBtn.controlSize = .small
                enableBtn.setContentHuggingPriority(.required, for: .horizontal)
                buttons.append(enableBtn)
            }
            let openSettings = ActionProxy.shared.bind(ActionButton("调整副驾设置")) {
                context.navigate("settings_hub")
            }
            openSettings.controlSize = .small
            openSettings.setContentHuggingPriority(.required, for: .horizontal)
            buttons.append(openSettings)

            let row = NSStackView(views: [Pages.flexSpacer()] + buttons + [Pages.flexSpacer()])
            row.orientation = .horizontal
            row.alignment = .centerY
            row.spacing = 8
            card.content.addArrangedSubview(row)
            return card
        }

        if !drafts.isEmpty {
            let sectionHead = NSStackView(views: [
                heading("影子副驾 · 待审草稿", size: 12.5, weight: .semibold),
                compactPill("\(drafts.count) 条", tint: Theme.green),
                Pages.flexSpacer(),
            ])
            sectionHead.orientation = .horizontal
            sectionHead.alignment = .centerY
            sectionHead.spacing = 8
            card.content.addArrangedSubview(sectionHead)

            for (index, draft) in drafts.enumerated() {
                if index > 0 { card.content.addArrangedSubview(separator()) }
                let draftId = str(draft["id"])
                let chatName = str(draft["chat_name"])
                let triggerText = str(draft["trigger_text"])
                let variants = list(draft["variants"])
                let firstVariant = variants.first ?? [:]
                let tone = str(firstVariant["tone"])
                let variantText = str(firstVariant["text"])

                var headViews: [NSView] = [
                    compactPill("#\(draftId.isEmpty ? "\(index + 1)" : draftId)", tint: Theme.green),
                    heading(chatName.isEmpty ? "未命名会话" : chatName, size: 12.5, weight: .semibold),
                ]
                if !tone.isEmpty {
                    headViews.append(compactPill(tone, tint: Theme.color("muted")))
                }
                headViews.append(Pages.flexSpacer())
                let headRow = NSStackView(views: headViews)
                headRow.orientation = .horizontal
                headRow.alignment = .centerY
                headRow.spacing = 8
                card.content.addArrangedSubview(headRow)

                if !triggerText.isEmpty {
                    card.content.addArrangedSubview(paragraph(
                        "触发消息：\(triggerText)",
                        size: 11,
                        color: Theme.color("faint")
                    ))
                }
                card.content.addArrangedSubview(paragraph(
                    variantText.isEmpty ? "（无候选草稿内容）" : variantText,
                    size: 12,
                    color: Theme.color("ink")
                ))

                let approveBtn = ActionProxy.shared.bind(ActionButton("一键发送", kind: .primary)) {
                    postLifeOSAction(
                        ["action": "copilot_approve", "id": draftId, "variant_index": 0],
                        fallback: "已发送草稿 #\(draftId)",
                        context: context
                    )
                }
                approveBtn.controlSize = .small
                approveBtn.setContentHuggingPriority(.required, for: .horizontal)

                let rejectBtn = ActionProxy.shared.bind(ActionButton("忽略", kind: .danger)) {
                    postLifeOSAction(
                        ["action": "copilot_reject", "id": draftId],
                        fallback: "已忽略草稿 #\(draftId)",
                        context: context
                    )
                }
                rejectBtn.controlSize = .small
                rejectBtn.setContentHuggingPriority(.required, for: .horizontal)

                let btnRow = NSStackView(views: [approveBtn, rejectBtn, Pages.flexSpacer()])
                btnRow.orientation = .horizontal
                btnRow.alignment = .centerY
                btnRow.spacing = 8
                card.content.addArrangedSubview(btnRow)
            }
        }

        if !approvals.isEmpty {
            if !drafts.isEmpty { card.content.addArrangedSubview(separator()) }
            let sectionHead = NSStackView(views: [
                heading("远程运维 · 待审批工单", size: 12.5, weight: .semibold),
                compactPill("\(approvals.count) 个", tint: Theme.color("warn")),
                Pages.flexSpacer(),
            ])
            sectionHead.orientation = .horizontal
            sectionHead.alignment = .centerY
            sectionHead.spacing = 8
            card.content.addArrangedSubview(sectionHead)

            for (index, item) in approvals.enumerated() {
                if index > 0 { card.content.addArrangedSubview(separator()) }
                let appId = str(item["id"])
                let summary = str(item["summary"])

                let confirmBtn = ActionProxy.shared.bind(ActionButton("确认放行", kind: .primary)) {
                    postLifeOSAction(
                        ["action": "remote_confirm", "id": appId],
                        fallback: "已确认放行工单 #\(appId)",
                        context: context
                    )
                }
                confirmBtn.controlSize = .small
                confirmBtn.setContentHuggingPriority(.required, for: .horizontal)

                let cancelBtn = ActionProxy.shared.bind(ActionButton("取消", kind: .danger)) {
                    postLifeOSAction(
                        ["action": "remote_cancel", "id": appId],
                        fallback: "已取消工单 #\(appId)",
                        context: context
                    )
                }
                cancelBtn.controlSize = .small
                cancelBtn.setContentHuggingPriority(.required, for: .horizontal)

                let summaryLabel = heading(summary.isEmpty ? "待审批远程操作" : summary, size: 12, weight: .medium)
                summaryLabel.lineBreakMode = .byTruncatingTail
                summaryLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)

                let row = NSStackView(views: [
                    compactPill("#\(appId.isEmpty ? "\(index + 1)" : appId)", tint: Theme.color("warn")),
                    summaryLabel,
                    Pages.flexSpacer(),
                    confirmBtn,
                    cancelBtn,
                ])
                row.orientation = .horizontal
                row.alignment = .centerY
                row.spacing = 8
                card.content.addArrangedSubview(row)
            }
        }

        return card
    }

    // MARK: - Tour Page Cards

    private static func buildFullChecklistCard(payload: JSON, context: PageContext) -> GlassCard {
        let tutorial = dict(payload["tutorial"])
        let steps = resolvedSteps(from: tutorial)
        let hasLiveStatus = !tutorial.isEmpty
        let completed = tutorial["completed"] != nil
            ? int(tutorial["completed"])
            : steps.filter { flag($0["ok"]) }.count
        let total = max(int(tutorial["total"]), steps.count)

        let card = GlassCard(
            title: "5 步交互式上手清单",
            caption: hasLiveStatus ? "已完成 \(completed)/\(total) 步" : "实时检查"
        )

        let refreshBtn = ActionProxy.shared.bind(ActionButton("刷新检查状态")) {
            context.reload()
        }
        refreshBtn.controlSize = .small
        refreshBtn.setContentHuggingPriority(.required, for: .horizontal)

        let homeBtn = ActionProxy.shared.bind(ActionButton("返回驾驶舱", kind: .primary)) {
            context.navigate("home")
        }
        homeBtn.controlSize = .small
        homeBtn.setContentHuggingPriority(.required, for: .horizontal)

        let intro = paragraph(
            "按下面 5 步依次完成即可跑通整套本地微信机器人。每一步都可以直接点右侧按钮直达对应操作。",
            size: 11.5,
            color: Theme.color("muted")
        )
        intro.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)

        let headBar = NSStackView(views: [intro, Pages.flexSpacer(), refreshBtn, homeBtn])
        headBar.orientation = .horizontal
        headBar.alignment = .centerY
        headBar.spacing = 8
        card.content.addArrangedSubview(headBar)

        appendChecklistSteps(steps, into: card, context: context)
        return card
    }

    private static func buildSixScenariosCard(context: PageContext) -> GlassCard {
        let card = GlassCard(title: "日常高频 6 大用法（点一下直达）", caption: "实用指南")

        let guides: [(num: String, question: String, answer: String, buttonTitle: String?, action: (() -> Void)?)] = [
            (
                "1",
                "表情包认错了怎么教它？",
                "聊完 3 分钟内直接说「这是笔不是烟」，或点右侧按钮进「记忆与人物 · 表情包纠错馆」原地改并锁定。",
                "去表情包纠错馆",
                { context.navigate("brain_hub") }
            ),
            (
                "2",
                "怎么让它帮我看群但不乱说话？",
                "在驾驶舱点「个人数字外脑」一键预设，自动开启影子副驾草稿审批，AI 拟好回复等你确认再发。",
                "去选场景模式",
                { context.navigate("home") }
            ),
            (
                "3",
                "怎么一键生成今日情报海报？",
                "微信私聊发「今日情报」，或直接点右侧按钮立即生成并推送今日情报海报卡片。",
                "立即推送海报",
                {
                    postLifeOSAction(
                        ["action": "send_intel"],
                        fallback: "已推送今日情报海报卡片",
                        context: context
                    )
                }
            ),
            (
                "4",
                "怎么看实时聊天记录与撤回消息？",
                "进入双栏「会话现场」，左侧点选任意群或好友即可浏览对话、撤回原话与上下文透视。",
                "打开会话现场",
                { context.navigate("chats_hub") }
            ),
            (
                "5",
                "怎么查看并保护隐私安全？",
                "五层防套话与隐私脱敏默认开启；随时在「全部设置」里微调安全策略，或切换「铁壁隐私模式」。",
                "查看安全设置",
                { context.navigate("settings_hub") }
            ),
            (
                "6",
                "找不到某个功能怎么办？",
                "随时按 ⌘K 呼出全局命令面板，直接搜中文名、英文名或配置关键词即可一秒直达！",
                nil,
                nil
            ),
        ]

        for (index, item) in guides.enumerated() {
            if index > 0 { card.content.addArrangedSubview(separator()) }

            let badge = compactPill("用法 \(item.num)", tint: Theme.green)
            let qLabel = heading(item.question, size: 12.5, weight: .semibold)
            let aLabel = paragraph(item.answer, size: 11.5, color: Theme.color("muted"))
            aLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)

            let textStack = NSStackView(views: [qLabel, aLabel])
            textStack.orientation = .vertical
            textStack.alignment = .leading
            textStack.spacing = 3
            textStack.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
            textStack.setContentHuggingPriority(.defaultLow, for: .horizontal)

            var rowViews: [NSView] = [badge, textStack, Pages.flexSpacer()]
            if let buttonTitle = item.buttonTitle, let handler = item.action {
                let btn = ActionProxy.shared.bind(ActionButton(buttonTitle)) { handler() }
                btn.controlSize = .small
                btn.setContentHuggingPriority(.required, for: .horizontal)
                rowViews.append(btn)
            } else {
                rowViews.append(compactPill("按 ⌘K 搜全站", tint: Theme.color("ok")))
            }

            let row = NSStackView(views: rowViews)
            row.orientation = .horizontal
            row.alignment = .centerY
            row.spacing = 10
            card.content.addArrangedSubview(row)
        }

        return card
    }

    private static func buildShortcutsCard() -> GlassCard {
        let card = GlassCard(title: "快捷键速查卡", caption: "键盘流")
        let items: [(String, String)] = [
            ("⌘K", "呼出全局命令面板（搜中文/英文/配置名直达任意功能）"),
            ("⌘1", "切换到「驾驶舱」（首页状态、预设与待审草稿）"),
            ("⌘2", "切换到「会话现场」（实时会话、撤回拦截与时间轴）"),
            ("⌘3", "切换到「记忆与人物」（记忆大脑、表情包纠错与知识库）"),
            ("⌘4", "切换到「群聊工作台」（日报、洞察、决策与群务）"),
            ("⌘5", "切换到「系统与运维」（运行控制、部署、日志与体检）"),
            ("⌘,", "打开「全部设置」（模型、触发、隐私与外脑配置）"),
            ("⌘R", "刷新当前页数据与服务状态"),
        ]
        for (shortcut, desc) in items {
            let keyPill = compactPill(shortcut, tint: Theme.green)
            let descLabel = paragraph(desc, size: 12, color: Theme.color("ink"))
            descLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
            let row = NSStackView(views: [keyPill, descLabel, Pages.flexSpacer()])
            row.orientation = .horizontal
            row.alignment = .centerY
            row.spacing = 10
            card.content.addArrangedSubview(row)
        }
        return card
    }

    // MARK: - Shared Helpers

    private static func appendChecklistSteps(_ steps: [JSON], into card: GlassCard, context: PageContext) {
        var highlightedFirstPending = false
        for (index, step) in steps.enumerated() {
            card.content.addArrangedSubview(separator())

            let stepNum = int(step["step"]) > 0 ? int(step["step"]) : (index + 1)
            let ok = flag(step["ok"])
            let title = str(step["title"])
            let detail = str(step["detail"])
            let actionKey = str(step["action"])
            let actionLabel = str(step["action_label"])

            let badge = ok
                ? compactPill("✓", tint: Theme.color("ok"))
                : compactPill("步骤 \(stepNum)", tint: Theme.color("warn"))

            let titleLabel = heading(title.isEmpty ? "步骤 \(stepNum)" : title, size: 12.5, weight: .semibold)
            let detailLabel = paragraph(detail, size: 11.5, color: Theme.color("muted"))
            detailLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)

            let textStack = NSStackView(views: detail.isEmpty ? [titleLabel] : [titleLabel, detailLabel])
            textStack.orientation = .vertical
            textStack.alignment = .leading
            textStack.spacing = 3
            textStack.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
            textStack.setContentHuggingPriority(.defaultLow, for: .horizontal)

            var rowViews: [NSView] = [badge, textStack, Pages.flexSpacer()]
            if !actionLabel.isEmpty {
                let kind: ActionButton.Kind
                if !ok && !highlightedFirstPending {
                    kind = .primary
                    highlightedFirstPending = true
                } else {
                    kind = .normal
                }
                let btn = ActionProxy.shared.bind(ActionButton(actionLabel, kind: kind)) {
                    handleTutorialAction(actionKey, context: context)
                }
                btn.controlSize = .small
                btn.setContentHuggingPriority(.required, for: .horizontal)
                rowViews.append(btn)
            }

            let row = NSStackView(views: rowViews)
            row.orientation = .horizontal
            row.alignment = .centerY
            row.spacing = 10
            card.content.addArrangedSubview(row)
        }
    }

    private static func handleTutorialAction(_ action: String, context: PageContext) {
        switch action {
        case "open_settings:identity":
            Pages.pendingSettingsFilter = "模型"
            context.toast("已定位到模型配置项", true)
            context.navigate("settings_hub")
        case "navigate:system:deploy":
            context.toast("已切换到「系统与运维 · 部署」", true)
            context.navigate("system_hub")
        case "start_bot":
            context.toast("正在启动本地服务…", true)
            Pages.control("start", context)
        case "refresh":
            context.toast("正在重新检查发送通道与服务状态…", true)
            context.reload()
        case "send_intel":
            context.toast("正在生成今日情报海报卡片…", true)
            postLifeOSAction(
                ["action": "send_intel"],
                fallback: "已推送今日情报海报卡片",
                context: context
            )
        default:
            context.toast("正在刷新状态…", true)
            context.reload()
        }
    }

    private static func postLifeOSAction(
        _ body: JSON,
        fallback: String,
        reloadStore: Bool = false,
        context: PageContext
    ) {
        context.store.api.post("/api/lifeos/action", body) { result in
            switch result {
            case .success(let res):
                let msg = str(res["message"])
                context.toast(msg.isEmpty ? fallback : msg, true)
                if reloadStore { context.store.load() }
                context.reload()
            case .failure(let error):
                context.toast(error.localizedDescription, false)
            }
        }
    }

    private static func compactPill(_ text: String, tint: NSColor) -> Pill {
        let pill = Pill(text: text, tint: tint)
        pill.setContentHuggingPriority(.required, for: .horizontal)
        pill.setContentCompressionResistancePriority(.required, for: .horizontal)
        return pill
    }

    private static func separator() -> NSBox {
        let box = NSBox()
        box.boxType = .separator
        return box
    }

    private static func skeletonCard(title: String, message: String) -> GlassCard {
        let loading = GlassCard(title: title, caption: "加载中")
        let placeholder = NSStackView()
        placeholder.orientation = .vertical
        placeholder.alignment = .leading
        placeholder.spacing = 8
        for width: CGFloat in [0.58, 0.82, 0.44] {
            let line = SkeletonBar()
            line.widthAnchor.constraint(equalToConstant: 360 * width).isActive = true
            line.heightAnchor.constraint(equalToConstant: 10).isActive = true
            placeholder.addArrangedSubview(line)
        }
        loading.content.addArrangedSubview(placeholder)
        loading.content.addArrangedSubview(paragraph(message, size: 11, color: Theme.color("faint")))
        return loading
    }

    private static func resolvedSteps(from tutorial: JSON) -> [JSON] {
        let steps = list(tutorial["steps"])
        return steps.isEmpty ? defaultSteps : steps
    }

    private static let defaultSteps: [JSON] = [
        [
            "step": 1,
            "title": "连接你的 AI 模型",
            "ok": false,
            "detail": "先填好模型名称、接口地址（与 API Key），支持 DeepSeek / 智谱 / OpenAI / 本机 Ollama。",
            "action": "open_settings:identity",
            "action_label": "去配模型",
        ],
        [
            "step": 2,
            "title": "准备补丁微信与 4.2.1 偏移库",
            "ok": false,
            "detail": "制作独立补丁版微信副本（绝不改动原版微信），确认 wechat_version 偏移库有效。",
            "action": "navigate:system:deploy",
            "action_label": "去部署补丁",
        ],
        [
            "step": 3,
            "title": "启动补丁微信、OneBot 与 Bot",
            "ok": false,
            "detail": "打开补丁微信扫码登录后，点右侧按钮一键拉起本地 OneBot 与机器人服务。",
            "action": "start_bot",
            "action_label": "一键启动服务",
        ],
        [
            "step": 4,
            "title": "在补丁微信发 1 条消息激活发送通道",
            "ok": false,
            "detail": "在补丁微信里给「文件传输助手」随便发 1 句文字，系统捕获发送闭包后这里会自动变绿。",
            "action": "refresh",
            "action_label": "我发过了，刷新检查",
        ],
        [
            "step": 5,
            "title": "选一套场景模式，开始用数字外脑",
            "ok": false,
            "detail": "在驾驶舱 4 套场景预设中点选一套（推荐「个人数字外脑」），10 秒内即可无痛开跑。",
            "action": "send_intel",
            "action_label": "试推今日情报海报",
        ],
    ]

    private static let defaultModes: [JSON] = [
        [
            "id": "memory_recorder",
            "title": "记忆记录仪 & 撤回抢救",
            "badge": "后台静默",
            "subtitle": "自动归档文字/原图、抢救撤回原话，并持续沉淀人物事实图谱（可与其他模块并行）。",
            "enabled": true,
        ],
        [
            "id": "shadow_copilot",
            "title": "影子副驾 · 群聊先审后发",
            "badge": "防社死",
            "subtitle": "群聊回复先起草多语气草稿送进审批箱，你点一下再发出（与群聊助手并行即走审发）。",
            "enabled": false,
        ],
        [
            "id": "group_assistant",
            "title": "群聊全能助手",
            "badge": "多模态",
            "subtitle": "被 @ 响应 + 动图表情纠错学习 + 群知识库 + 情商守卫 + 高清卡片图直发。",
            "enabled": false,
        ],
        [
            "id": "privacy_fortress",
            "title": "铁壁隐私防线",
            "badge": "强安全",
            "subtitle": "五层防套话/防注入 + 发模型前脱敏 + 关闭远程运维与高危外部工具（推荐常开）。",
            "enabled": true,
        ],
    ]
}

// MARK: - 可并行叠加的能力模块开关卡

private final class ModeToggleTile: NSView {
    private let id: String
    private let titleLabel: NSTextField
    private let subtitleLabel: NSTextField
    private let statusPill: Pill
    private let toggleSwitch = NSSwitch()
    private let toggleButton: ActionButton
    private var isEnabledState: Bool
    private let onToggle: (Bool, ModeToggleTile) -> Void

    init(
        id: String,
        title: String,
        badge: String,
        subtitle: String,
        enabled: Bool,
        onToggle: @escaping (Bool, ModeToggleTile) -> Void
    ) {
        self.id = id
        self.isEnabledState = enabled
        self.onToggle = onToggle
        self.titleLabel = heading(title, size: 13, weight: .semibold)
        self.subtitleLabel = paragraph(subtitle, size: 11.5, color: Theme.color("muted"))
        self.statusPill = Pill(text: enabled ? "● 已开启" : "未开启", tint: enabled ? Theme.color("ok") : Theme.color("faint"))
        self.toggleButton = ActionButton(enabled ? "点击关闭" : "立即开启", kind: enabled ? .normal : .primary)
        super.init(frame: .zero)

        wantsLayer = true
        layer?.cornerRadius = 12
        layer?.borderWidth = 1

        subtitleLabel.preferredMaxLayoutWidth = 360
        subtitleLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)

        statusPill.setContentHuggingPriority(.required, for: .horizontal)
        statusPill.setContentCompressionResistancePriority(.required, for: .horizontal)

        var headerViews: [NSView] = [titleLabel]
        if !badge.isEmpty {
            let tag = Pill(text: badge, tint: Theme.color("muted"))
            tag.setContentHuggingPriority(.required, for: .horizontal)
            tag.setContentCompressionResistancePriority(.required, for: .horizontal)
            headerViews.append(tag)
        }
        headerViews.append(Pages.flexSpacer())
        headerViews.append(toggleSwitch)

        let header = NSStackView(views: headerViews)
        header.orientation = .horizontal
        header.alignment = .centerY
        header.spacing = 6

        toggleSwitch.controlSize = .small
        toggleSwitch.state = enabled ? .on : .off
        toggleSwitch.target = self
        toggleSwitch.action = #selector(switchChanged)

        toggleButton.controlSize = .small
        toggleButton.onTap = { [weak self] in
            guard let self else { return }
            self.triggerToggle(!self.isEnabledState)
        }

        let vSpacer = NSView()
        vSpacer.setContentHuggingPriority(.defaultLow, for: .vertical)

        let foot = NSStackView(views: [statusPill, Pages.flexSpacer(), toggleButton])
        foot.orientation = .horizontal
        foot.alignment = .centerY
        foot.spacing = 8

        let stack = NSStackView(views: [header, subtitleLabel, vSpacer, foot])
        stack.orientation = .vertical
        stack.alignment = .width
        stack.spacing = 9
        stack.translatesAutoresizingMaskIntoConstraints = false
        addSubview(stack)
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 14),
            stack.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -14),
            stack.topAnchor.constraint(equalTo: topAnchor, constant: 12),
            stack.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -12),
        ])
        applyColors()
    }

    required init?(coder: NSCoder) { fatalError() }

    @objc private func switchChanged() {
        triggerToggle(toggleSwitch.state == .on)
    }

    private func triggerToggle(_ next: Bool) {
        setEnabledState(next)
        onToggle(next, self)
    }

    func setBusy(_ busy: Bool) {
        toggleSwitch.isEnabled = !busy
        toggleButton.isEnabled = !busy
        if busy {
            toggleButton.title = "保存中…"
        } else {
            toggleButton.title = isEnabledState ? "点击关闭" : "立即开启"
        }
    }

    func setEnabledState(_ next: Bool) {
        isEnabledState = next
        toggleSwitch.state = next ? .on : .off
        statusPill.update(next ? "● 已开启" : "未开启", tint: next ? Theme.color("ok") : Theme.color("faint"))
        toggleButton.title = next ? "点击关闭" : "立即开启"
        toggleButton.setKind(next ? .normal : .primary)
        applyColors()
    }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        applyColors()
    }

    private func applyColors() {
        let dark = effectiveAppearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        if isEnabledState {
            layer?.backgroundColor = (dark
                ? Theme.greenDeep.withAlphaComponent(0.11)
                : Theme.greenDeep.withAlphaComponent(0.06)
            ).cgColor
            layer?.borderColor = Theme.resolved(Theme.green).withAlphaComponent(dark ? 0.45 : 0.38).cgColor
        } else {
            layer?.backgroundColor = Theme.resolved(Theme.color("panelSolid")).cgColor
            layer?.borderColor = Theme.resolved(Theme.color("lineStrong")).cgColor
        }
        titleLabel.textColor = Theme.resolved(Theme.color("ink"))
        subtitleLabel.textColor = Theme.resolved(Theme.color("muted"))
    }
}
