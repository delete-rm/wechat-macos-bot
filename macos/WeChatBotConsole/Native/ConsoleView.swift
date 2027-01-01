// 主窗口内容：侧边栏 + 顶部栏 + 页面容器。全部原生。

import AppKit

final class ConsoleView: NSView {
    private let backdrop = BackdropView()
    private let sidebar = SidebarView()
    private let contentHost = NSView()
    private let titleLabel = NSTextField(labelWithString: "")
    private let eyebrowLabel = NSTextField(labelWithString: "")
    private let descriptionLabel = NSTextField(labelWithString: "")
    private let statusPill = Pill(text: "连接中", tint: Theme.color("warn"))
    private let search = NSSearchField()
    private let spacer = NSView()
    private let toastLabel = NSTextField(labelWithString: "")
    private var currentPage = "home"
    private var store: Store?
    private var toastWork: DispatchWorkItem?
    private var rendering = false
    private var pendingRefresh: DispatchWorkItem?
    private var scrollMemory: [String: NSPoint] = [:]
    private var currentScroll: ScrollColumn?
    private var previousPage = "home"

    override var isFlipped: Bool { false }

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true

        backdrop.translatesAutoresizingMaskIntoConstraints = false
        addSubview(backdrop)

        sidebar.translatesAutoresizingMaskIntoConstraints = false
        addSubview(sidebar)

        eyebrowLabel.font = Theme.font(10, .semibold)
        eyebrowLabel.textColor = Theme.color("faint")
        titleLabel.font = Theme.roundedFont(22, .bold)
        titleLabel.textColor = Theme.color("ink")
        descriptionLabel.font = Theme.font(11.5)
        descriptionLabel.textColor = Theme.color("muted")
        descriptionLabel.lineBreakMode = .byTruncatingTail

        let titles = NSStackView(views: [eyebrowLabel, titleLabel, descriptionLabel])
        titles.orientation = .vertical
        titles.alignment = .leading
        titles.spacing = 1

        spacer.setContentHuggingPriority(.defaultLow, for: .horizontal)
        search.placeholderString = "搜索面板"
        search.font = Theme.font(11.5)
        search.controlSize = .small
        search.target = self
        search.action = #selector(searchSubmitted)
        search.widthAnchor.constraint(equalToConstant: 150).isActive = true
        search.delegate = self

        let paletteBtn = ActionButton("⌘K 搜索", target: self, action: #selector(paletteTapped))
        paletteBtn.controlSize = .small

        let refresh = ActionButton("刷新", target: self, action: #selector(refreshTapped))
        refresh.controlSize = .small

        let headerRow = NSStackView(views: [titles, spacer, paletteBtn, statusPill, refresh])
        headerRow.orientation = .horizontal
        headerRow.alignment = .centerY
        headerRow.spacing = 12
        headerRow.edgeInsets = NSEdgeInsets(top: 16, left: 4, bottom: 10, right: 4)

        contentHost.translatesAutoresizingMaskIntoConstraints = false

        toastLabel.font = Theme.font(11.5, .medium)
        toastLabel.textColor = Theme.color("ink")
        toastLabel.alignment = .center
        toastLabel.wantsLayer = true
        toastLabel.layer?.cornerRadius = 9
        toastLabel.layer?.backgroundColor = Theme.color("panelSolid").cgColor
        toastLabel.isHidden = true
        toastLabel.translatesAutoresizingMaskIntoConstraints = false
        toastLabel.setContentHuggingPriority(.defaultLow, for: .horizontal)
        addSubview(toastLabel)

        let main = NSView()
        main.translatesAutoresizingMaskIntoConstraints = false
        main.addSubview(headerRow)
        main.addSubview(contentHost)
        headerRow.translatesAutoresizingMaskIntoConstraints = false
        addSubview(main)

        NSLayoutConstraint.activate([
            backdrop.leadingAnchor.constraint(equalTo: leadingAnchor),
            backdrop.trailingAnchor.constraint(equalTo: trailingAnchor),
            backdrop.topAnchor.constraint(equalTo: topAnchor),
            backdrop.bottomAnchor.constraint(equalTo: bottomAnchor),

            sidebar.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 14),
            // 窗口是 fullSizeContentView，顶部要让出红绿灯按钮。
            sidebar.topAnchor.constraint(equalTo: topAnchor, constant: 44),
            sidebar.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -14),
            sidebar.widthAnchor.constraint(equalToConstant: 224),

            main.leadingAnchor.constraint(equalTo: sidebar.trailingAnchor, constant: 20),
            // 正文滚动区一直延伸到窗口右缘，滚动条才贴边；
            // 内容留白交给 ScrollColumn 的右侧 inset。
            main.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -2),
            main.topAnchor.constraint(equalTo: topAnchor, constant: 34),
            main.bottomAnchor.constraint(equalTo: bottomAnchor),

            headerRow.leadingAnchor.constraint(equalTo: main.leadingAnchor),
            headerRow.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -26),
            headerRow.topAnchor.constraint(equalTo: main.topAnchor),

            contentHost.leadingAnchor.constraint(equalTo: main.leadingAnchor),
            contentHost.trailingAnchor.constraint(equalTo: main.trailingAnchor),
            contentHost.topAnchor.constraint(equalTo: headerRow.bottomAnchor),
            contentHost.bottomAnchor.constraint(equalTo: main.bottomAnchor),

            toastLabel.centerXAnchor.constraint(equalTo: main.centerXAnchor),
            toastLabel.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -22),
            toastLabel.widthAnchor.constraint(lessThanOrEqualToConstant: 420),
            toastLabel.heightAnchor.constraint(greaterThanOrEqualToConstant: 30),
        ])

        sidebar.onSelect = { [weak self] id in self?.show(id) }
        sidebar.onRestart = { [weak self] in self?.restartServer() }
        sidebar.onCommandPalette = { [weak self] in self?.openCommandPalette() }
    }

    required init?(coder: NSCoder) { fatalError() }

    func attach(store: Store) {
        self.store = store
        store.onChange = { [weak self] in self?.refreshChrome() }
        show("home")
    }

    func openCommandPalette() {
        guard let store else { return }
        CommandPaletteController.shared.toggle(
            relativeTo: window,
            store: store,
            onNavigate: { [weak self] id in self?.show(id) },
            onOpenSettingsFilter: { [weak self] query in self?.openSettings(filter: query) },
            onToast: { [weak self] text, ok in self?.toast(text, ok) },
            onReload: { [weak self] in self?.reloadCurrent() }
        )
    }

    func openSettings(filter: String) {
        Pages.pendingSettingsFilter = filter
        show("settings_hub")
    }

    @objc private func paletteTapped() {
        openCommandPalette()
    }

    func show(_ id: String) {
        guard let store else { return }
        currentPage = id
        sidebar.select(id, notify: false)
        let item = Navigation.item(id)
        titleLabel.stringValue = item?.label ?? "控制台"
        let ws = Navigation.workspace(for: id)
        eyebrowLabel.stringValue = (Navigation.groups.first { group in
            group.items.contains { $0.id == ws }
        }?.title ?? "工作区").uppercased()
        descriptionLabel.stringValue = PageCopy.describe(id)

        // store.open 完成后会回调 onChange，由 refreshChrome 统一渲染，
        // 避免「显示 → 请求 → 再显示」的递归。
        store.open(id)
    }

    private func renderCurrent() {
        guard let store, !rendering else { return }
        rendering = true
        defer { rendering = false }
        let id = currentPage
        if let previous = currentScroll {
            scrollMemory[previousPage] = previous.scroll.contentView.bounds.origin
        }
        let context = PageContext(
            store: store,
            reload: { [weak self] in self?.reloadCurrent() },
            navigate: { [weak self] next in self?.show(next) },
            toast: { [weak self] text, ok in self?.toast(text, ok) }
        )
        let page = Pages.build(id, context)
        currentScroll = page as? ScrollColumn
        contentHost.subviews.forEach { $0.removeFromSuperview() }
        page.translatesAutoresizingMaskIntoConstraints = false
        contentHost.addSubview(page)
        NSLayoutConstraint.activate([
            page.leadingAnchor.constraint(equalTo: contentHost.leadingAnchor),
            page.trailingAnchor.constraint(equalTo: contentHost.trailingAnchor),
            page.topAnchor.constraint(equalTo: contentHost.topAnchor),
            page.bottomAnchor.constraint(equalTo: contentHost.bottomAnchor, constant: -12),
        ])
        if let remembered = scrollMemory[id], let column = currentScroll {
            column.scroll.contentView.scroll(to: remembered)
            column.scroll.reflectScrolledClipView(column.scroll.contentView)
        }
        previousPage = id
    }

    private func refreshChrome() {
        guard let store else { return }
        let version = str(store.runtime["version"])
        sidebar.setVersion(version)
        let bot = store.component("bot")
        let running = flag(bot["running"])
        statusPill.update(running ? "bot 运行中" : "bot 已停止", tint: running ? Theme.color("ok") : Theme.color("warn"))
        sidebar.setStatus(running ? "服务已连接" : "服务已连接 · bot 停止", ok: true)
        // 合并短时间内的多次回调：一次状态加载可能触发多条 onChange，
        // 每一条都重建整页会浪费 CPU。
        pendingRefresh?.cancel()
        let work = DispatchWorkItem { [weak self] in self?.renderCurrent() }
        pendingRefresh = work
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.03, execute: work)
    }

    /// 刷新状态与当前页数据；日志页不自动跟着滚动。
    private func reloadCurrent() {
        guard let store else { return }
        store.load()
        if currentPage != "logs" { store.reloadPage() }
    }

    func toast(_ text: String, _ ok: Bool) {
        toastWork?.cancel()
        toastLabel.stringValue = "  \(text)  "
        toastLabel.textColor = ok ? Theme.color("ink") : Theme.color("bad")
        toastLabel.isHidden = false
        let work = DispatchWorkItem { [weak self] in self?.toastLabel.isHidden = true }
        toastWork = work
        DispatchQueue.main.asyncAfter(deadline: .now() + 2.4, execute: work)
    }

    @objc private func refreshTapped() {
        reloadCurrent()
        toast("已刷新", true)
    }

    @objc private func searchSubmitted() {
        sidebar.filter(search.stringValue)
        if let hit = sidebar.bestMatch(search.stringValue) {
            show(hit)
        }
    }

    func reload() {
        reloadCurrent()
    }

    private func restartServer() {
        toast("正在重启本地服务…", true)
        Repo.restartConsole()
    }
}

extension ConsoleView: NSSearchFieldDelegate {
    func controlTextDidChange(_ notification: Notification) {
        sidebar.filter(search.stringValue)
    }
}

enum PageCopy {
    static func describe(_ id: String) -> String {
        switch id {
        case "home": return "5 步新手上手引导、三灯状态、一键场景预设与待审副驾草稿"
        case "tour": return "从零上手的交互式教程、6 大常用操作与快捷键速查"
        case "chats_hub": return "双栏实时会话、撤回原话抢救、上下文透视与时间轴"
        case "brain_hub": return "记忆大脑、私人人物图谱、可视化表情包纠错馆与知识库"
        case "groups_hub": return "21 项群聊能力收纳台：简报日报、洞察待办、群务投票与规则"
        case "system_hub": return "一键部署、可过滤实时日志、偏移与 MCP、用量与配置体检"
        case "settings_hub": return "单页实时搜索全部配置项，告别 13 页配置迷宫"
        case "overview": return "链路、用量与最近会话"
        case "lifeos": return "影子副驾、私人记忆图谱、首装体检与五层防线"
        case "ops": return "微信 / Gadget / OneBot / bot / 模型"
        case "chats": return "私聊与群聊的会话索引"
        case "memory": return "事实、画像与图片语音档案"
        case "timeline": return "按时间回看每一轮对话"
        case "digest": return "今天发生了什么"
        case "triage": return "需要你回应的消息"
        case "insights": return "群里的人和话题"
        case "groups": return "投票、接龙与纪要"
        case "knowledge": return "群规、黑话和事实卡"
        case "voice": return "克隆音色与语音回复"
        case "stickers": return "表情包词典"
        case "settings": return "全部配置项"
        case "identity": return "机器人账号与模型端点"
        case "trigger": return "什么时候回、回多快"
        case "memorycfg": return "记什么、什么时候主动说话"
        case "lifeoscfg": return "影子副驾、记忆图谱、远程审批与 MCP 设置"
        case "visioncfg": return "图片、表情与拍一拍"
        case "searchcfg": return "联网搜索与时效"
        case "voicecfg": return "语音条的后端与音色"
        case "sendcfg": return "发送通道与重试"
        case "advancedcfg": return "调试与危险操作"
        case "health": return "配置体检与备份"
        case "prompts": return "每个群单独的人设"
        case "misc": return "订阅、导出与后台任务"
        case "deploy": return "本地依赖与版本升级"
        case "logs": return "运行日志"
        case "recall": return "撤回前的原话、原图"
        case "docs": return "群文件的本地解析结果"
        case "trace": return "这一轮回答用到了哪些上下文"
        case "morning": return "每天第一条简报"
        case "radar": return "需要你留意的重要消息"
        case "followups": return "还没落地的话题"
        case "graph": return "谁和谁经常一起出现"
        case "threads": return "一个话题的完整脉络"
        case "decisions": return "群里定下来的事"
        case "faq": return "反复被问的问题"
        case "minutes": return "把一段群聊压成纪要"
        case "replay": return "错过的消息按时间回放"
        case "weekly": return "一周的群聊周报"
        case "guide": return "新人进群的指引"
        case "slang": return "群里黑话和梗的释义"
        case "livepoll": return "正在进行的投票与接龙"
        case "agenda": return "周会前的准备清单"
        case "bulletin": return "群公告草稿"
        case "links": return "群里分享过的链接"
        case "usage": return "调用量、tokens 与花费"
        case "doctor": return "配置体检与修复建议"
        case "backups": return "配置的历史备份"
        case "tasks": return "后台任务进度"
        case "schedule": return "定时提醒"
        case "media": return "上传给 bot 的图片和文件"
        case "journal": return "每日归档"
        default: return "微信机器人控制台"
        }
    }
}
