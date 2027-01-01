// 原生主题令牌：和 web 控制台同一套配色，深色是纯黑底 + 微信绿。

import AppKit

enum Theme {
    static let green = NSColor(srgbRed: 0.18, green: 0.91, blue: 0.47, alpha: 1)
    static let greenDeep = NSColor(srgbRed: 0.03, green: 0.76, blue: 0.38, alpha: 1)

    static func color(_ name: String) -> NSColor {
        NSColor(name: nil) { appearance in
            let dark = appearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
            switch name {
            case "bg":
                return dark ? .black : NSColor(srgbRed: 0.914, green: 0.933, blue: 0.914, alpha: 1)
            case "panel":
                return dark
                    ? NSColor(srgbRed: 0.086, green: 0.106, blue: 0.09, alpha: 0.92)
                    : NSColor(srgbRed: 0.972, green: 0.984, blue: 0.972, alpha: 0.94)
            case "panelSolid":
                return dark
                    ? NSColor(srgbRed: 0.078, green: 0.098, blue: 0.086, alpha: 1)
                    : NSColor(srgbRed: 0.973, green: 0.984, blue: 0.976, alpha: 1)
            case "ink":
                return dark
                    ? NSColor(srgbRed: 0.94, green: 0.96, blue: 0.945, alpha: 1)
                    : NSColor(srgbRed: 0.067, green: 0.09, blue: 0.078, alpha: 1)
            case "muted":
                return dark
                    ? NSColor(srgbRed: 0.86, green: 0.9, blue: 0.87, alpha: 0.88)
                    : NSColor(srgbRed: 0.18, green: 0.24, blue: 0.21, alpha: 0.9)
            case "faint":
                return dark
                    ? NSColor(srgbRed: 0.82, green: 0.87, blue: 0.84, alpha: 0.6)
                    : NSColor(srgbRed: 0.25, green: 0.32, blue: 0.29, alpha: 0.62)
            case "line":
                return dark
                    ? NSColor(white: 1, alpha: 0.09)
                    : NSColor(white: 0, alpha: 0.09)
            case "lineStrong":
                return dark
                    ? NSColor(white: 1, alpha: 0.14)
                    : NSColor(white: 1, alpha: 0.7)
            case "navItemHover":
                return dark ? NSColor(white: 1, alpha: 0.06) : NSColor(white: 0, alpha: 0.05)
            case "ok":
                return dark
                    ? NSColor(srgbRed: 0.31, green: 0.89, blue: 0.6, alpha: 1)
                    : NSColor(srgbRed: 0.03, green: 0.53, blue: 0.29, alpha: 1)
            case "warn":
                return dark
                    ? NSColor(srgbRed: 0.94, green: 0.7, blue: 0.16, alpha: 1)
                    : NSColor(srgbRed: 0.66, green: 0.39, blue: 0.07, alpha: 1)
            case "bad":
                return dark
                    ? NSColor(srgbRed: 1, green: 0.48, blue: 0.42, alpha: 1)
                    : NSColor(srgbRed: 0.75, green: 0.22, blue: 0.17, alpha: 1)
            default:
                return .labelColor
            }
        }
    }

    static func font(_ size: CGFloat, _ weight: NSFont.Weight = .regular) -> NSFont {
        NSFont.systemFont(ofSize: size, weight: weight)
    }

    /// 当前外观下解析成静态颜色。
    /// 动态 NSColor 直接赋给 layer 或绘制时，遇到透明度会在部分
    /// 上下文里退化成近黑；先解析一次就能稳定显示。
    static func resolved(_ color: NSColor) -> NSColor {
        guard let appearance = NSApp?.effectiveAppearance else {
            return color.usingColorSpace(.sRGB) ?? color
        }
        var result = color
        appearance.performAsCurrentDrawingAppearance {
            result = color.usingColorSpace(.sRGB) ?? color
        }
        return result
    }

    static func roundedFont(_ size: CGFloat, _ weight: NSFont.Weight = .regular) -> NSFont {
        if let descriptor = NSFont.systemFont(ofSize: size, weight: weight)
            .fontDescriptor.withDesign(.rounded) {
            return NSFont(descriptor: descriptor, size: size) ?? .systemFont(ofSize: size, weight: weight)
        }
        return .systemFont(ofSize: size, weight: weight)
    }
}
