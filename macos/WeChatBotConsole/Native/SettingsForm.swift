// schema 驱动的原生设置表单。字段类型来自 /api/state 的 config.schema。

import AppKit

final class SettingsForm: NSObject {
    private(set) var view: NSView!
    private let context: PageContext
    private let pageIds: Set<String>
    private var editors: [String: FieldEditor] = [:]
    private let dirtyLabel = NSTextField(labelWithString: "")

    init(pageId: String, context: PageContext) {
        self.context = context
        self.pageIds = SettingsForm.pages(for: pageId, schema: context.store.schema)
        super.init()

        let store = context.store
        let schema = store.schema
        let values = store.configValues

        let column = ScrollColumn()
        var pages: [NSView] = []
        let selected = schema.filter { pageIds.contains(str($0["id"])) }
        if selected.isEmpty {
            let empty = GlassCard(title: Navigation.item(pageId)?.label ?? "设置")
            empty.content.addArrangedSubview(EmptyView("当前服务端尚未提供该分组的配置项。"))
            pages.append(empty)
        }

        for page in selected {
            let form = GlassCard(title: str(page["title"]))
            let hint = paragraph(str(page["hint"]), color: Theme.color("faint"))
            form.content.addArrangedSubview(hint)
            for field in list(page["fields"]) {
                let editor = FieldEditor(field: field, value: values[str(field["key"])])
                editor.onChange = { [weak self] in self?.markDirty() }
                editors[str(field["key"])] = editor
                form.content.addArrangedSubview(editor.view)
            }
            pages.append(form)
        }

        dirtyLabel.font = Theme.font(11)
        dirtyLabel.textColor = Theme.color("faint")

        let save = ActionButton("保存", kind: .primary, target: self, action: #selector(saveTapped))
        let saveAll = ActionButton("保存全部改动", target: self, action: #selector(saveTapped))
        let spacer = Pages.flexSpacer()
        let buttons = NSStackView(views: [dirtyLabel, spacer, saveAll, save])
        buttons.orientation = .horizontal
        buttons.alignment = .centerY
        buttons.spacing = 8
        buttons.edgeInsets = NSEdgeInsets(top: 6, left: 2, bottom: 2, right: 2)
        pages.append(buttons)

        column.set(pages)
        view = column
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
