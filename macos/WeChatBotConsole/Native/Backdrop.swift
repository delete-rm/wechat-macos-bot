// 极简现代背景画布：全 GPU 图层合成（CALayer + CAGradientLayer），零 CPU 重绘开销。

import AppKit
import QuartzCore

final class BackdropView: NSView {
    private let glowLayer = CAGradientLayer()

    override var isFlipped: Bool { true }

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        layerContentsRedrawPolicy = .onSetNeedsDisplay
        glowLayer.type = .radial
        glowLayer.startPoint = CGPoint(x: 0.5, y: 0.5)
        glowLayer.endPoint = CGPoint(x: 1.0, y: 1.0)
        glowLayer.locations = [0.0, 1.0]
        // 禁用隐式动画，窗口缩放零拖影
        glowLayer.actions = [
            "position": NSNull(),
            "bounds": NSNull(),
            "frame": NSNull(),
            "colors": NSNull(),
        ]
        layer?.addSublayer(glowLayer)
        applyColors()
    }

    required init?(coder: NSCoder) { fatalError() }

    override func layout() {
        super.layout()
        let radius = max(bounds.width * 0.45, 360)
        glowLayer.frame = CGRect(
            x: bounds.maxX - 180 - radius,
            y: 120 - radius,
            width: radius * 2,
            height: radius * 2
        )
    }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        applyColors()
    }

    private func applyColors() {
        let dark = effectiveAppearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        layer?.backgroundColor = Theme.resolved(Theme.color("bg")).cgColor
        let glow = (dark ? Theme.green : Theme.greenDeep).withAlphaComponent(dark ? 0.055 : 0.045)
        glowLayer.colors = [glow.cgColor, glow.withAlphaComponent(0).cgColor]
    }
}
