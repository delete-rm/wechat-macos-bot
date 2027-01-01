// schema 驱动的原生设置表单。字段类型来自 /api/state 的 config.schema。

import AppKit

final class SettingsForm: NSObject {
    private(set) var view: NSView!
    private let context: PageContext
    private let pageId: String
    private let pageIds: Set<String>
    private let isHub: Bool
    private var editors: [String: FieldEditor] = [:]
    private let dirtyLabel = NSTextField(labelWithString: "")

    private struct GroupEntry {
        let id: String
        let title: String
        let card: GlassCard
        let fields: [(key: String, label: String, help: String, view: NSView)]
    }

    private struct CategoryDef {
        let title: String
        let groupIds: Set<String>? // nil 表示全部
    }

    private static let hubCategories: [CategoryDef] = [
        CategoryDef(title: "全部", groupIds: nil),
        CategoryDef(title: "身份与模型", groupIds: ["identity"]),
        CategoryDef(title: "触发与限流", groupIds: ["trigger", "rate"]),
        CategoryDef(title: "个人外脑", groupIds: ["lifeos"]),
        CategoryDef(title: "记忆与主动", groupIds: ["session", "brain", "proactive"]),
        CategoryDef(title: "视觉与语音", groupIds: ["vision", "voice"]),
        CategoryDef(title: "发送与高级", groupIds: ["send", "search", "advanced"]),
    ]

    private var groups: [GroupEntry] = []
    private var categoryButtons: [SettingsFilterPill] = []
    private var selectedCategoryIndex = 0
    private var searchField: NSSearchField?
    private var filterEmptyCard: GlassCard?
    private var filterEmptyLabel: NSTextField?
    private var filterSummaryLabel: NSTextField?
    private weak var scrollColumn: ScrollColumn?

    init(pageId: String, context: PageContext, initialFilter: String = "") {
        self.context = context
        self.pageId = pageId
        self.isHub = (pageId == "settings_hub" || pageId == "settings")
        self.pageIds = SettingsForm.pages(for: pageId, schema: context.store.schema)
        super.init()

        let store = context.store
        let schema = store.schema
        let values = store.configValues

        let column = ScrollColumn()
        self.scrollColumn = column
        var pages: [NSView] = []

        if isHub {
            pages.append(buildHubToolbar(initialFilter: initialFilter))
        }

        let selected = schema.filter { pageIds.contains(str($0["id"])) }
        if selected.isEmpty {
            let empty = GlassCard(title: Navigation.item(pageId)?.label ?? "设置")
            empty.content.addArrangedSubview(EmptyView("当前服务端尚未提供该分组的配置项。"))
            pages.append(empty)
        }

        for page in selected {
            let groupId = str(page["id"])
            let groupTitle = str(page["title"])
            let form = GlassCard(title: groupTitle)
            let hintText = str(page["hint"])
            if !hintText.isEmpty {
                let hint = paragraph(hintText, color: Theme.color("faint"))
                form.content.addArrangedSubview(hint)
            }
            var fieldEntries: [(key: String, label: String, help: String, view: NSView)] = []
            for field in list(page["fields"]) {
                let key = str(field["key"])
                let label = str(field["label"])
                let help = str(field["help"])
                let editor = FieldEditor(field: field, value: values[key])
                editor.onChange = { [weak self] in self?.markDirty() }
                editors[key] = editor
                form.content.addArrangedSubview(editor.view)
                fieldEntries.append((key: key, label: label, help: help, view: editor.view))
            }
            groups.append(GroupEntry(id: groupId, title: groupTitle, card: form, fields: fieldEntries))
            pages.append(form)
        }

        if isHub {
            let emptyCard = GlassCard(title: "没有匹配的配置项")
            let emptyLabel = NSTextField(wrappingLabelWithString: "尝试换一个关键词，或切回「全部」分类查看所有配置项。")
            emptyLabel.font = Theme.font(12)
            emptyLabel.textColor = Theme.color("faint")
            emptyLabel.alignment = .center
            emptyCard.content.addArrangedSubview(emptyLabel)
            emptyCard.isHidden = true
            self.filterEmptyCard = emptyCard
            self.filterEmptyLabel = emptyLabel
            pages.append(emptyCard)
        }

        dirtyLabel.font = Theme.font(11)
        dirtyLabel.textColor = Theme.color("faint")
        dirtyLabel.stringValue = "没有未保存改动"

        let save = ActionButton(isHub ? "保存改动" : "保存", kind: .primary, target: self, action: #selector(saveTapped))
        let saveAll = ActionButton("保存全部改动", target: self, action: #selector(saveTapped))
        let spacer = Pages.flexSpacer()
        let buttons = NSStackView(views: isHub ? [dirtyLabel, spacer, save] : [dirtyLabel, spacer, saveAll, save])
        buttons.orientation = .horizontal
        buttons.alignment = .centerY
        buttons.spacing = 8
        buttons.edgeInsets = NSEdgeInsets(top: 6, left: 2, bottom: 2, right: 2)
        pages.append(buttons)

        column.set(pages)

        // 防止调用方只保留 view（如 SettingsForm(...).view）时控制器被提前释放，
        // 同时在视图离开窗口时自动断开引用，避免循环引用泄漏。
        let anchor = SettingsRetentionAnchor(owner: self)
        column.addSubview(anchor)

        view = column

        if isHub {
            applyFilter()
        }
    }

    private func buildHubToolbar(initialFilter: String) -> GlassCard {
        let card = GlassCard(title: "快速筛选配置", caption: "实时检索")

        let search = NSSearchField()
        search.placeholderString = "搜索任意配置项，例如：模型 / 静音 / mcp / 隐私 / 表情…"
        search.font = Theme.font(12)
        search.stringValue = initialFilter
        search.target = self
        search.action = #selector(searchChanged)
        search.delegate = self
        self.searchField = search

        let summary = NSTextField(labelWithString: "")
        summary.font = Theme.font(11)
        summary.textColor = Theme.color("faint")
        summary.setContentHuggingPriority(.required, for: .horizontal)
        self.filterSummaryLabel = summary

        let searchRow = NSStackView(views: [search, summary])
        searchRow.orientation = .horizontal
        searchRow.alignment = .centerY
        searchRow.spacing = 10
        card.content.addArrangedSubview(searchRow)

        categoryButtons.removeAll()
        var pillViews: [NSView] = []
        for (index, category) in SettingsForm.hubCategories.enumerated() {
            let pill = SettingsFilterPill(title: category.title, active: index == selectedCategoryIndex)
            pill.onClick = { [weak self] in
                self?.selectCategory(index)
            }
            categoryButtons.append(pill)
            pillViews.append(pill)
        }
        pillViews.append(Pages.flexSpacer())

        let pillsRow = NSStackView(views: pillViews)
        pillsRow.orientation = .horizontal
        pillsRow.alignment = .centerY
        pillsRow.spacing = 6
        card.content.addArrangedSubview(pillsRow)

        return card
    }

    private func selectCategory(_ index: Int) {
        guard index >= 0, index < SettingsForm.hubCategories.count else { return }
        selectedCategoryIndex = index
        for (idx, pill) in categoryButtons.enumerated() {
            pill.isActive = (idx == index)
        }
        applyFilter()
    }

    @objc private func searchChanged() {
        applyFilter()
    }

    private func applyFilter() {
        guard isHub else { return }
        let query = (searchField?.stringValue ?? "")
            .trimmingCharacters(in: .whitespacesAndNewlines)
            .lowercased()
        let allowedGroups = SettingsForm.hubCategories[selectedCategoryIndex].groupIds

        var visibleGroups = 0
        var visibleFields = 0
        var totalFields = 0

        for group in groups {
            totalFields += group.fields.count
            let inCategory = allowedGroups == nil || allowedGroups!.contains(group.id)
            if !inCategory {
                group.card.isHidden = true
                continue
            }
            var groupMatches = 0
            for field in group.fields {
                let matched: Bool
                if query.isEmpty {
                    matched = true
                } else {
                    matched = field.label.lowercased().contains(query)
                        || field.help.lowercased().contains(query)
                        || field.key.lowercased().contains(query)
                }
                field.view.isHidden = !matched
                if matched { groupMatches += 1 }
            }
            group.card.isHidden = (groupMatches == 0)
            if groupMatches > 0 {
                visibleGroups += 1
                visibleFields += groupMatches
                group.card.setCaption("\(groupMatches) 项")
            }
        }

        if let emptyCard = filterEmptyCard {
            let showEmpty = (visibleGroups == 0 && !groups.isEmpty)
            emptyCard.isHidden = !showEmpty
            if showEmpty {
                let catTitle = SettingsForm.hubCategories[selectedCategoryIndex].title
                if query.isEmpty {
                    filterEmptyLabel?.stringValue = "「\(catTitle)」分类下当前没有可显示的配置项。"
                } else {
                    filterEmptyLabel?.stringValue = "没有找到匹配「\(query)」的配置项，试试更换关键词或切换到「全部」分类。"
                }
            }
        }

        if let summary = filterSummaryLabel {
            if query.isEmpty && selectedCategoryIndex == 0 {
                summary.stringValue = "共 \(totalFields) 项"
            } else {
                summary.stringValue = "显示 \(visibleFields) / \(totalFields) 项"
            }
        }

        scrollColumn?.needsLayout = true
        scrollColumn?.layoutSubtreeIfNeeded()
    }

    private static func pages(for pageId: String, schema: [JSON]) -> Set<String> {
        switch pageId {
        case "identity": return ["identity"]
        case "trigger": return ["trigger", "rate"]
        case "memorycfg": return ["session", "brain", "proactive"]
        case "lifeoscfg": return ["lifeos"]
        case "visioncfg": return ["vision"]
        case "searchcfg": return ["search"]
        case "voicecfg": return ["voice"]
        case "sendcfg": return ["send"]
        case "advancedcfg": return ["advanced"]
        default: return Set(schema.map { str($0["id"]) })
        }
    }

    private func markDirty() {
        let count = editors.values.filter(\.dirty).count
        dirtyLabel.stringValue = count == 0 ? "没有未保存改动" : "\(count) 项未保存"
        dirtyLabel.textColor = count == 0 ? Theme.color("faint") : Theme.color("warn")
    }

    @objc private func saveTapped() {
        var patch: JSON = [:]
        for (key, editor) in editors where editor.dirty {
            patch[key] = editor.value
        }
        guard !patch.isEmpty else {
            context.toast("没有需要保存的改动", true)
            return
        }
        context.store.api.post("/api/config", patch) { [weak self] result in
            guard let self else { return }
            switch result {
            case .success:
                self.editors.values.forEach { $0.markClean() }
                self.markDirty()
                self.context.toast("已保存 \(patch.count) 项", true)
                self.context.store.load()
            case .failure(let error):
                self.context.toast(error.localizedDescription, false)
            }
        }
    }
}

extension SettingsForm: NSSearchFieldDelegate {
    func controlTextDidChange(_ notification: Notification) {
        applyFilter()
    }
}

// MARK: - 辅助组件

private final class SettingsRetentionAnchor: NSView {
    private var owner: AnyObject?
    private var attachedToWindow = false

    init(owner: AnyObject) {
        self.owner = owner
        super.init(frame: .zero)
        isHidden = true
    }

    required init?(coder: NSCoder) { fatalError() }

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        if window != nil {
            attachedToWindow = true
        } else if attachedToWindow {
            owner = nil
        }
    }
}

private final class SettingsFilterPill: NSView {
    var onClick: (() -> Void)?
    var isActive: Bool { didSet { applyStyle() } }
    private let label = NSTextField(labelWithString: "")

    init(title: String, active: Bool) {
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
            layer?.backgroundColor = Theme.resolved(Theme.color("panelSolid")).withAlphaComponent(0.5).cgColor
            layer?.borderColor = Theme.resolved(Theme.color("lineStrong")).cgColor
        }
    }
}

// MARK: - 字段编辑器

final class FieldEditor: NSObject {
    private(set) var view: NSView!
    private(set) var value: Any
    private(set) var dirty = false
    var onChange: (() -> Void)?
    private let field: JSON
    private var control: NSControl?
    private var textView: NSTextView?
    private let original: Any
    private var fieldType = ""

    init(field: JSON, value raw: Any?) {
        self.field = field
        self.original = raw ?? NSNull()
        self.value = raw ?? ""
        self.control = nil
        self.textView = nil
        super.init()

        let type = str(field["type"])
        let key = str(field["key"])
        let label = str(field["label"])
        let help = str(field["help"])

        let title = NSTextField(labelWithString: label)
        title.font = Theme.font(11.5, .medium)
        title.textColor = Theme.color("ink")
        let helpLabel = paragraph(help, size: 10.5, color: Theme.color("faint"))

        var editor: NSControl
        switch type {
        case "boolean":
            let toggle = NSSwitch()
            toggle.state = flag(raw) ? .on : .off
            toggle.target = self
            toggle.action = #selector(changed)
            editor = toggle
        case "number":
            let fieldControl = NSTextField()
            fieldControl.font = Theme.font(12)
            fieldControl.stringValue = raw.map { "\(num($0))" } ?? ""
            if let value = raw as? NSNumber, value.doubleValue == value.doubleValue.rounded() {
                fieldControl.stringValue = String(format: "%.0f", value.doubleValue)
            }
            fieldControl.target = self
            fieldControl.action = #selector(changed)
            fieldControl.delegate = self
            fieldControl.placeholderString = str(field["min"]).isEmpty ? "" : "\(str(field["min"])) – \(str(field["max"]))"
            editor = fieldControl
        case "select":
            let popup = NSPopUpButton()
            for option in list(field["options"]) {
                popup.addItem(withTitle: str(option["label"]))
                popup.lastItem?.representedObject = str(option["value"])
            }
            if let index = list(field["options"]).firstIndex(where: { str($0["value"]) == str(raw) }) {
                popup.selectItem(at: index)
            }
            popup.target = self
            popup.action = #selector(changed)
            editor = popup
        case "array":
            let text = NSTextField()
            text.font = NSFont.monospacedSystemFont(ofSize: 11, weight: .regular)
            text.stringValue = strings(raw).joined(separator: "\n")
            text.placeholderString = "每行一项"
            text.target = self
            text.action = #selector(changed)
            text.delegate = self
            editor = text
        case "textarea":
            let scroll = NSScrollView()
            let text = NSTextView()
            text.font = Theme.font(12)
            text.string = str(raw)
            text.isRichText = false
            text.autoresizingMask = [.width]
            scroll.documentView = text
            scroll.hasVerticalScroller = true
            scroll.borderType = .bezelBorder
            scroll.translatesAutoresizingMaskIntoConstraints = false
            scroll.heightAnchor.constraint(equalToConstant: 78).isActive = true
            text.delegate = self
            text.identifier = NSUserInterfaceItemIdentifier(key)
            let column = NSStackView(views: [title, scroll, helpLabel])
            column.orientation = .vertical
            column.alignment = .width
            column.spacing = 3
            self.textView = text
            self.fieldType = type
            self.view = column
            return
        default:
            let text = NSTextField()
            text.font = type == "password" ? NSFont.monospacedSystemFont(ofSize: 11.5, weight: .regular) : Theme.font(12)
            text.stringValue = str(raw)
            if type == "password" {
                text.placeholderString = "留空表示不修改"
            }
            text.target = self
            text.action = #selector(changed)
            text.delegate = self
            editor = text
        }

        self.control = editor
        self.textView = nil
        fieldType = type
        editor.translatesAutoresizingMaskIntoConstraints = false
        if type != "boolean" {
            editor.widthAnchor.constraint(greaterThanOrEqualToConstant: 220).isActive = true
        }
        let row: NSStackView
        if type == "boolean" {
            let spacer = Pages.flexSpacer()
            row = NSStackView(views: [title, spacer, editor])
            row.orientation = .horizontal
            row.alignment = .centerY
        } else {
            row = NSStackView(views: [title, editor])
            row.orientation = .vertical
            row.alignment = .width
            row.spacing = 4
        }
        let column = NSStackView(views: [row, helpLabel])
        column.orientation = .vertical
        column.alignment = .width
        column.spacing = 2
        column.edgeInsets = NSEdgeInsets(top: 4, left: 0, bottom: 4, right: 0)
        self.view = column
    }

    func markClean() { dirty = false }

    @objc private func changed() {
        recompute()
        onChange?()
    }

    private func recompute() {
        let type = fieldType
        switch type {
        case "boolean":
            value = (control as? NSSwitch)?.state == .on
        case "number":
            value = Double((control as? NSTextField)?.stringValue ?? "") ?? 0
        case "select":
            value = (control as? NSPopUpButton)?.selectedItem?.representedObject as? String ?? ""
        case "array":
            value = ((control as? NSTextField)?.stringValue ?? "")
                .split(separator: "\n")
                .map { $0.trimmingCharacters(in: .whitespaces) }
                .filter { !$0.isEmpty }
        case "textarea":
            value = textView?.string ?? ""
        default:
            value = (control as? NSTextField)?.stringValue ?? ""
        }
        dirty = !equals(value, original)
    }

    private func equals(_ lhs: Any, _ rhs: Any) -> Bool {
        if let left = lhs as? Bool, let right = rhs as? Bool { return left == right }
        if let left = lhs as? Double, let right = rhs as? NSNumber { return left == right.doubleValue }
        if let left = lhs as? String, let right = rhs as? String { return left == right }
        if let left = lhs as? [String], let right = rhs as? [String] { return left == right }
        if lhs is NSNull { return str(rhs).isEmpty }
        return "\(lhs)" == "\(rhs)"
    }
}

extension FieldEditor: NSTextFieldDelegate {
    func controlTextDidChange(_ notification: Notification) {
        recompute()
        onChange?()
    }
}

extension FieldEditor: NSTextViewDelegate {
    func textDidChange(_ notification: Notification) {
        recompute()
        onChange?()
    }
}
