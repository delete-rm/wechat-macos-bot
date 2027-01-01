// 原生 UI 组件：玻璃卡片、指标块、状态点、按钮、空态。

import AppKit

// MARK: - 基础绘制

/// 纵向排列、子视图强制撑满宽度的 stack。
///
/// 系统 NSStackView 的 `.width` 对齐在部分 macOS 版本上会退化成右对齐
/// （实测 15.8：卡片被压成 157pt 宽并贴到右边）。这里给每个 arranged
/// subview 补一条等宽约束，行为确定。
final class FillStack: NSStackView {
    var insetLeft: CGFloat = 0
    var insetRight: CGFloat = 0

    override func addArrangedSubview(_ view: NSView) {
        super.addArrangedSubview(view)
        view.translatesAutoresizingMaskIntoConstraints = false
        view.widthAnchor.constraint(equalTo: widthAnchor, constant: -(insetLeft + insetRight)).isActive = true
    }
}

final class GlassCard: NSView {
    private let titleLabel = NSTextField(labelWithString: "")
    private let captionLabel = NSTextField(labelWithString: "")
    let content = FillStack()
    private let headerRow = NSStackView()
    private let divider = NSBox()

    init(title: String, caption: String = "") {
        super.init(frame: .zero)
        wantsLayer = true
        layer?.cornerRadius = 16
        layer?.borderWidth = 1

        titleLabel.stringValue = title
        titleLabel.font = Theme.font(13, .semibold)
        titleLabel.textColor = Theme.color("ink")
        captionLabel.stringValue = caption
        captionLabel.font = Theme.font(11)
        captionLabel.textColor = Theme.color("faint")
        captionLabel.alignment = .right

        let dot = Dot(color: Theme.green, size: 7)
        let head = NSStackView(views: [dot, titleLabel])
        head.orientation = .horizontal
        head.alignment = .centerY
        head.spacing = 8
        let spacer = NSView()
        spacer.setContentHuggingPriority(.defaultLow, for: .horizontal)
        headerRow.addArrangedSubview(head)
        headerRow.addArrangedSubview(spacer)
        headerRow.addArrangedSubview(captionLabel)
        headerRow.orientation = .horizontal
        headerRow.alignment = .centerY
        headerRow.distribution = .fill
        headerRow.translatesAutoresizingMaskIntoConstraints = false

        content.orientation = .vertical
        content.alignment = .width
        content.spacing = 10
        content.translatesAutoresizingMaskIntoConstraints = false

        divider.boxType = .separator
        divider.translatesAutoresizingMaskIntoConstraints = false

        // 卡片内部不用嵌套 NSStackView：嵌套的宽度分配在
        // arrangedSubviews 里不可靠，会把内容挤到右侧。直接约束。
        addSubview(headerRow)
        addSubview(divider)
        addSubview(content)
        NSLayoutConstraint.activate([
            headerRow.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 15),
            headerRow.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -15),
            headerRow.topAnchor.constraint(equalTo: topAnchor, constant: 11),

            divider.leadingAnchor.constraint(equalTo: leadingAnchor),
            divider.trailingAnchor.constraint(equalTo: trailingAnchor),
            divider.topAnchor.constraint(equalTo: headerRow.bottomAnchor, constant: 10),
            divider.heightAnchor.constraint(equalToConstant: 1),

            content.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 15),
            content.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -15),
            content.topAnchor.constraint(equalTo: divider.bottomAnchor, constant: 13),
            content.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -15),
        ])
        applyColors()
    }

    required init?(coder: NSCoder) { fatalError() }

    func setCaption(_ text: String) { captionLabel.stringValue = text }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        applyColors()
    }

    private func applyColors() {
        layer?.backgroundColor = Theme.color("panel").cgColor
        layer?.borderColor = Theme.color("lineStrong").cgColor
        titleLabel.textColor = Theme.color("ink")
        captionLabel.textColor = Theme.color("faint")
    }

    /// 纵向排列若干行，自动撑满卡片宽度。
    func stack(_ views: [NSView], spacing: CGFloat = 10) -> NSStackView {
        let stack = NSStackView(views: views)
        stack.orientation = .vertical
        stack.alignment = .width
        stack.spacing = spacing
        return stack
    }
}

final class Dot: NSView {
    private var color: NSColor
    private let size: CGFloat

    init(color: NSColor, size: CGFloat = 8) {
        self.color = color
        self.size = size
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        NSLayoutConstraint.activate([
            widthAnchor.constraint(equalToConstant: size),
            heightAnchor.constraint(equalToConstant: size),
        ])
    }

    required init?(coder: NSCoder) { fatalError() }

    func setColor(_ next: NSColor) {
        color = next
        needsDisplay = true
    }

    override func draw(_ dirtyRect: NSRect) {
        let glow = NSBezierPath(ovalIn: bounds.insetBy(dx: -3, dy: -3))
        color.withAlphaComponent(0.18).setFill()
        glow.fill()
        color.setFill()
        NSBezierPath(ovalIn: bounds).fill()
    }
}

final class Pill: NSView {
    private let label = NSTextField(labelWithString: "")
    private var tint: NSColor

    init(text: String, tint: NSColor) {
        self.tint = tint
        super.init(frame: .zero)
        wantsLayer = true
        layer?.cornerRadius = 10
        layer?.borderWidth = 1
        label.stringValue = text
        label.font = Theme.font(11.5, .medium)
        label.translatesAutoresizingMaskIntoConstraints = false
        addSubview(label)
        NSLayoutConstraint.activate([
            label.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 9),
            label.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -9),
            label.topAnchor.constraint(equalTo: topAnchor, constant: 3),
            label.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -3),
        ])
        apply()
    }

    required init?(coder: NSCoder) { fatalError() }

    func update(_ text: String, tint: NSColor) {
        label.stringValue = text
        self.tint = tint
        apply()
    }

    private func apply() {
        label.textColor = tint
        layer?.backgroundColor = tint.withAlphaComponent(0.12).cgColor
        layer?.borderColor = tint.withAlphaComponent(0.32).cgColor
    }
}

final class StatTile: NSView {
    private let valueLabel = NSTextField(labelWithString: "—")
    private let nameLabel = NSTextField(labelWithString: "")

    init(name: String, value: String = "—", accent: Bool = false) {
        super.init(frame: .zero)
        wantsLayer = true
        layer?.cornerRadius = 14
        layer?.backgroundColor = Theme.color("panel").cgColor
        layer?.borderWidth = 1
        layer?.borderColor = Theme.color("lineStrong").cgColor

        nameLabel.stringValue = name
        nameLabel.font = Theme.font(10.5)
        nameLabel.textColor = Theme.color("faint")
        valueLabel.stringValue = value
        valueLabel.font = Theme.roundedFont(accent ? 23 : 20, .semibold)
        valueLabel.textColor = accent ? Theme.green : Theme.color("ink")

        let stack = NSStackView(views: [nameLabel, valueLabel])
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 3
        stack.translatesAutoresizingMaskIntoConstraints = false
        addSubview(stack)
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 13),
            stack.trailingAnchor.constraint(lessThanOrEqualTo: trailingAnchor, constant: -12),
            stack.topAnchor.constraint(equalTo: topAnchor, constant: 11),
            stack.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -11),
        ])
    }

    required init?(coder: NSCoder) { fatalError() }

    func setValue(_ text: String, tint: NSColor? = nil) {
        valueLabel.stringValue = text
        if let tint { valueLabel.textColor = tint }
    }
}

final class KeyValueRow: NSView {
    init(key: String, value: String, valueColor: NSColor? = nil) {
        super.init(frame: .zero)
        let k = NSTextField(labelWithString: key)
        k.font = Theme.font(12)
        k.textColor = Theme.resolved(Theme.color("muted"))
        k.setContentHuggingPriority(.defaultHigh, for: .horizontal)
        let v = NSTextField(labelWithString: value)
        v.font = Theme.font(12, .medium)
        v.textColor = Theme.resolved(valueColor ?? Theme.color("ink"))
        v.alignment = .right
        v.lineBreakMode = .byTruncatingTail
        let spacer = NSView()
        spacer.setContentHuggingPriority(.defaultLow, for: .horizontal)
        let row = NSStackView(views: [k, spacer, v])
        row.orientation = .horizontal
        row.alignment = .centerY
        row.spacing = 12
        row.translatesAutoresizingMaskIntoConstraints = false
        addSubview(row)
        NSLayoutConstraint.activate([
            row.leadingAnchor.constraint(equalTo: leadingAnchor),
            row.trailingAnchor.constraint(equalTo: trailingAnchor),
            row.topAnchor.constraint(equalTo: topAnchor, constant: 2),
            row.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -2),
        ])
    }

    required init?(coder: NSCoder) { fatalError() }
}

final class EmptyView: NSView {
    init(_ text: String) {
        super.init(frame: .zero)
        let label = NSTextField(wrappingLabelWithString: text)
        label.font = Theme.font(12)
        label.textColor = Theme.color("faint")
        label.alignment = .center
        label.translatesAutoresizingMaskIntoConstraints = false
        addSubview(label)
        NSLayoutConstraint.activate([
            label.leadingAnchor.constraint(equalTo: leadingAnchor),
            label.trailingAnchor.constraint(equalTo: trailingAnchor),
            label.topAnchor.constraint(equalTo: topAnchor, constant: 14),
            label.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -14),
        ])
    }

    required init?(coder: NSCoder) { fatalError() }
}

/// 文本段落，自动换行并按宽度算高度。
func paragraph(_ text: String, size: CGFloat = 12, color: NSColor? = nil) -> NSTextField {
    // 不用 wrappingLabelWithString：它内部改用 attributed string 绘制，
    // 半透明颜色在深色玻璃卡上会渲染成近乎全黑。单行 label + 显式换行
    // 更可控。
    let label = NSTextField(labelWithString: text)
    label.font = Theme.font(size)
    label.textColor = Theme.resolved(color ?? Theme.color("muted"))
    label.maximumNumberOfLines = 0
    label.lineBreakMode = .byWordWrapping
    label.preferredMaxLayoutWidth = 900
    return label
}

func heading(_ text: String, size: CGFloat = 15, weight: NSFont.Weight = .semibold) -> NSTextField {
    let label = NSTextField(labelWithString: text)
    label.font = Theme.font(size, weight)
    label.textColor = Theme.resolved(Theme.color("ink"))
    return label
}

final class ActionButton: NSButton {
    enum Kind { case primary, normal, danger }
    private let kind: Kind

    init(_ title: String, kind: Kind = .normal, target: AnyObject? = nil, action: Selector? = nil) {
        self.kind = kind
        super.init(frame: .zero)
        self.title = title
        self.target = target
        self.action = action
        bezelStyle = .rounded
        font = Theme.font(12, .medium)
        controlSize = .regular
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
}

/// 竖向滚动容器。
///
/// AppKit 的 NSScrollView 不会替 documentView 算高度：如果把 stack 的
/// top/bottom 都约束到 clip，clip 会被压成视口高度，里面的文字就会被
/// 挤成 2px。这里改成手动量高——先按宽度排一遍，再拿 fittingSize 设置
/// documentView 的高度，内容多长就多长。
class ScrollPane: NSView {
    let scroll = NSScrollView()
    let stack = FillStack()
    private let clip = FlippedView()
    private var insets: NSEdgeInsets

    /// showScroller=false 时滚动条完全隐藏（仍然可以滚）。侧栏用这个，
    /// 避免那条深色竖条破坏侧栏的整块玻璃质感。
    init(
        spacing: CGFloat = 14,
        insets: NSEdgeInsets = NSEdgeInsets(top: 4, left: 0, bottom: 40, right: 0),
        showScroller: Bool = true
    ) {
        self.insets = insets
        super.init(frame: .zero)
        scroll.hasVerticalScroller = showScroller
        scroll.drawsBackground = false
        // 正文常显滚动条（贴边的那条）；侧栏不建滚动条。
        scroll.autohidesScrollers = !showScroller
        scroll.scrollerStyle = .overlay
        scroll.verticalScrollElasticity = .automatic
        scroll.translatesAutoresizingMaskIntoConstraints = false

        stack.orientation = .vertical
        stack.alignment = .width
        stack.distribution = .fill
        stack.spacing = spacing
        stack.insetLeft = insets.left
        stack.insetRight = insets.right
        stack.edgeInsets = insets
        // NSScrollView 的 documentView 由 AppKit 按 frame 管理，不能靠
        // Auto Layout 撑高；这里保留手动布局，在 layout() 里量内容高度。
        stack.translatesAutoresizingMaskIntoConstraints = true
        clip.addSubview(stack)
        scroll.documentView = clip

        addSubview(scroll)
        NSLayoutConstraint.activate([
            scroll.leadingAnchor.constraint(equalTo: leadingAnchor),
            scroll.trailingAnchor.constraint(equalTo: trailingAnchor),
            scroll.topAnchor.constraint(equalTo: topAnchor),
            scroll.bottomAnchor.constraint(equalTo: bottomAnchor),
        ])
    }

    required init?(coder: NSCoder) { fatalError() }

    override func layout() {
        super.layout()
        syncLayout()
    }

    /// 替换整页内容。调用方在主线程。
    func set(_ views: [NSView]) {
        stack.arrangedSubviews.forEach { $0.removeFromSuperview() }
        for view in views { add(view) }
        relocateToTop()
    }

    func add(_ view: NSView) {
        view.translatesAutoresizingMaskIntoConstraints = false
        stack.addArrangedSubview(view)
    }

    func relocateToTop() {
        scroll.contentView.scroll(to: .zero)
        scroll.reflectScrolledClipView(scroll.contentView)
    }

    /// 宽度跟视口一致，高度取内容的 fittingSize。
    private func syncLayout() {
        let width = max(scroll.contentSize.width, 1)
        guard width > 1 else { return }
        stack.frame = NSRect(x: 0, y: 0, width: width, height: 1)
        stack.layoutSubtreeIfNeeded()
        var height = stack.fittingSize.height
        if height < 1 { height = 1 }
        stack.frame = NSRect(x: 0, y: 0, width: width, height: height)
        stack.layoutSubtreeIfNeeded()
        height = max(stack.fittingSize.height, height)
        clip.frame = NSRect(x: 0, y: 0, width: width, height: height)
        clip.needsLayout = true
        clip.layoutSubtreeIfNeeded()
    }
}

final class ScrollColumn: ScrollPane {
    /// 正文内容右侧留 34pt（滚动条 16 + 12 间隙 + 6 呼吸），
    /// 滚动条贴窗口右缘时不压卡片圆角。
    init() {
        super.init(
            insets: NSEdgeInsets(top: 4, left: 0, bottom: 40, right: 34),
            showScroller: true
        )
    }
    required init?(coder: NSCoder) { fatalError() }
}

final class FlippedView: NSView {
    override var isFlipped: Bool { true }
}

/// 加载占位条。用静态色块，不参与动画，避免滚动时反复重绘。
final class SkeletonBar: NSView {
    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        layer?.cornerRadius = 5
        layer?.backgroundColor = Theme.color("lineStrong").cgColor
    }
    required init?(coder: NSCoder) { fatalError() }
}
