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
    private let divider = NSView()

    init(title: String, caption: String = "") {
        super.init(frame: .zero)
        wantsLayer = true
        layer?.cornerRadius = 14
        layer?.borderWidth = 1

        titleLabel.stringValue = title
        titleLabel.font = Theme.font(13.5, .semibold)
        titleLabel.textColor = Theme.color("ink")
        captionLabel.stringValue = caption
        captionLabel.font = Theme.font(11, .medium)
        captionLabel.textColor = Theme.color("faint")
        captionLabel.alignment = .right

        let spacer = NSView()
        spacer.setContentHuggingPriority(.defaultLow, for: .horizontal)
        headerRow.addArrangedSubview(titleLabel)
        headerRow.addArrangedSubview(spacer)
        headerRow.addArrangedSubview(captionLabel)
        headerRow.orientation = .horizontal
        headerRow.alignment = .centerY
        headerRow.distribution = .fill
        headerRow.translatesAutoresizingMaskIntoConstraints = false

        content.orientation = .vertical
        content.alignment = .width
        content.spacing = 12
        content.translatesAutoresizingMaskIntoConstraints = false

        divider.wantsLayer = true
        divider.translatesAutoresizingMaskIntoConstraints = false

        addSubview(headerRow)
        addSubview(divider)
        addSubview(content)
        NSLayoutConstraint.activate([
            headerRow.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 18),
            headerRow.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -18),
            headerRow.topAnchor.constraint(equalTo: topAnchor, constant: 13),

            divider.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 18),
            divider.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -18),
            divider.topAnchor.constraint(equalTo: headerRow.bottomAnchor, constant: 11),
            divider.heightAnchor.constraint(equalToConstant: 1),

            content.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 18),
            content.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -18),
            content.topAnchor.constraint(equalTo: divider.bottomAnchor, constant: 14),
            content.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -16),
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
        let dark = effectiveAppearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        layer?.backgroundColor = Theme.resolved(Theme.color("panel")).cgColor
        layer?.borderColor = Theme.resolved(Theme.color("lineStrong")).cgColor
        layer?.shadowColor = NSColor.black.cgColor
        layer?.shadowOpacity = dark ? 0.22 : 0.055
        layer?.shadowRadius = dark ? 14 : 10
        layer?.shadowOffset = NSSize(width: 0, height: -3)
        divider.layer?.backgroundColor = Theme.resolved(Theme.color("line")).cgColor
        titleLabel.textColor = Theme.resolved(Theme.color("ink"))
        captionLabel.textColor = Theme.resolved(Theme.color("faint"))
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

class ActionButton: NSButton {
    enum Kind { case primary, normal, danger }
    private var kind: Kind
    private var hovered = false

    func setKind(_ next: Kind) {
        kind = next
        invalidateIntrinsicContentSize()
        applyStyle(animated: true)
    }
    private var pressed = false
    private var hoverArea: NSTrackingArea?
    /// 直接绑定在按钮实例上的点击回调，绝不依赖全局 tag 池，彻底消灭死按钮。
    var onTap: (() -> Void)?

    override var title: String {
        didSet {
            invalidateIntrinsicContentSize()
            applyStyle()
        }
    }

    override var controlSize: NSControl.ControlSize {
        didSet {
            invalidateIntrinsicContentSize()
            applyStyle()
        }
    }

    override var isEnabled: Bool {
        didSet { applyStyle() }
    }

    init(
        _ title: String,
        kind: Kind = .normal,
        target: AnyObject? = nil,
        action: Selector? = nil,
        onTap: (() -> Void)? = nil
    ) {
        self.kind = kind
        self.onTap = onTap
        super.init(frame: .zero)
        isBordered = false
        focusRingType = .none
        wantsLayer = true
        setButtonType(.momentaryPushIn)
        self.title = title
        self.target = target
        self.action = action
        controlSize = .regular
        layer?.masksToBounds = false
        setContentHuggingPriority(.required, for: .horizontal)
        setContentCompressionResistancePriority(.required, for: .horizontal)
        applyStyle()
    }

    required init?(coder: NSCoder) { fatalError() }

    private var metrics: (height: CGFloat, padX: CGFloat, fontSize: CGFloat, radius: CGFloat) {
        switch controlSize {
        case .mini:
            return (24, 10, 11, 7)
        case .small:
            return (28, 12, 11.5, 8)
        default:
            return (32, 15, 12.5, 9)
        }
    }

    override var intrinsicContentSize: NSSize {
        let m = metrics
        let f = Theme.font(m.fontSize, kind == .primary ? .semibold : .medium)
        let textWidth = (title as NSString).size(withAttributes: [.font: f]).width
        return NSSize(width: ceil(textWidth + m.padX * 2), height: m.height)
    }

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        if let hoverArea { removeTrackingArea(hoverArea) }
        let area = NSTrackingArea(
            rect: bounds,
            options: [.mouseEnteredAndExited, .activeAlways, .inVisibleRect],
            owner: self,
            userInfo: nil
        )
        addTrackingArea(area)
        hoverArea = area
    }

    override func resetCursorRects() {
        super.resetCursorRects()
        if isEnabled {
            addCursorRect(bounds, cursor: .pointingHand)
        }
    }

    override func mouseEntered(with event: NSEvent) {
        hovered = true
        applyStyle(animated: true)
    }

    override func mouseExited(with event: NSEvent) {
        hovered = false
        if !pressed {
            applyStyle(animated: true)
        }
    }

    /// 自主追踪按压与松手：不走 NSCell 的旧式 bezel 追踪循环，避免 attributedTitle
    /// 刷新导致吞点击；在 NSScrollView 内触控板轻点也 100% 触发。
    override func mouseDown(with event: NSEvent) {
        guard isEnabled else { return }
        pressed = true
        applyStyle(animated: false)

        var inside = true
        let hitBounds = bounds.insetBy(dx: -8, dy: -8)
        if let win = window {
            while let next = win.nextEvent(
                matching: [.leftMouseDragged, .leftMouseUp],
                until: .distantFuture,
                inMode: .eventTracking,
                dequeue: true
            ) {
                let loc = convert(next.locationInWindow, from: nil)
                inside = hitBounds.contains(loc)
                if next.type == .leftMouseUp {
                    break
                }
                if pressed != inside {
                    pressed = inside
                    applyStyle(animated: false)
                }
            }
        }

        pressed = false
        applyStyle(animated: true)
        if inside {
            fireAction()
        }
    }

    override func performClick(_ sender: Any?) {
        guard isEnabled else { return }
        fireAction()
    }

    private func fireAction() {
        if let onTap {
            onTap()
            return
        }
        if let action {
            sendAction(action, to: target)
        }
    }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        applyStyle()
    }

    private func isDarkAppearance() -> Bool {
        effectiveAppearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
    }

    private func applyStyle(animated: Bool = false) {
        let m = metrics
        let dark = isDarkAppearance()
        let textFont = Theme.font(m.fontSize, kind == .primary ? .semibold : .medium)
        font = textFont

        let bg: NSColor
        let border: NSColor
        let fg: NSColor
        var shadowOpacity: Float = 0
        var shadowColor: CGColor = NSColor.clear.cgColor

        switch kind {
        case .primary:
            if pressed {
                bg = dark
                    ? NSColor(srgbRed: 0.05, green: 0.56, blue: 0.30, alpha: 1)
                    : NSColor(srgbRed: 0.04, green: 0.50, blue: 0.26, alpha: 1)
            } else if hovered {
                bg = dark
                    ? NSColor(srgbRed: 0.11, green: 0.76, blue: 0.42, alpha: 1)
                    : NSColor(srgbRed: 0.07, green: 0.68, blue: 0.36, alpha: 1)
                shadowOpacity = dark ? 0.32 : 0.18
                shadowColor = Theme.greenDeep.cgColor
            } else {
                bg = dark
                    ? NSColor(srgbRed: 0.08, green: 0.68, blue: 0.37, alpha: 1)
                    : NSColor(srgbRed: 0.05, green: 0.60, blue: 0.32, alpha: 1)
                shadowOpacity = dark ? 0.18 : 0.10
                shadowColor = Theme.greenDeep.cgColor
            }
            border = NSColor(white: 1, alpha: hovered ? 0.26 : 0.16)
            fg = .white

        case .danger:
            let bad = Theme.resolved(Theme.color("bad"))
            if pressed {
                bg = bad.withAlphaComponent(0.28)
            } else if hovered {
                bg = bad.withAlphaComponent(0.18)
            } else {
                bg = bad.withAlphaComponent(0.10)
            }
            border = bad.withAlphaComponent(hovered ? 0.44 : 0.24)
            fg = bad

        case .normal:
            if dark {
                if pressed {
                    bg = NSColor(white: 1, alpha: 0.04)
                } else if hovered {
                    bg = NSColor(white: 1, alpha: 0.115)
                } else {
                    bg = NSColor(white: 1, alpha: 0.06)
                }
                border = NSColor(white: 1, alpha: hovered ? 0.22 : 0.11)
            } else {
                if pressed {
                    bg = NSColor(white: 0.91, alpha: 1)
                } else if hovered {
                    bg = NSColor(white: 1, alpha: 1)
                } else {
                    bg = NSColor(white: 0.99, alpha: 0.95)
                }
                border = NSColor(white: 0, alpha: hovered ? 0.18 : 0.11)
                shadowOpacity = 0.04
                shadowColor = NSColor.black.cgColor
            }
            fg = Theme.resolved(Theme.color("ink"))
        }

        let para = NSMutableParagraphStyle()
        para.alignment = .center
        para.lineBreakMode = .byTruncatingTail
        attributedTitle = NSAttributedString(
            string: title,
            attributes: [
                .font: textFont,
                .foregroundColor: isEnabled ? fg : fg.withAlphaComponent(0.45),
                .paragraphStyle: para,
            ]
        )

        let applyLayer = {
            self.layer?.cornerRadius = m.radius
            self.layer?.borderWidth = 1
            self.layer?.backgroundColor = bg.cgColor
            self.layer?.borderColor = border.cgColor
            self.layer?.shadowColor = shadowColor
            self.layer?.shadowOpacity = self.isEnabled ? shadowOpacity : 0
            self.layer?.shadowRadius = 6
            self.layer?.shadowOffset = NSSize(width: 0, height: -2)
            self.alphaValue = self.isEnabled ? 1.0 : 0.55
        }
        if animated {
            CATransaction.begin()
            CATransaction.setAnimationDuration(0.11)
            applyLayer()
            CATransaction.commit()
        } else {
            applyLayer()
        }
    }
}

/// 顶部/底部悬浮提示条（永远在最顶层 Z-order，不会被页面遮挡）。
final class ToastBanner: NSView {
    private let dot = Dot(color: Theme.color("ok"), size: 7)
    private let label = NSTextField(labelWithString: "")

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        layer?.cornerRadius = 11
        layer?.borderWidth = 1
        isHidden = true

        label.font = Theme.font(12, .medium)
        label.lineBreakMode = .byTruncatingTail
        label.maximumNumberOfLines = 2
        label.preferredMaxLayoutWidth = 420

        let row = NSStackView(views: [dot, label])
        row.orientation = .horizontal
        row.alignment = .centerY
        row.spacing = 8
        row.translatesAutoresizingMaskIntoConstraints = false
        addSubview(row)
        NSLayoutConstraint.activate([
            row.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 14),
            row.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -14),
            row.topAnchor.constraint(equalTo: topAnchor, constant: 9),
            row.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -9),
        ])
    }

    required init?(coder: NSCoder) { fatalError() }

    func show(_ text: String, ok: Bool) {
        let dark = effectiveAppearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        let accent = Theme.resolved(ok ? Theme.color("ok") : Theme.color("bad"))
        dot.setColor(accent)
        label.stringValue = text
        label.textColor = Theme.resolved(Theme.color("ink"))
        layer?.backgroundColor = (dark
            ? NSColor(srgbRed: 0.12, green: 0.14, blue: 0.17, alpha: 0.96)
            : NSColor(white: 1, alpha: 0.98)
        ).cgColor
        layer?.borderColor = accent.withAlphaComponent(0.45).cgColor
        layer?.shadowColor = NSColor.black.cgColor
        layer?.shadowOpacity = dark ? 0.45 : 0.16
        layer?.shadowRadius = 16
        layer?.shadowOffset = NSSize(width: 0, height: -4)
        alphaValue = 1
        isHidden = false
    }
}

/// 极简线性进度条（用于新手引导步骤进度）。
final class LinearProgressBar: NSView {
    private let fillView = NSView()
    private var widthConstraint: NSLayoutConstraint?
    private let ratio: CGFloat

    init(progress: Double) {
        self.ratio = CGFloat(max(0, min(1, progress)))
        super.init(frame: .zero)
        wantsLayer = true
        layer?.cornerRadius = 3
        layer?.masksToBounds = true
        translatesAutoresizingMaskIntoConstraints = false
        heightAnchor.constraint(equalToConstant: 6).isActive = true

        fillView.wantsLayer = true
        fillView.layer?.cornerRadius = 3
        fillView.translatesAutoresizingMaskIntoConstraints = false
        addSubview(fillView)
        let w = fillView.widthAnchor.constraint(equalTo: widthAnchor, multiplier: max(0.02, ratio))
        widthConstraint = w
        NSLayoutConstraint.activate([
            fillView.leadingAnchor.constraint(equalTo: leadingAnchor),
            fillView.topAnchor.constraint(equalTo: topAnchor),
            fillView.bottomAnchor.constraint(equalTo: bottomAnchor),
            w,
        ])
        applyColors()
    }

    required init?(coder: NSCoder) { fatalError() }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        applyColors()
    }

    private func applyColors() {
        let dark = effectiveAppearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        layer?.backgroundColor = (dark ? NSColor(white: 1, alpha: 0.08) : NSColor(white: 0, alpha: 0.08)).cgColor
        fillView.layer?.backgroundColor = Theme.resolved(Theme.green).cgColor
    }
}

/// 现代毛玻璃分段标签条（替代生硬的系统灰底 NSSegmentedControl）。
final class SegmentedTabBar: NSView {
    private let labels: [String]
    private var buttons: [SegmentedTabButton] = []
    private let row = NSStackView()
    var onSelect: ((Int) -> Void)?
    private(set) var selectedSegment: Int = 0

    init(labels: [String], selected: Int = 0) {
        self.labels = labels
        self.selectedSegment = max(0, min(labels.count - 1, selected))
        super.init(frame: .zero)
        wantsLayer = true
        layer?.cornerRadius = 10
        layer?.borderWidth = 1

        row.orientation = .horizontal
        row.alignment = .centerY
        row.spacing = 3
        row.translatesAutoresizingMaskIntoConstraints = false
        addSubview(row)
        NSLayoutConstraint.activate([
            row.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 3),
            row.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -3),
            row.topAnchor.constraint(equalTo: topAnchor, constant: 3),
            row.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -3),
        ])

        for (idx, text) in labels.enumerated() {
            let btn = SegmentedTabButton(title: text, index: idx) { [weak self] picked in
                self?.select(picked, notify: true)
            }
            buttons.append(btn)
            row.addArrangedSubview(btn)
        }
        setContentHuggingPriority(.required, for: .horizontal)
        applyChrome()
        select(self.selectedSegment, notify: false)
    }

    required init?(coder: NSCoder) { fatalError() }

    func select(_ index: Int, notify: Bool = false) {
        guard !buttons.isEmpty else { return }
        let clamped = max(0, min(buttons.count - 1, index))
        selectedSegment = clamped
        for (i, btn) in buttons.enumerated() {
            btn.setActive(i == clamped)
        }
        if notify {
            onSelect?(clamped)
        }
    }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        applyChrome()
        for (i, btn) in buttons.enumerated() {
            btn.setActive(i == selectedSegment)
        }
    }

    private func applyChrome() {
        let dark = effectiveAppearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        layer?.backgroundColor = (dark ? NSColor(white: 1, alpha: 0.045) : NSColor(white: 0, alpha: 0.05)).cgColor
        layer?.borderColor = Theme.resolved(Theme.color("line")).cgColor
    }
}

private final class SegmentedTabButton: NSButton {
    private let index: Int
    private let onTap: (Int) -> Void
    private var active = false
    private var hovered = false
    private var hoverArea: NSTrackingArea?

    init(title: String, index: Int, onTap: @escaping (Int) -> Void) {
        self.index = index
        self.onTap = onTap
        super.init(frame: .zero)
        isBordered = false
        focusRingType = .none
        wantsLayer = true
        self.title = title
        target = self
        action = #selector(tapped)
        setContentHuggingPriority(.required, for: .horizontal)
        setContentCompressionResistancePriority(.required, for: .horizontal)
        layer?.cornerRadius = 7.5
        applyStyle()
    }

    required init?(coder: NSCoder) { fatalError() }

    override var intrinsicContentSize: NSSize {
        let f = Theme.font(11.5, active ? .semibold : .medium)
        let w = (title as NSString).size(withAttributes: [.font: f]).width
        return NSSize(width: ceil(w + 22), height: 26)
    }

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        if let hoverArea { removeTrackingArea(hoverArea) }
        let area = NSTrackingArea(
            rect: bounds,
            options: [.mouseEnteredAndExited, .activeInKeyWindow, .inVisibleRect],
            owner: self,
            userInfo: nil
        )
        addTrackingArea(area)
        hoverArea = area
    }

    override func resetCursorRects() {
        super.resetCursorRects()
        addCursorRect(bounds, cursor: .pointingHand)
    }

    override func mouseEntered(with event: NSEvent) {
        hovered = true
        applyStyle()
    }

    override func mouseExited(with event: NSEvent) {
        hovered = false
        applyStyle()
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
        if inside {
            onTap(index)
        }
    }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        applyStyle()
    }

    func setActive(_ flag: Bool) {
        active = flag
        invalidateIntrinsicContentSize()
        applyStyle()
    }

    @objc private func tapped() {
        onTap(index)
    }

    private func applyStyle() {
        let dark = effectiveAppearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        let f = Theme.font(11.5, active ? .semibold : .medium)
        let fg: NSColor
        let bg: NSColor
        let border: NSColor

        if active {
            fg = dark ? Theme.resolved(Theme.green) : Theme.resolved(Theme.greenDeep)
            bg = dark
                ? Theme.greenDeep.withAlphaComponent(0.20)
                : NSColor(white: 1, alpha: 0.96)
            border = dark
                ? Theme.green.withAlphaComponent(0.34)
                : Theme.greenDeep.withAlphaComponent(0.28)
        } else {
            fg = Theme.resolved(hovered ? Theme.color("ink") : Theme.color("muted"))
            bg = hovered
                ? (dark ? NSColor(white: 1, alpha: 0.06) : NSColor(white: 0, alpha: 0.05))
                : .clear
            border = .clear
        }

        let para = NSMutableParagraphStyle()
        para.alignment = .center
        attributedTitle = NSAttributedString(
            string: title,
            attributes: [.font: f, .foregroundColor: fg, .paragraphStyle: para]
        )
        layer?.backgroundColor = bg.cgColor
        layer?.borderWidth = active ? 1 : 0
        layer?.borderColor = border.cgColor
    }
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
