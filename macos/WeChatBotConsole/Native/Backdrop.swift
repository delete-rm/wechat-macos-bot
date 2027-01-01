// 背景：纯黑底 + 右下角绿色线稿（双气泡 / 轨道 / 波形 / 点阵）。

import AppKit

final class BackdropView: NSView {
    override var isFlipped: Bool { true }

    override func draw(_ dirtyRect: NSRect) {
        let dark = effectiveAppearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        (dark ? NSColor.black : Theme.color("bg")).setFill()
        bounds.fill()

        let art = dark ? Theme.green : Theme.greenDeep
        let alpha: CGFloat = dark ? 0.5 : 0.24
        drawArt(in: bounds, color: art, alpha: alpha)
    }

    private func drawArt(in rect: NSRect, color: NSColor, alpha: CGFloat) {
        let size = min(rect.width * 0.52, 520)
        let originX = rect.maxX - size - 40
        let originY = rect.maxY - size - 20
        let box = NSRect(x: originX, y: originY, width: size, height: size)
        guard box.minX < rect.maxX else { return }

        NSGraphicsContext.saveGraphicsState()
        let scale = size / 960
        let paint = color.withAlphaComponent(alpha)

        // 轨道环
        paint.withAlphaComponent(alpha * 0.22).setStroke()
        let outer = NSBezierPath(ovalIn: box.insetBy(dx: size * 0.06, dy: size * 0.06))
        outer.lineWidth = 1
        let dash: [CGFloat] = [2, 12]
        outer.setLineDash(dash, count: 2, phase: 0)
        outer.stroke()

        // 主气泡
        let bubble = NSRect(
            x: box.minX + 190 * scale,
            y: box.minY + 150 * scale,
            width: 360 * scale,
            height: 220 * scale
        )
        paint.withAlphaComponent(alpha * 0.75).setStroke()
        let bubblePath = NSBezierPath(roundedRect: bubble, xRadius: 54 * scale, yRadius: 54 * scale)
        bubblePath.lineWidth = max(1.2, 2.6 * scale)
        bubblePath.stroke()

        // 气泡尾巴
        let tail = NSBezierPath()
        tail.move(to: NSPoint(x: bubble.minX + 96 * scale, y: bubble.maxY))
        tail.line(to: NSPoint(x: bubble.minX + 80 * scale, y: bubble.maxY + 46 * scale))
        tail.line(to: NSPoint(x: bubble.minX + 148 * scale, y: bubble.maxY))
        tail.lineWidth = max(1.2, 2.4 * scale)
        tail.stroke()

        // 省略号
        paint.withAlphaComponent(alpha * 0.8).setFill()
        for index in 0..<3 {
            let dot = NSRect(
                x: bubble.minX + (78 + CGFloat(index) * 58) * scale,
                y: bubble.midY - 6 * scale,
                width: 12 * scale,
                height: 12 * scale
            )
            NSBezierPath(ovalIn: dot).fill()
        }

        // 回复气泡
        let reply = NSRect(
            x: box.minX + 480 * scale,
            y: box.minY + 400 * scale,
            width: 280 * scale,
            height: 170 * scale
        )
        paint.withAlphaComponent(alpha * 0.5).setStroke()
        let replyPath = NSBezierPath(roundedRect: reply, xRadius: 46 * scale, yRadius: 46 * scale)
        replyPath.lineWidth = max(1, 2.2 * scale)
        replyPath.stroke()
        for index in 0..<2 {
            let dot = NSRect(
                x: reply.minX + (48 + CGFloat(index) * 52) * scale,
                y: reply.midY - 5 * scale,
                width: 10 * scale,
                height: 10 * scale
            )
            paint.withAlphaComponent(alpha * 0.55).setFill()
            NSBezierPath(ovalIn: dot).fill()
        }

        // 波形
        let wave = NSBezierPath()
        let heights: [CGFloat] = [16, 34, 18, 62, 30, 44, 20, 52]
        for (index, height) in heights.enumerated() {
            let x = box.minX + (70 + CGFloat(index) * 20) * scale
            let baseY = box.minY + 560 * scale
            wave.move(to: NSPoint(x: x, y: baseY))
            wave.line(to: NSPoint(x: x, y: baseY - height * scale))
        }
        paint.withAlphaComponent(alpha * 0.42).setStroke()
        wave.lineWidth = max(1, 2 * scale)
        wave.stroke()

        // 点阵
        paint.withAlphaComponent(alpha * 0.3).setFill()
        for row in 0..<4 {
            for column in 0..<4 {
                let dot = NSRect(
                    x: box.minX + (60 + CGFloat(column) * 18) * scale,
                    y: box.minY + (150 + CGFloat(row) * 18) * scale,
                    width: 3 * scale,
                    height: 3 * scale
                )
                NSBezierPath(ovalIn: dot).fill()
            }
        }

        // 星芒
        let star = NSBezierPath()
        let center = NSPoint(x: box.minX + 850 * scale, y: box.minY + 190 * scale)
        star.move(to: NSPoint(x: center.x, y: center.y - 22 * scale))
        star.line(to: NSPoint(x: center.x + 6 * scale, y: center.y - 6 * scale))
        star.line(to: NSPoint(x: center.x + 22 * scale, y: center.y))
        star.line(to: NSPoint(x: center.x + 6 * scale, y: center.y + 6 * scale))
        star.line(to: NSPoint(x: center.x, y: center.y + 22 * scale))
        star.line(to: NSPoint(x: center.x - 6 * scale, y: center.y + 6 * scale))
        star.line(to: NSPoint(x: center.x - 22 * scale, y: center.y))
        star.line(to: NSPoint(x: center.x - 6 * scale, y: center.y - 6 * scale))
        star.close()
        paint.withAlphaComponent(alpha * 0.45).setFill()
        star.fill()

        NSGraphicsContext.restoreGraphicsState()
    }
}
