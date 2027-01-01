// 主窗口内容：侧边栏 + 顶部栏 + 页面容器。全部原生，工作区视图常驻缓存实现 0ms 瞬切。

import AppKit

/// 支持原地刷新的常驻工作区协议：切换或点击刷新时不拆视图树，只刷新内部数据。
protocol RefreshableWorkspace: AnyObject {
    func refreshWorkspace(silent: Bool)
}

final class ConsoleView: NSView {
    private let backdrop = BackdropView()
    private let sidebar = SidebarView()
    private let contentHost = NSView()
    private let titleLabel = NSTextField(labelWithString: "")
    private let eyebrowLabel = NSTextField(labelWithString: "")
    private let descriptionLabel = NSTextField(labelWithString: "")
    private let statusPill = Pill(text: "连接中", tint: Theme.color("warn"))
    private let spacer = NSView()
    private let toastBanner = ToastBanner()
    private let headerDivider = NSView()
    private var currentPage = "home"
    private var store: Store?
    private var toastWork: DispatchWorkItem?
    private var rendering = false
    private var pendingRefresh: DispatchWorkItem?
    private var scrollMemory: [String: NSPoint] = [:]
    private var currentScroll: ScrollColumn?
    private var previousPage = "home"

    /// 常驻缓存的工作区（切页仅切 isHidden，0ms 瞬切且完整保留输入内容与滚动位置）
    private static let cachedWorkspaceIds: Set<String> = [
        "chats_hub", "brain_hub", "groups_hub", "system_hub", "settings_hub", "tour",
    ]
    private var cachedViews: [String: NSView] = [:]
    private var transientView: NSView?
    private var activeView: NSView?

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
        titleLabel.font = Theme.roundedFont(23, .bold)
        titleLabel.textColor = Theme.color("ink")
        descriptionLabel.font = Theme.font(12)
        descriptionLabel.textColor = Theme.color("muted")
        descriptionLabel.lineBreakMode = .byTruncatingTail

        let titles = NSStackView(views: [eyebrowLabel, titleLabel, descriptionLabel])
        titles.orientation = .vertical
        titles.alignment = .leading
        titles.spacing = 2

        spacer.setContentHuggingPriority(.defaultLow, for: .horizontal)

        let paletteBtn = ActionButton("⌘K 搜索", target: self, action: #selector(paletteTapped))
        paletteBtn.controlSize = .small

        let refresh = ActionButton("刷新", target: self, action: #selector(refreshTapped))
        refresh.controlSize = .small

        let headerRow = NSStackView(views: [titles, spacer, paletteBtn, statusPill, refresh])
        headerRow.orientation = .horizontal
        headerRow.alignment = .centerY
        headerRow.spacing = 10
        headerRow.edgeInsets = NSEdgeInsets(top: 16, left: 4, bottom: 12, right: 4)

        headerDivider.wantsLayer = true
        headerDivider.layer?.backgroundColor = Theme.resolved(Theme.color("line")).cgColor
        headerDivider.translatesAutoresizingMaskIntoConstraints = false

        contentHost.translatesAutoresizingMaskIntoConstraints = false

        toastBanner.translatesAutoresizingMaskIntoConstraints = false

        let main = NSView()
        main.translatesAutoresizingMaskIntoConstraints = false
        main.addSubview(headerRow)
        main.addSubview(headerDivider)
        main.addSubview(contentHost)
        headerRow.translatesAutoresizingMaskIntoConstraints = false
        addSubview(main)
        // Toast 必须加在 main 之后，确保永远浮在最顶层不被页面遮挡！
        addSubview(toastBanner)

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

            main.leadingAnchor.constraint(equalTo: sidebar.trailingAnchor, constant: 22),
            main.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -4),
            main.topAnchor.constraint(equalTo: topAnchor, constant: 34),
            main.bottomAnchor.constraint(equalTo: bottomAnchor),

            headerRow.leadingAnchor.constraint(equalTo: main.leadingAnchor),
            headerRow.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -28),
            headerRow.topAnchor.constraint(equalTo: main.topAnchor),

            headerDivider.leadingAnchor.constraint(equalTo: main.leadingAnchor),
            headerDivider.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -28),
            headerDivider.topAnchor.constraint(equalTo: headerRow.bottomAnchor, constant: 2),
            headerDivider.heightAnchor.constraint(equalToConstant: 1),

            contentHost.leadingAnchor.constraint(equalTo: main.leadingAnchor),
            contentHost.trailingAnchor.constraint(equalTo: main.trailingAnchor),
            contentHost.topAnchor.constraint(equalTo: headerDivider.bottomAnchor, constant: 10),
            contentHost.bottomAnchor.constraint(equalTo: main.bottomAnchor),

            toastBanner.centerXAnchor.constraint(equalTo: main.centerXAnchor),
            toastBanner.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -24),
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
        // 带过滤条件打开设置页时丢弃旧缓存，确保搜索框立刻聚焦并应用筛选
        if let old = cachedViews.removeValue(forKey: "settings_hub") {
            old.removeFromSuperview()
        }
        show("settings_hub")
    }

    @objc private func paletteTapped() {
        openCommandPalette()
    }

    private func cacheKey(for id: String) -> String {
        if id == "takeover" || id == "chats" { return "chats_hub" }
        return id
    }

    func show(_ id: String) {
        guard let store else { return }
        pendingRefresh?.cancel()
        currentPage = id
        sidebar.select(id, notify: false)
        let item = Navigation.item(id)
        titleLabel.stringValue = item?.label ?? "控制台"
        let ws = Navigation.workspace(for: id)
        eyebrowLabel.stringValue = (Navigation.groups.first { group in
            group.items.contains { $0.id == ws }
        }?.title ?? "工作区").uppercased()
        descriptionLabel.stringValue = PageCopy.describe(id)

        // 先同步 0ms 切到目标视图（已有缓存直接显示，零等待），再后台按需静默拉数
        store.open(id)
        renderCurrent(rebuildCached: false)
    }

    private func mountInContentHost(_ view: NSView) {
        view.translatesAutoresizingMaskIntoConstraints = false
        contentHost.addSubview(view)
        NSLayoutConstraint.activate([
            view.leadingAnchor.constraint(equalTo: contentHost.leadingAnchor),
            view.trailingAnchor.constraint(equalTo: contentHost.trailingAnchor),
            view.topAnchor.constraint(equalTo: contentHost.topAnchor),
            view.bottomAnchor.constraint(equalTo: contentHost.bottomAnchor, constant: -12),
        ])
    }

    private func renderCurrent(rebuildCached: Bool = false) {
        guard let store, !rendering else { return }
        rendering = true
        defer { rendering = false }
        let id = currentPage
        let key = cacheKey(for: id)

        if let previous = currentScroll {
            scrollMemory[previousPage] = previous.scroll.contentView.bounds.origin
        }

        let context = PageContext(
            store: store,
            reload: { [weak self] in self?.reloadCurrent() },
            navigate: { [weak self] next in self?.show(next) },
            toast: { [weak self] text, ok in self?.toast(text, ok) }
        )

        if ConsoleView.cachedWorkspaceIds.contains(key) {
            // 隐藏临时非缓存页
            if let tv = transientView {
                tv.removeFromSuperview()
                transientView = nil
            }
            let target: NSView
            if !rebuildCached, let existing = cachedViews[key] {
                target = existing
            } else {
                if let old = cachedViews.removeValue(forKey: key) {
                    old.removeFromSuperview()
                }
                let built = Pages.build(id, context)
                mountInContentHost(built)
                cachedViews[key] = built
                target = built
            }
            for (k, v) in cachedViews {
                v.isHidden = (k != key)
            }
            // 若切往 chats_hub / takeover，0ms 切到对应子 Tab
            if let hub = target as? ChatsHubView {
                if id == "takeover" {
                    hub.selectTab(1)
                } else if id == "chats" || (id == "chats_hub" && previousPage != "chats_hub" && previousPage != "takeover") {
                    // 保留用户停在人工接管台时的 Tab 状态；仅显式切入 takeover 时跳到 Tab 1
                }
            }
            activeView = target
            currentScroll = target as? ScrollColumn
            previousPage = id
            return
        }

        // 非缓存页（如 home、子视图）：隐藏所有常驻工作区，仅替换临时视图
        for v in cachedViews.values { v.isHidden = true }
        transientView?.removeFromSuperview()
        let page = Pages.build(id, context)
        mountInContentHost(page)
        transientView = page
        activeView = page
        currentScroll = page as? ScrollColumn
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

        // 常驻工作区不因后台状态轮询被拆毁重建，彻底消除切页/输入时卡顿与焦点丢失
        let key = cacheKey(for: currentPage)
        if ConsoleView.cachedWorkspaceIds.contains(key), cachedViews[key] != nil {
            return
        }

        // 合并短时间内的多次回调：一次状态加载可能触发多条 onChange
        pendingRefresh?.cancel()
        let work = DispatchWorkItem { [weak self] in self?.renderCurrent(rebuildCached: false) }
        pendingRefresh = work
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.04, execute: work)
    }

    /// 刷新状态与当前页数据；常驻工作区原地刷新数据不拆视图树。
    private func reloadCurrent() {
        guard let store else { return }
        store.load()
        let key = cacheKey(for: currentPage)
        if ConsoleView.cachedWorkspaceIds.contains(key), let existing = cachedViews[key] {
            if let refreshable = existing as? RefreshableWorkspace {
                refreshable.refreshWorkspace(silent: false)
                return
            }
            renderCurrent(rebuildCached: true)
            return
        }
        if currentPage != "logs" { store.reloadPage() }
    }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        headerDivider.layer?.backgroundColor = Theme.resolved(Theme.color("line")).cgColor
    }

    func toast(_ text: String, _ ok: Bool) {
        toastWork?.cancel()
        toastBanner.show(text, ok: ok)
        let work = DispatchWorkItem { [weak self] in self?.toastBanner.isHidden = true }
        toastWork = work
        DispatchQueue.main.asyncAfter(deadline: .now() + 2.8, execute: work)
    }

    @objc private func refreshTapped() {
        reloadCurrent()
        toast("已刷新当前工作区", true)
    }

    func reload() {
        reloadCurrent()
    }

    private func restartServer() {
        toast("正在重启本地服务…", true)
        Repo.restartConsole()
    }
}

enum PageCopy {
    static func describe(_ id: String) -> String {
        switch id {
        case "home": return "5 步新手上手引导、三灯状态、一键场景预设与待审副驾草稿"
        case "tour": return "从零上手的交互式教程、6 大常用操作与快捷键速查"
        case "chats_hub": return "双栏实时会话、人工介入快捷回复、撤回原话抢救与时间轴"
        case "takeover": return "选定会话一键暂停 AI、自定义快捷回复并直接人工发进微信"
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
