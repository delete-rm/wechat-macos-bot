// 各功能页的原生渲染。所有数据来自本地 API，不加载网页。

import AppKit

struct PageContext {
    let store: Store
    let reload: () -> Void
    let navigate: (String) -> Void
    let toast: (String, Bool) -> Void
}

enum Pages {
    static var pendingSettingsFilter = ""

    static func build(_ id: String, _ context: PageContext) -> NSView {
        switch id {
        case "home": return HomeWorkspace.home(context)
        case "tour": return HomeWorkspace.tour(context)
        case "chats_hub": return Workspaces.chatsHub(context)
        case "brain_hub": return Workspaces.brainHub(context)
        case "groups_hub": return Workspaces.groupsHub(context)
        case "system_hub": return Workspaces.systemHub(context)
        case "settings_hub": return settingsPage(id, context)
        case "overview": return overview(context)
        case "lifeos": return lifeos(context)
        case "ops": return ops(context)
        case "health": return health(context)
        case "chats": return Workspaces.chatsHub(context)
        case "memory": return memory(context)
        case "timeline": return timeline(context)
        case "digest": return digest(context)
        case "triage": return triage(context)
        case "insights": return insights(context)
        case "groups": return groups(context)
        case "knowledge": return knowledge(context)
        case "voice": return media(context, id)
        case "stickers": return Workspaces.stickerStudio(context)
        case "prompts": return prompts(context)
        case "misc": return misc(context)
        case "deploy": return deploy(context)
        case "logs": return Workspaces.liveLogs(context)
        case "usage": return usage(context)
        case "doctor": return doctor(context)
        case "backups": return backups(context)
        case "replay", "recall": return replay(context)
        case "media": return mediaFiles(context)
        case "tasks": return tasks(context)
        case "schedule": return schedule(context)
        default: return generic(context, id)
        }
    }

    // MARK: - 总览

    static func overview(_ context: PageContext) -> NSView {
        let column = ScrollColumn()
        let store = context.store
        let components = store.components
        let runtime = store.runtime
        let payload = store.page ?? [:]

        let hero = GlassCard(title: "微信机器人", caption: "原生控制台")
        let runningComponents = components.values.compactMap { $0 as? JSON }.filter { flag($0["running"]) }
        let botRunning = flag(dict(components["bot"])["running"])
        let headlineText = botRunning ? "运行中" : (runningComponents.isEmpty ? "链路未启动" : "部分就绪")
        let headline = NSTextField(labelWithString: headlineText)
        headline.font = Theme.roundedFont(26, .bold)
        headline.textColor = botRunning ? Theme.green : Theme.color("ink")
        let summary = paragraph(
            runningComponents.isEmpty
                ? "点下面的「启动 bot」，或到「运行控制」查看整条链路。"
                : (botRunning
                    ? "已就绪组件：\(runningComponents.compactMap { str($0["label"]) }.joined(separator: " · "))"
                    : "已就绪组件：\(runningComponents.compactMap { str($0["label"]) }.joined(separator: " · "))。bot 还没启动。"),
            size: 12
        )
        let start = ActionButton(
            botRunning ? "重启 bot" : "启动 bot",
            kind: .primary,
            target: ActionProxy.shared,
            action: botRunning ? #selector(ActionProxy.restart) : #selector(ActionProxy.start)
        )
        ActionProxy.shared.handler = { action in
            switch action {
            case .start: control("start", context)
            case .stop: control("stop", context)
            case .restart: control("restart", context)
            }
        }
        let buttons = NSStackView(views: [start])
        buttons.orientation = .horizontal
        buttons.spacing = 8
        hero.content.addArrangedSubview(headline)
        hero.content.addArrangedSubview(summary)
        hero.content.addArrangedSubview(buttons)
        hero.setCaption("v" + str(runtime["version"]))

        let tiles = NSStackView()
        tiles.orientation = .horizontal
        tiles.distribution = .fillEqually
        tiles.spacing = 10
        let labels = [("今日调用", "calls"), ("tokens", "tokens"), ("失败", "failed"), ("本地档案", "items")]
        let today = dict(payload["today"])
        let memory = dict(store.state["memory"])
        let values: [String] = [
            "\(int(today["calls"]))",
            "\(int(today["prompt_tokens"]) + int(today["completion_tokens"]))",
            "\(int(today["failed"]))",
            "\(int(memory["count"]))",
        ]
        for (index, entry) in labels.enumerated() {
            tiles.addArrangedSubview(StatTile(name: entry.0, value: values[index], accent: index == 0))
        }

        let chain = GlassCard(title: "链路状态", caption: "运行控制")
        for key in ["wechat", "gadget", "onebot", "bot", "model", "send"] {
            let item = dict(components[key])
            guard !item.isEmpty else { continue }
            let on = flag(item["running"])
            let row = KeyValueRow(
                key: str(item["label"]),
                value: str(item["detail"]),
                valueColor: on ? Theme.color("ok") : Theme.color("muted")
            )
            chain.content.addArrangedSubview(row)
        }
        if chain.content.arrangedSubviews.isEmpty {
            chain.content.addArrangedSubview(EmptyView("还没有链路信息"))
        }

        let recent = GlassCard(title: "最近会话", caption: "全部")
        let chats = list(payload["items"])
        if chats.isEmpty {
            recent.content.addArrangedSubview(EmptyView("还没有会话记录。"))
        } else {
            for chat in chats.prefix(5) {
                let row = NSStackView(views: [
                    heading(str(chat["name"]).isEmpty ? str(chat["key"]) : str(chat["name"]), size: 12, weight: .medium),
                    flexSpacer(),
                    paragraph(str(chat["updated"]), size: 10.5, color: Theme.color("faint")),
                ])
                row.orientation = .horizontal
                row.alignment = .centerY
                recent.content.addArrangedSubview(row)
            }
        }

        column.set([hero, tiles, chain, recent])
        return column
    }

    // MARK: - 运行控制 / 体检

    /// 运行控制：链路、启停、发送通道。健康评分在「配置体检」单独一页。
    static func ops(_ context: PageContext) -> NSView {
        let column = ScrollColumn()
        let store = context.store
        let components = store.components
        let bot = dict(components["bot"])
        let running = flag(bot["running"])
        let payload = store.page ?? [:]

        let hero = GlassCard(title: "运行控制", caption: running ? "bot 运行中" : "bot 已停止")
        let headline = NSTextField(labelWithString: running ? "链路在线" : "链路已停止")
        headline.font = Theme.roundedFont(24, .bold)
        headline.textColor = running ? Theme.green : Theme.color("ink")
        hero.content.addArrangedSubview(headline)
        hero.content.addArrangedSubview(paragraph(
            running
                ? "微信、OneBot 与模型任一环节掉线，这里会立刻变色。"
                : "点「启动 bot」拉起整条链路；已经登录的微信会直接复用。",
            size: 12
        ))

        ActionProxy.shared.handler = { action in
            switch action {
            case .start: control("start", context)
            case .stop: control("stop", context)
            case .restart: control("restart", context)
            }
        }
        let start = ActionButton("启动 bot", kind: .primary, target: ActionProxy.shared, action: #selector(ActionProxy.start))
        let stop = ActionButton("停止", kind: .danger, target: ActionProxy.shared, action: #selector(ActionProxy.stop))
        let restart = ActionButton("重启整条链路", target: ActionProxy.shared, action: #selector(ActionProxy.restart))
        start.isEnabled = !running
        stop.isEnabled = running
        let buttons = NSStackView(views: [start, stop, restart])
        buttons.orientation = .horizontal
        buttons.spacing = 8
        hero.content.addArrangedSubview(buttons)

        let chain = GlassCard(title: "链路状态", caption: "实时")
        for key in ["wechat", "gadget", "onebot", "bot", "model", "send"] {
            let item = dict(components[key])
            guard !item.isEmpty else { continue }
            let on = flag(item["running"])
            chain.content.addArrangedSubview(KeyValueRow(
                key: str(item["label"]),
                value: str(item["detail"]),
                valueColor: on ? Theme.color("ok") : Theme.color("muted")
            ))
        }
        if chain.content.arrangedSubviews.isEmpty {
            chain.content.addArrangedSubview(EmptyView("还没有链路信息。"))
        }

        let send = GlassCard(title: "发送通道", caption: flag(payload["ready"]) ? "就绪" : "未就绪")
        send.content.addArrangedSubview(KeyValueRow(
            key: "状态",
            value: str(payload["detail"]),
            valueColor: flag(payload["ready"]) ? Theme.color("ok") : Theme.color("warn")
        ))
        let hint = str(payload["hint"])
        if !hint.isEmpty { send.content.addArrangedSubview(paragraph(hint)) }
        for step in strings(payload["steps"]).prefix(6) {
            send.content.addArrangedSubview(paragraph("· " + step, size: 11.5))
        }

        column.set([hero, chain, send])
        return column
    }

    static func health(_ context: PageContext) -> NSView {
        let column = ScrollColumn()
        let payload = context.store.page ?? [:]
        let card = GlassCard(title: "配置体检", caption: "评分 \(int(payload["score"]))")
        let score = StatTile(name: "健康分", value: "\(int(payload["score"]))", accent: true)
        card.content.addArrangedSubview(score)
        for item in list(payload["items"]) {
            let level = str(item["level"])
            let color = level == "error" ? Theme.color("bad") : (level == "warn" ? Theme.color("warn") : Theme.color("muted"))
            let title = heading(str(item["title"]), size: 12, weight: .medium)
            let detail = paragraph(str(item["detail"]))
            let fix = str(item["fix"])
            let box = NSStackView(views: fix.isEmpty ? [title, detail] : [title, detail, paragraph("修复：" + fix, size: 11, color: Theme.color("warn"))])
            box.orientation = .vertical
            box.alignment = .leading
            box.spacing = 3
            let row = NSStackView(views: [Dot(color: color, size: 7), box])
            row.orientation = .horizontal
            row.alignment = .top
            row.spacing = 9
            card.content.addArrangedSubview(row)
        }
        column.set([card])
        return column
    }

    // MARK: - 会话

    static func chats(_ context: PageContext) -> NSView {
        let column = ScrollColumn()
        let items = list(context.store.page?["items"])
        let card = GlassCard(title: "会话", caption: "\(items.count) 个")
        if items.isEmpty {
            card.content.addArrangedSubview(EmptyView("还没有会话。bot 收到消息后会出现在这里。"))
        }
        for item in items {
            let name = str(item["name"]).isEmpty ? str(item["key"]) : str(item["name"])
            let title = heading(name, size: 12.5, weight: .medium)
            let meta = paragraph("\(str(item["kind"])) · \(str(item["last"]))", size: 10.5, color: Theme.color("faint"))
            let count = Pill(text: "\(int(item["count"])) 条", tint: Theme.green)
            let gap = flexSpacer()
            let row = NSStackView(views: [title, gap, count])
            row.orientation = .horizontal
            row.alignment = .centerY
            let wrap = NSStackView(views: [row, meta])
            wrap.orientation = .vertical
            wrap.alignment = .width
            wrap.spacing = 3
            card.content.addArrangedSubview(wrap)
        }
        column.set([card])
        return column
    }

    // MARK: - 记忆

    static func memory(_ context: PageContext) -> NSView {
        let column = ScrollColumn()
        let memory = dict(context.store.state["memory"])
        let brain = dict(context.store.state["brain"])
        let stats = dict(brain["stats"])
        let card = GlassCard(title: "记忆大脑", caption: "\(int(stats["total"])) 条")
        card.content.addArrangedSubview(KeyValueRow(key: "记忆条目", value: "\(int(stats["total"]))"))
        card.content.addArrangedSubview(KeyValueRow(key: "图片", value: "\(int(stats["images"]))"))
        card.content.addArrangedSubview(KeyValueRow(key: "语音", value: "\(int(stats["voices"]))"))
        card.content.addArrangedSubview(KeyValueRow(key: "占用", value: bytes(stats["bytes"])))
        let digest = str(memory["digest"])
        if !digest.isEmpty {
            let digestCard = GlassCard(title: "记忆摘要")
            digestCard.content.addArrangedSubview(paragraph(digest))
            column.set([card, digestCard])
        } else {
            column.set([card])
        }
        return column
    }

    // MARK: - 时间轴

    static func timeline(_ context: PageContext) -> NSView {
        let column = ScrollColumn()
        let payload = context.store.page ?? [:]
        let card = GlassCard(title: "会话时间轴", caption: "\(int(payload["count"])) 条")
        if int(payload["count"]) == 0 {
            card.content.addArrangedSubview(EmptyView("还没有可回放的消息。"))
        } else {
            card.content.addArrangedSubview(KeyValueRow(key: "最早", value: clock(payload["min"])))
            card.content.addArrangedSubview(KeyValueRow(key: "最新", value: clock(payload["max"])))
        }
        column.set([card])
        return column
    }

    // MARK: - 日报

    static func digest(_ context: PageContext) -> NSView {
        let column = ScrollColumn()
        let payload = context.store.page ?? [:]
        let card = GlassCard(title: "今日小结", caption: "\(int(payload["count"])) 条消息")
        card.content.addArrangedSubview(paragraph(str(payload["text"])))
        column.set([card])
        return column
    }

    // MARK: - 待处理

    static func triage(_ context: PageContext) -> NSView {
        let column = ScrollColumn()
        let items = list(context.store.page?["items"])
        let card = GlassCard(title: "待处理", caption: "\(items.count) 项")
        if items.isEmpty {
            card.content.addArrangedSubview(EmptyView("没有需要立刻处理的消息。"))
        }
        for item in items {
            card.content.addArrangedSubview(heading(str(item["title"]).isEmpty ? str(item["text"]) : str(item["title"]), size: 12, weight: .medium))
            card.content.addArrangedSubview(paragraph(str(item["detail"])))
        }
        column.set([card])
        return column
    }

    // MARK: - 群内洞察

    static func insights(_ context: PageContext) -> NSView {
        let column = ScrollColumn()
        let payload = context.store.page ?? [:]
        let pulse = dict(payload["pulse"])
        let card = GlassCard(title: "群内洞察", caption: "最近 \(int(pulse["days"])) 天")
        card.content.addArrangedSubview(KeyValueRow(key: "消息", value: "\(int(pulse["total"]))"))
        let counts = (pulse["counts"] as? [Any])?.map { int($0) } ?? []
        let labels = strings(pulse["labels"])
        for (index, count) in counts.enumerated() where index < labels.count {
            card.content.addArrangedSubview(KeyValueRow(key: labels[index], value: "\(count) 条"))
        }
        let hotspots = list(payload["hotspots"])
        let hot = GlassCard(title: "热点", caption: "\(hotspots.count) 个")
        if hotspots.isEmpty {
            hot.content.addArrangedSubview(EmptyView("还没有形成热点话题。"))
        }
        for item in hotspots.prefix(8) {
            hot.content.addArrangedSubview(heading(str(item["title"]).isEmpty ? str(item["key"]) : str(item["title"]), size: 12, weight: .medium))
        }
        column.set([card, hot])
        return column
    }

    // MARK: - 群务

    static func groups(_ context: PageContext) -> NSView {
        let column = ScrollColumn()
        let items = list(context.store.page?["items"])
        let card = GlassCard(title: "投票与接龙", caption: "\(items.count) 个")
        if items.isEmpty {
            card.content.addArrangedSubview(EmptyView("群里还没有投票或接龙。"))
        }
        for item in items {
            card.content.addArrangedSubview(heading(str(item["title"]), size: 12, weight: .medium))
            card.content.addArrangedSubview(paragraph(str(item["detail"])))
        }
        column.set([card])
        return column
    }

    // MARK: - 知识库

    static func knowledge(_ context: PageContext) -> NSView {
        let column = ScrollColumn()
        let payload = context.store.page ?? [:]
        let items = list(payload["items"])
        let card = GlassCard(title: "群知识库", caption: "\(items.count) 条")
        if items.isEmpty {
            card.content.addArrangedSubview(EmptyView("还没有知识条目。在群里发「记住 关键词：内容」即可收录。"))
        }
        for item in items {
            card.content.addArrangedSubview(heading(str(item["title"]), size: 12, weight: .medium))
            card.content.addArrangedSubview(paragraph(str(item["content"])))
        }
        let facts = list(dict(context.store.state["facts"])["items"])
        let factCard = GlassCard(title: "事实卡", caption: "\(facts.count) 条")
        if facts.isEmpty {
            factCard.content.addArrangedSubview(EmptyView("聊到「我住在…」「我不吃…」会自动记录。"))
        }
        for fact in facts.prefix(12) {
            factCard.content.addArrangedSubview(KeyValueRow(key: str(fact["who"]), value: str(fact["value"])))
        }
        column.set([card, factCard])
        return column
    }

    // MARK: - 语音 / 表情

    static func media(_ context: PageContext, _ id: String) -> NSView {
        let column = ScrollColumn()
        if id == "stickers" {
            let payload = dict(context.store.state["stickers"])
            let entries = list(payload["entries"])
            let card = GlassCard(title: "表情包词典", caption: "\(entries.count) 个")
            if entries.isEmpty {
                card.content.addArrangedSubview(EmptyView("还没有收藏表情。"))
            }
            for entry in entries.prefix(20) {
                card.content.addArrangedSubview(KeyValueRow(key: str(entry["name"]).isEmpty ? "表情" : str(entry["name"]), value: str(entry["desc"])))
            }
            column.set([card])
            return column
        }
        let payload = context.store.page ?? [:]
        let voices = list(payload["items"]).isEmpty ? list(context.store.state["voices"]) : list(payload["items"])
        let card = GlassCard(title: "语音", caption: "\(voices.count) 个音色")
        if let error = payload["error"] as? String, !error.isEmpty, payload["ok"] as? Bool != true {
            card.content.addArrangedSubview(EmptyView(error))
        } else if voices.isEmpty {
            card.content.addArrangedSubview(paragraph("VoiceStudio 本地克隆音色。用 GUI 上传音频，或从微信语音学习音色。"))
            card.content.addArrangedSubview(EmptyView("还没有克隆音色。"))
        } else {
            for voice in voices.prefix(30) {
                card.content.addArrangedSubview(KeyValueRow(
                    key: firstText(voice, ["name", "id", "title"]),
                    value: firstText(voice, ["detail", "status", "desc"])
                ))
            }
        }
        let media = dict(context.store.state["media"])
        let storage = GlassCard(title: "语音素材", caption: bytes(media["bytes"]))
        storage.content.addArrangedSubview(paragraph("素材目录：" + str(media["dir"]), size: 10.5, color: Theme.color("faint")))
        storage.content.addArrangedSubview(KeyValueRow(key: "文件数", value: "\(int(media["count"]))"))
        column.set([card, storage])
        return column
    }

    // MARK: - 分群提示词

    static func prompts(_ context: PageContext) -> NSView {
        let column = ScrollColumn()
        let payload = dict(context.store.state["prompts"])
        let entries = list(payload["entries"])
        let card = GlassCard(title: "分群提示词", caption: "\(entries.count) 条")
        card.content.addArrangedSubview(paragraph("默认人设：" + str(payload["default_persona"])))
        if entries.isEmpty {
            card.content.addArrangedSubview(EmptyView("还没有单独的群设置，所有群共用默认人设。"))
        }
        for entry in entries {
            card.content.addArrangedSubview(heading(str(entry["chat"]), size: 12, weight: .medium))
            card.content.addArrangedSubview(paragraph(str(entry["prompt"])))
        }
        column.set([card])
        return column
    }

    // MARK: - 订阅与导出

    static func misc(_ context: PageContext) -> NSView {
        let column = ScrollColumn()
        let payload = context.store.page ?? [:]
        let card = GlassCard(title: "脱敏导出", caption: "\(int(payload["count"])) 条")
        card.content.addArrangedSubview(paragraph(str(payload["text"]).prefix(1200).description))
        column.set([card])
        return column
    }

    // MARK: - 部署

    static func deploy(_ context: PageContext) -> NSView {
        let column = ScrollColumn()
        let payload = context.store.page ?? [:]
        let components = dict(payload["components"])
        let card = GlassCard(title: "本地部署", caption: str(payload["platform"]))
        if components.isEmpty {
            card.content.addArrangedSubview(EmptyView(payload.isEmpty ? "正在检查本地依赖…" : "没有可显示的依赖信息。"))
        }
        for (key, value) in components.sorted(by: { $0.key < $1.key }) {
            let item = dict(value)
            let ok = flag(item["ok"])
            card.content.addArrangedSubview(KeyValueRow(
                key: key,
                value: (ok ? "✓ " : "✓ 可选 · ") + str(item["detail"]),
                valueColor: ok ? Theme.color("ok") : Theme.color("warn")
            ))
        }
        let upgrade = GlassCard(title: "版本升级", caption: str(payload["patched"]).isEmpty ? "" : str(payload["patched"]))
        let plan = ActionButton("检查升级", target: ActionProxy.shared, action: #selector(ActionProxy.upgrade))
        ActionProxy.shared.upgradeHandler = { [weak card] in
            card?.setCaption("检查中…")
            context.store.api.get("/api/upgrade/plan") { result in
                switch result {
                case .success(let value):
                    card?.setCaption("可以升级")
                    card?.content.addArrangedSubview(paragraph(str(value["branch"]).isEmpty ? "当前分支干净。" : "分支：\(str(value["branch"]))"))
                case .failure(let error):
                    card?.setCaption("暂不可升级")
                    card?.content.addArrangedSubview(paragraph(error.localizedDescription, color: Theme.color("warn")))
                }
            }
        }
        upgrade.content.addArrangedSubview(paragraph("升级前会检查工作区是否干净，并保留配置和档案。"))
        upgrade.content.addArrangedSubview(plan)
        column.set([card, upgrade])
        return column
    }

    // MARK: - 日志

    static func logs(_ context: PageContext) -> NSView {
        let column = ScrollColumn()
        let payload = context.store.page ?? [:]
        let card = GlassCard(title: "日志", caption: "最近 200 行")
        let text = NSTextField(wrappingLabelWithString: str(payload["text"]))
        text.font = NSFont.monospacedSystemFont(ofSize: 11, weight: .regular)
        text.textColor = Theme.color("muted")
        text.maximumNumberOfLines = 0
        card.content.addArrangedSubview(text)
        column.set([card])
        return column
    }

    // MARK: - 设置页（schema 驱动）

    static func settingsPage(_ id: String, _ context: PageContext) -> NSView {
        let filter = pendingSettingsFilter
        pendingSettingsFilter = ""
        return SettingsForm(pageId: id, context: context, initialFilter: filter).view
    }

    // MARK: - 用量与花费

    static func usage(_ context: PageContext) -> NSView {
        let column = ScrollColumn()
        let payload = context.store.page ?? [:]
        let today = dict(payload["today"])
        let month = dict(payload["month"])
        let total = dict(payload["total"])
        let headline = GlassCard(title: "用量与花费", caption: "今天")
        let tiles = NSStackView()
        tiles.orientation = .horizontal
        tiles.distribution = .fillEqually
        tiles.spacing = 10
        tiles.addArrangedSubview(StatTile(name: "调用", value: "\(int(today["calls"]))", accent: true))
        tiles.addArrangedSubview(StatTile(name: "tokens", value: "\(int(today["prompt_tokens"]) + int(today["completion_tokens"]))"))
        tiles.addArrangedSubview(StatTile(name: "花费", value: String(format: "%.3f", num(today["cost"]))))
        tiles.addArrangedSubview(StatTile(name: "失败", value: "\(int(today["failed"]))"))
        headline.content.addArrangedSubview(tiles)

        let periods = GlassCard(title: "周期对比")
        for (label, bucket) in [("今天", today), ("本月", month), ("累计", total)] {
            periods.content.addArrangedSubview(KeyValueRow(
                key: label,
                value: "\(int(bucket["calls"])) 次 · \(int(bucket["prompt_tokens"]) + int(bucket["completion_tokens"])) tokens · \(String(format: "%.3f", num(bucket["cost"]))) 元 · 均 \(Int(num(bucket["avg_ms"])))ms"
            ))
        }
        column.set([headline, periods])
        return column
    }

    // MARK: - 配置体检 / 备份

    static func doctor(_ context: PageContext) -> NSView {
        let column = ScrollColumn()
        let payload = context.store.page ?? [:]
        let errors = int(payload["errors"])
        let warnings = int(payload["warnings"])
        let score = StatTile(name: "健康分", value: "\(int(payload["score"]))", accent: errors == 0)
        let summary = GlassCard(
            title: "启动自检",
            caption: errors == 0 ? (warnings == 0 ? "全部通过" : "\(warnings) 个警告") : "\(errors) 个错误"
        )
        summary.content.addArrangedSubview(score)
        let items = list(payload["items"])
        if items.isEmpty {
            summary.content.addArrangedSubview(EmptyView("没有发现配置问题。"))
        }
        for item in items {
            let level = str(item["level"])
            let color = level == "error" ? Theme.color("bad") : (level == "warn" ? Theme.color("warn") : Theme.color("muted"))
            let title = heading(str(item["title"]), size: 12, weight: .medium)
            let detail = paragraph(str(item["detail"]))
            let fix = str(item["fix"])
            let box = NSStackView(views: fix.isEmpty ? [title, detail] : [title, detail, paragraph("修复：" + fix, size: 11, color: Theme.color("warn"))])
            box.orientation = .vertical
            box.alignment = .leading
            box.spacing = 3
            let row = NSStackView(views: [Dot(color: color, size: 7), box])
            row.orientation = .horizontal
            row.alignment = .top
            row.spacing = 9
            summary.content.addArrangedSubview(row)
        }
        column.set([summary])
        return column
    }

    static func backups(_ context: PageContext) -> NSView {
        let column = ScrollColumn()
        let payload = context.store.page ?? [:]
        let items = list(payload["items"])
        let card = GlassCard(title: "配置备份", caption: "\(items.count) 份")
        if items.isEmpty {
            card.content.addArrangedSubview(EmptyView("还没有备份。保存设置时会自动留一份。"))
        }
        for item in items.prefix(20) {
            let name = firstText(item, ["name", "title", "file", "path"])
            let size = num(item["size"])
            let when = item["mtime"] ?? item["time"] ?? item["created"]
            card.content.addArrangedSubview(KeyValueRow(
                key: name,
                value: "\(bytes(size)) · \(clock(when))"
            ))
        }
        column.set([card])
        return column
    }

    // MARK: - 回放

    static func replay(_ context: PageContext) -> NSView {
        let column = ScrollColumn()
        let payload = context.store.page ?? [:]
        if let error = payload["error"] as? String, !error.isEmpty {
            let card = GlassCard(title: "错过回放")
            card.content.addArrangedSubview(EmptyView(error))
            column.set([card])
            return column
        }
        let stats = dict(payload["stats"])
        let head = GlassCard(title: "错过回放", caption: str(payload["since_label"]))
        head.content.addArrangedSubview(KeyValueRow(key: "消息", value: "\(int(stats["messages"]))"))
        head.content.addArrangedSubview(KeyValueRow(key: "挑出", value: "\(int(stats["picked"]))"))
        head.content.addArrangedSubview(KeyValueRow(key: "未回复", value: "\(int(stats["unanswered"]))"))
        let text = str(payload["text"])
        let body = GlassCard(title: "回放文本", caption: "\(text.count) 字")
        body.content.addArrangedSubview(paragraph(text.isEmpty ? "这段时间没有可回放的内容。" : text.prefix(6000).description))
        column.set([head, body])
        return column
    }

    // MARK: - 媒体 / 任务 / 提醒 / 发送通道

    static func mediaFiles(_ context: PageContext) -> NSView {
        let column = ScrollColumn()
        let payload = context.store.page ?? [:]
        let files = (payload["files"] as? [Any])?.map { str($0) } ?? []
        let card = GlassCard(title: "控制媒体", caption: "\(int(payload["count"])) 个 · \(bytes(payload["bytes"]))")
        card.content.addArrangedSubview(paragraph("目录：" + str(payload["dir"]), size: 10.5, color: Theme.color("faint")))
        if files.isEmpty {
            card.content.addArrangedSubview(EmptyView("还没有上传的控制媒体。"))
        }
        for name in files.prefix(40) {
            card.content.addArrangedSubview(paragraph(name, size: 11.5))
        }
        if flag(payload["limited"]) {
            card.content.addArrangedSubview(paragraph("已达上限：\(str(payload["error"]))", size: 11, color: Theme.color("warn")))
        }
        column.set([card])
        return column
    }

    static func tasks(_ context: PageContext) -> NSView {
        let column = ScrollColumn()
        let payload = context.store.page ?? [:]
        let items = list(payload["items"])
        let card = GlassCard(title: "后台任务", caption: "\(int(payload["active"]))/\(int(payload["total"])) 运行中")
        if items.isEmpty {
            card.content.addArrangedSubview(EmptyView("暂时没有后台任务。"))
        }
        for item in items.prefix(30) {
            let state = str(item["state"]).isEmpty ? str(item["status"]) : str(item["state"])
            let color = state == "done" ? Theme.color("ok") : (state == "failed" ? Theme.color("bad") : Theme.color("muted"))
            let box = NSStackView(views: [
                heading(firstText(item, ["name", "title", "id"]), size: 12, weight: .medium),
                paragraph("\(state) · \(clock(item["started"] ?? item["started_at"]))", size: 10.5, color: color),
            ])
            box.orientation = .vertical
            box.alignment = .leading
            box.spacing = 2
            card.content.addArrangedSubview(box)
        }
        column.set([card])
        return column
    }

    static func schedule(_ context: PageContext) -> NSView {
        let column = ScrollColumn()
        let payload = context.store.page ?? [:]
        let items = list(payload["items"])
        let card = GlassCard(title: "提醒", caption: "\(int(payload["pending"])) 个待发")
        if items.isEmpty {
            card.content.addArrangedSubview(EmptyView("还没有定时提醒。"))
        }
        for item in items.prefix(30) {
            card.content.addArrangedSubview(heading(firstText(item, ["text", "title", "name"]), size: 12, weight: .medium))
            card.content.addArrangedSubview(paragraph(
                "\(clock(item["due"] ?? item["at"] ?? item["time"])) · \(str(item["chat"]))",
                size: 10.5,
                color: Theme.color("faint")
            ))
        }
        column.set([card])
        return column
    }

    static func sendStatus(_ context: PageContext) -> NSView {
        let column = ScrollColumn()
        let payload = context.store.page ?? [:]
        let card = GlassCard(title: "发送与通道", caption: flag(payload["ready"]) ? "就绪" : "未就绪")
        card.content.addArrangedSubview(KeyValueRow(
            key: "状态",
            value: str(payload["detail"]),
            valueColor: flag(payload["ready"]) ? Theme.color("ok") : Theme.color("warn")
        ))
        let hint = str(payload["hint"])
        if !hint.isEmpty { card.content.addArrangedSubview(paragraph(hint)) }
        for step in strings(payload["steps"]) {
            card.content.addArrangedSubview(paragraph("· " + step, size: 11.5))
        }
        column.set([card])
        return column
    }

    /// schema 驱动的配置页 id：这些必须走表单，不能落到通用渲染器。
    static let settingsPages: Set<String> = [
        "settings_hub", "settings", "identity", "trigger", "memorycfg", "lifeoscfg", "visioncfg",
        "searchcfg", "voicecfg", "sendcfg", "advancedcfg",
    ]

    // MARK: - 数字外脑（LifeOS）

    static func lifeos(_ context: PageContext) -> NSView {
        let column = ScrollColumn()
        ActionProxy.shared.resetDynamic()

        guard let payload = context.store.page else {
            let loading = GlassCard(title: "数字外脑", caption: "加载中")
            let placeholder = NSStackView()
            placeholder.orientation = .vertical
            placeholder.alignment = .leading
            placeholder.spacing = 8
            for width: CGFloat in [0.56, 0.78, 0.42] {
                let line = SkeletonBar()
                line.widthAnchor.constraint(equalToConstant: 320 * width).isActive = true
                line.heightAnchor.constraint(equalToConstant: 10).isActive = true
                placeholder.addArrangedSubview(line)
            }
            loading.content.addArrangedSubview(placeholder)
            loading.content.addArrangedSubview(paragraph("正在读取数字外脑状态…", size: 11, color: Theme.color("faint")))
            column.set([loading])
            return column
        }

        if let error = payload["error"] as? String, !error.isEmpty, payload["ok"] as? Bool != true {
            let errCard = GlassCard(title: "数字外脑", caption: "暂不可用")
            errCard.content.addArrangedSubview(EmptyView(error))
            let retry = ActionProxy.shared.bind(ActionButton("重试", kind: .primary)) {
                context.reload()
            }
            retry.setContentHuggingPriority(.required, for: .horizontal)
            let row = NSStackView(views: [retry, flexSpacer()])
            row.orientation = .horizontal
            row.alignment = .centerY
            errCard.content.addArrangedSubview(row)
            column.set([errCard])
            return column
        }

        func postAction(_ body: JSON, fallback: String) {
            context.store.api.post("/api/lifeos/action", body) { result in
                switch result {
                case .success(let res):
                    let msg = str(res["message"])
                    context.toast(msg.isEmpty ? fallback : msg, true)
                    context.reload()
                case .failure(let error):
                    context.toast(error.localizedDescription, false)
                }
            }
        }

        func compactPill(_ text: String, tint: NSColor) -> Pill {
            let pill = Pill(text: text, tint: tint)
            pill.setContentHuggingPriority(.required, for: .horizontal)
            return pill
        }

        // Card 1: 3 步首装体检 & 微信偏移库
        let onboarding = list(payload["onboarding"])
        let offsets = list(payload["offsets"])
        let passedSteps = onboarding.filter { flag($0["ok"]) }.count
        let validOffsets = offsets.filter { flag($0["valid"]) }.count
        let onboardingCard = GlassCard(
            title: "3 步首装体检 & 微信偏移库",
            caption: "\(passedSteps)/\(onboarding.count) 通过 · \(offsets.count) 个偏移文件"
        )
        if onboarding.isEmpty {
            onboardingCard.content.addArrangedSubview(EmptyView("暂无首装体检记录。"))
        } else {
            for item in onboarding {
                let stepNum = int(item["step"])
                let title = str(item["title"])
                let ok = flag(item["ok"])
                let detail = str(item["detail"])
                let badge = compactPill(
                    stepNum > 0 ? "步骤 \(stepNum) · \(ok ? "通过" : "待处理")" : (ok ? "通过" : "待处理"),
                    tint: ok ? Theme.color("ok") : Theme.color("warn")
                )
                let head = NSStackView(views: [badge, heading(title.isEmpty ? "检查项" : title, size: 12, weight: .medium), flexSpacer()])
                head.orientation = .horizontal
                head.alignment = .centerY
                head.spacing = 8
                onboardingCard.content.addArrangedSubview(head)
                if !detail.isEmpty {
                    onboardingCard.content.addArrangedSubview(paragraph(detail, size: 11, color: Theme.color("muted")))
                }
            }
        }
        onboardingCard.content.addArrangedSubview(KeyValueRow(
            key: "本地微信偏移库",
            value: "\(offsets.count) 份（有效 \(validOffsets) 份）",
            valueColor: validOffsets > 0 ? Theme.color("ok") : Theme.color("warn")
        ))
        for off in offsets.prefix(4) {
            let file = str(off["file"])
            let ver = str(off["version"])
            let keys = int(off["keys_count"])
            let valid = flag(off["valid"])
            onboardingCard.content.addArrangedSubview(KeyValueRow(
                key: file.isEmpty ? "偏移配置" : file,
                value: "v\(ver.isEmpty ? "—" : ver) · \(keys) keys · \(valid ? "有效" : "待更新")",
                valueColor: valid ? Theme.color("ok") : Theme.color("warn")
            ))
        }
        let refreshOffsetsBtn = ActionProxy.shared.bind(ActionButton("刷新偏移库")) {
            postAction(["action": "check_offsets"], fallback: "已刷新微信偏移库")
        }
        refreshOffsetsBtn.setContentHuggingPriority(.required, for: .horizontal)
        let openCfgBtn = ActionProxy.shared.bind(ActionButton("个人外脑设置")) {
            context.navigate("lifeoscfg")
        }
        openCfgBtn.setContentHuggingPriority(.required, for: .horizontal)
        let onboardingActions = NSStackView(views: [refreshOffsetsBtn, openCfgBtn, flexSpacer()])
        onboardingActions.orientation = .horizontal
        onboardingActions.alignment = .centerY
        onboardingActions.spacing = 8
        onboardingCard.content.addArrangedSubview(onboardingActions)

        // Card 2: 影子副驾 · 待审批草稿箱
        let copilotMode = str(payload["copilot_mode"])
        let drafts = list(payload["drafts"])
        let draftsCard = GlassCard(
            title: "影子副驾 · 待审批草稿箱",
            caption: "模式：\(copilotMode.isEmpty ? "off" : copilotMode) · \(drafts.count) 条待审"
        )
        if drafts.isEmpty {
            draftsCard.content.addArrangedSubview(EmptyView("当前没有待审批的副驾草稿。开启影子副驾后，AI 拟好的回复会先出现在这里。"))
        } else {
            for (index, draft) in drafts.enumerated() {
                if index > 0 {
                    let sep = NSBox()
                    sep.boxType = .separator
                    draftsCard.content.addArrangedSubview(sep)
                }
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
                headViews.append(flexSpacer())
                let headRow = NSStackView(views: headViews)
                headRow.orientation = .horizontal
                headRow.alignment = .centerY
                headRow.spacing = 8
                draftsCard.content.addArrangedSubview(headRow)

                if !triggerText.isEmpty {
                    draftsCard.content.addArrangedSubview(paragraph("触发消息：\(triggerText)", size: 11, color: Theme.color("faint")))
                }
                draftsCard.content.addArrangedSubview(paragraph(
                    variantText.isEmpty ? "（无候选草稿内容）" : variantText,
                    size: 12,
                    color: Theme.color("ink")
                ))

                let approveBtn = ActionProxy.shared.bind(ActionButton("一键发送", kind: .primary)) {
                    postAction(["action": "copilot_approve", "id": draftId, "variant_index": 0], fallback: "已发送草稿 #\(draftId)")
                }
                approveBtn.controlSize = .small
                approveBtn.setContentHuggingPriority(.required, for: .horizontal)

                let rejectBtn = ActionProxy.shared.bind(ActionButton("忽略", kind: .danger)) {
                    postAction(["action": "copilot_reject", "id": draftId], fallback: "已忽略草稿 #\(draftId)")
                }
                rejectBtn.controlSize = .small
                rejectBtn.setContentHuggingPriority(.required, for: .horizontal)

                let btnRow = NSStackView(views: [approveBtn, rejectBtn, flexSpacer()])
                btnRow.orientation = .horizontal
                btnRow.alignment = .centerY
                btnRow.spacing = 8
                draftsCard.content.addArrangedSubview(btnRow)
            }
        }

        // Card 3: 私人记忆图谱 & 今日情报海报
        let people = list(payload["people"])
        let memoryCard = GlassCard(
            title: "私人记忆图谱 & 今日情报海报",
            caption: "\(people.count) 位联系人"
        )
        if people.isEmpty {
            memoryCard.content.addArrangedSubview(EmptyView("还没有建立私人记忆图谱。持续对话后会自动沉淀人物事实、变化与承诺。"))
        } else {
            for person in people.prefix(12) {
                let name = str(person["person"])
                let factsCount = int(person["facts_count"])
                let changesCount = int(person["changes_count"])
                let commitmentsCount = int(person["commitments_count"])
                let row = NSStackView(views: [
                    heading(name.isEmpty ? "未命名" : name, size: 12.5, weight: .medium),
                    flexSpacer(),
                    compactPill("事实 \(factsCount)", tint: Theme.green),
                    compactPill("变化 \(changesCount)", tint: changesCount > 0 ? Theme.color("warn") : Theme.color("muted")),
                    compactPill("承诺 \(commitmentsCount)", tint: commitmentsCount > 0 ? Theme.color("ok") : Theme.color("faint")),
                ])
                row.orientation = .horizontal
                row.alignment = .centerY
                row.spacing = 6
                memoryCard.content.addArrangedSubview(row)
            }
        }
        let sendIntelBtn = ActionProxy.shared.bind(ActionButton("推送今日情报海报卡片", kind: .primary)) {
            postAction(["action": "send_intel"], fallback: "已推送今日情报海报卡片")
        }
        sendIntelBtn.setContentHuggingPriority(.required, for: .horizontal)
        let intelRow = NSStackView(views: [sendIntelBtn, flexSpacer()])
        intelRow.orientation = .horizontal
        intelRow.alignment = .centerY
        memoryCard.content.addArrangedSubview(intelRow)

        // Card 4: 远程审批工单、五层防线与 MCP / 多通道状态
        let approvals = list(payload["approvals"])
        let remoteOpsEnabled = flag(payload["remote_ops_enabled"])
        let firewall = dict(payload["firewall"])
        let guardEnabled = flag(firewall["guard_enabled"])
        let privacyMask = flag(firewall["privacy_mask"])
        let channels = list(payload["channels"])
        let mcp = dict(payload["mcp"])
        let mcpServersCount = (mcp["servers"] as? [Any])?.count ?? 0
        let mcpToolCount = int(mcp["tool_count"])

        let opsCard = GlassCard(
            title: "远程审批工单、五层防线与 MCP / 多通道状态",
            caption: "\(approvals.count) 个待审批"
        )
        let statusPills = NSStackView(views: [
            compactPill(guardEnabled ? "五层防线：开启" : "五层防线：关闭", tint: guardEnabled ? Theme.color("ok") : Theme.color("warn")),
            compactPill(privacyMask ? "隐私脱敏：开启" : "隐私脱敏：关闭", tint: privacyMask ? Theme.color("ok") : Theme.color("muted")),
            compactPill(remoteOpsEnabled ? "远程运维：启用" : "远程运维：关闭", tint: remoteOpsEnabled ? Theme.color("ok") : Theme.color("faint")),
            compactPill("MCP：\(mcpServersCount) 服务 / \(mcpToolCount) 工具", tint: mcpServersCount > 0 ? Theme.green : Theme.color("muted")),
            flexSpacer(),
        ])
        statusPills.orientation = .horizontal
        statusPills.alignment = .centerY
        statusPills.spacing = 6
        opsCard.content.addArrangedSubview(statusPills)

        if !channels.isEmpty {
            var chViews: [NSView] = []
            for ch in channels.prefix(6) {
                let chName = str(ch["channel"])
                let chKind = str(ch["kind"])
                let chOk = flag(ch["ok"])
                let label = chKind.isEmpty ? chName : "\(chName)·\(chKind)"
                chViews.append(compactPill(
                    "\(label.isEmpty ? "通道" : label) \(chOk ? "在线" : "离线")",
                    tint: chOk ? Theme.color("ok") : Theme.color("bad")
                ))
            }
            chViews.append(flexSpacer())
            let chRow = NSStackView(views: chViews)
            chRow.orientation = .horizontal
            chRow.alignment = .centerY
            chRow.spacing = 6
            opsCard.content.addArrangedSubview(chRow)
        }

        if approvals.isEmpty {
            opsCard.content.addArrangedSubview(EmptyView("当前没有待审批的远程运维工单。"))
        } else {
            for (index, item) in approvals.enumerated() {
                if index > 0 {
                    let sep = NSBox()
                    sep.boxType = .separator
                    opsCard.content.addArrangedSubview(sep)
                }
                let appId = str(item["id"])
                let summary = str(item["summary"])

                let confirmBtn = ActionProxy.shared.bind(ActionButton("确认放行", kind: .primary)) {
                    postAction(["action": "remote_confirm", "id": appId], fallback: "已放行工单 #\(appId)")
                }
                confirmBtn.controlSize = .small
                confirmBtn.setContentHuggingPriority(.required, for: .horizontal)

                let cancelBtn = ActionProxy.shared.bind(ActionButton("取消", kind: .danger)) {
                    postAction(["action": "remote_cancel", "id": appId], fallback: "已取消工单 #\(appId)")
                }
                cancelBtn.controlSize = .small
                cancelBtn.setContentHuggingPriority(.required, for: .horizontal)

                let head = NSStackView(views: [
                    compactPill("#\(appId.isEmpty ? "\(index + 1)" : appId)", tint: Theme.color("warn")),
                    heading(summary.isEmpty ? "待审批远程操作" : summary, size: 12, weight: .medium),
                    flexSpacer(),
                    confirmBtn,
                    cancelBtn,
                ])
                head.orientation = .horizontal
                head.alignment = .centerY
                head.spacing = 8
                opsCard.content.addArrangedSubview(head)
            }
        }

        column.set([onboardingCard, draftsCard, memoryCard, opsCard])
        return column
    }

    // MARK: - 通用面板

    /// 后端接口的形状大多是 {ok, items|text, stats, ...}。
    /// 通用渲染器按这个约定铺卡片，新增接口不用再写一套界面。
    static func generic(_ context: PageContext, _ id: String) -> NSView {
        if settingsPages.contains(id) || id == "health" {
            return settingsPage(id, context)
        }
        let column = ScrollColumn()
        let payload = context.store.page ?? [:]
        let title = Navigation.item(id)?.label ?? "面板"

        // 数据还没回来（首次进入、接口慢）时给骨架，不要让整页看起来是空的。
        if payload.isEmpty {
            let card = GlassCard(title: title, caption: "加载中")
            let placeholder = NSStackView()
            placeholder.orientation = .vertical
            placeholder.alignment = .leading
            placeholder.spacing = 8
            for width: CGFloat in [0.52, 0.74, 0.38] {
                let line = SkeletonBar()
                line.widthAnchor.constraint(equalToConstant: 320 * width).isActive = true
                line.heightAnchor.constraint(equalToConstant: 10).isActive = true
                placeholder.addArrangedSubview(line)
            }
            card.content.addArrangedSubview(placeholder)
            card.content.addArrangedSubview(paragraph("正在读取本地数据…", size: 11, color: Theme.color("faint")))
            column.set([card])
            return column
        }

        if let error = payload["error"] as? String, !error.isEmpty, payload["ok"] as? Bool != true {
            let card = GlassCard(title: title, caption: "未启用")
            card.content.addArrangedSubview(EmptyView(error))
            column.set([card])
            return column
        }

        var cards: [NSView] = []

        // 文本型面板：摘要、周报、公告、指南都把正文放在 text 里。
        if let text = payload["text"] as? String, !text.isEmpty {
            let card = GlassCard(title: title, caption: "\(text.count) 字")
            card.content.addArrangedSubview(paragraph(text.prefix(6000).description))
            cards.append(card)
        }

        // 列表型面板：标题 + 细节，字段名各接口不完全一样，按优先级取。
        let items = list(payload["items"])
        if !items.isEmpty {
            let card = GlassCard(title: title, caption: "\(items.count) 项")
            for item in items.prefix(60) {
                let head = str(item["title"]).isEmpty
                    ? (str(item["name"]).isEmpty ? str(item["key"]) : str(item["name"]))
                    : str(item["title"])
                let detail = firstText(item, ["detail", "content", "text", "desc", "summary", "value"])
                let meta = firstText(item, ["time", "updated", "when", "chat", "who", "level"])
                let box = NSStackView()
                box.orientation = .vertical
                box.alignment = .leading
                box.spacing = 3
                if !head.isEmpty {
                    box.addArrangedSubview(heading(head, size: 12, weight: .medium))
                }
                if !detail.isEmpty { box.addArrangedSubview(paragraph(detail)) }
                if !meta.isEmpty {
                    box.addArrangedSubview(paragraph(meta, size: 10.5, color: Theme.color("faint")))
                }
                if box.arrangedSubviews.isEmpty {
                    box.addArrangedSubview(paragraph(compactJSON(item), size: 10.5, color: Theme.color("muted")))
                }
                card.content.addArrangedSubview(box)
            }
            cards.append(card)
        }

        // 统计型面板：stats 里的数字平铺成键值行。
        let stats = dict(payload["stats"])
        if !stats.isEmpty {
            let card = GlassCard(title: title + " · 统计")
            for key in stats.keys.sorted() {
                card.content.addArrangedSubview(KeyValueRow(key: key, value: readable(stats[key])))
            }
            cards.append(card)
        }

        // 嵌套对象：summary / poll / morning / recap 等，逐个展开成卡片。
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
                card.content.addArrangedSubview(KeyValueRow(key: inner, value: readable(value)))
                rows += 1
            }
            for (inner, value) in nested where value is [Any] {
                let items = (value as? [Any])?.count ?? 0
                if items > 0 {
                    card.content.addArrangedSubview(KeyValueRow(key: inner, value: "\(items) 项"))
                    rows += 1
                }
            }
            if rows > 0 { cards.append(card) }
        }

        // 字符串数组：files、steps、tags 这类。
        for key in payload.keys.sorted() where key != "items" {
            guard let array = payload[key] as? [Any], !array.isEmpty else { continue }
            let strings = array.map { str($0) }.filter { !$0.isEmpty }
            guard strings.count == array.count else { continue }
            let card = GlassCard(title: title + " · " + key, caption: "\(strings.count) 项")
            for entry in strings.prefix(40) {
                card.content.addArrangedSubview(paragraph(entry, size: 11.5))
            }
            cards.append(card)
        }

        // 剩下的标量字段（count、days、enabled……）汇总成一张概览卡。
        let scalars = payload.filter { key, value in
            guard key != "ok", key != "items", key != "text", key != "stats" else { return false }
            return !(value is [Any]) && !(value is JSON)
        }
        if !scalars.isEmpty {
            let card = GlassCard(title: title + " · 概览")
            for key in scalars.keys.sorted() {
                if let dictValue = scalars[key] as? JSON, dictValue.isEmpty { continue }
                card.content.addArrangedSubview(KeyValueRow(key: key, value: readable(scalars[key])))
            }
            if !card.content.arrangedSubviews.isEmpty { cards.append(card) }
        }

        if cards.isEmpty {
            let card = GlassCard(title: title)
            card.content.addArrangedSubview(EmptyView(emptyHint(id)))
            cards = [card]
        }
        column.set(cards)
        return column
    }

    /// 空面板的原因提示：告诉用户是没数据、还是没启用/没选群。
    static func emptyHint(_ id: String) -> String {
        switch id {
        case "journal": return "今天还没有归档。每日摘要生成后会自动写一份。"
        case "weekly": return "先在「会话」里选一个群，再回来看周报。"
        case "threads": return "先在「会话」里选一个群，话题脉络需要指定会话。"
        case "minutes": return "先在「会话」里选一个群，纪要需要一段群聊。"
        case "guide": return "先在「会话」里选一个群，新人指南按群生成。"
        case "agenda": return "先在「会话」里选一个群，周会准备按群生成。"
        case "bulletin": return "先在「会话」里选一个群，公告草稿按群生成。"
        case "graph": return "群内关系需要积累一些消息后才会出现。"
        case "playpool": return "还没有进行中的投票。"
        default: return "这个面板暂时没有数据。"
        }
    }

    static func firstText(_ item: JSON, _ keys: [String]) -> String {
        for key in keys {
            let value = str(item[key])
            if !value.isEmpty { return value }
        }
        return ""
    }

    static func readable(_ value: Any?) -> String {
        if let text = value as? String { return clockLike(text) }
        if let number = value as? NSNumber {
            let double = number.doubleValue
            if double > 1_600_000_000, double < 2_000_000_000 { return clock(number) }
            if double == double.rounded() { return String(format: "%.0f", double) }
            return String(format: "%.2f", double)
        }
        if let list = value as? [Any] {
            return list.isEmpty ? "—" : "\(list.count) 项"
        }
        if let dict = value as? JSON {
            return dict.isEmpty ? "—" : "\(dict.count) 项"
        }
        return str(value)
    }

    /// 字符串里若是秒级时间戳，转成可读时间。
    static func clockLike(_ text: String) -> String {
        guard let seconds = Double(text), seconds > 1_600_000_000, seconds < 2_000_000_000 else {
            return text
        }
        return clock(seconds)
    }

    static func compactJSON(_ item: JSON) -> String {
        guard let data = try? JSONSerialization.data(withJSONObject: item, options: [.sortedKeys]),
              let text = String(data: data, encoding: .utf8) else { return "—" }
        return text.count > 240 ? String(text.prefix(240)) + "…" : text
    }

    // MARK: - 工具

    static func flexSpacer() -> NSView {
        let view = NSView()
        view.setContentHuggingPriority(.defaultLow, for: .horizontal)
        return view
    }

    static func control(_ action: String, _ context: PageContext) {
        context.store.api.post("/api/control", ["action": action]) { result in
            switch result {
            case .success:
                context.toast("已发送 \(action)", true)
                context.reload()
            case .failure(let error):
                context.toast(error.localizedDescription, false)
            }
        }
    }
}

enum ControlAction { case start, stop, restart }

final class ActionProxy: NSObject {
    static let shared = ActionProxy()
    var handler: ((ControlAction) -> Void)?
    var upgradeHandler: (() -> Void)?
    private var dynamicHandlers: [Int: () -> Void] = [:]
    private var nextTag = 1

    @objc func start() { handler?(.start) }
    @objc func stop() { handler?(.stop) }
    @objc func restart() { handler?(.restart) }
    @objc func upgrade() { upgradeHandler?() }

    func resetDynamic() {
        dynamicHandlers.removeAll()
        nextTag = 1
    }

    func bind(_ button: ActionButton, _ action: @escaping () -> Void) -> ActionButton {
        let tag = nextTag
        nextTag += 1
        dynamicHandlers[tag] = action
        button.tag = tag
        button.target = self
        button.action = #selector(runDynamic(_:))
        return button
    }

    @objc private func runDynamic(_ sender: NSButton) {
        dynamicHandlers[sender.tag]?()
    }
}
