// 原生主题令牌：macOS Carbon & Emerald Pro 设计系统（深碳灰 + 质感祖母绿 / 纯净浅灰白）。

import AppKit

enum Theme {
    // 平衡的高级祖母绿，不再刺眼荧光
    static let green = NSColor(srgbRed: 0.13, green: 0.78, blue: 0.45, alpha: 1)
    static let greenDeep = NSColor(srgbRed: 0.06, green: 0.65, blue: 0.36, alpha: 1)

    static func color(_ name: String) -> NSColor {
        NSColor(name: nil) { appearance in
            let dark = appearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
            switch name {
            case "bg":
                return dark
                    ? NSColor(srgbRed: 0.055, green: 0.063, blue: 0.075, alpha: 1)
                    : NSColor(srgbRed: 0.953, green: 0.957, blue: 0.965, alpha: 1)
            case "sidebar":
                return dark
                    ? NSColor(srgbRed: 0.078, green: 0.088, blue: 0.104, alpha: 0.96)
                    : NSColor(srgbRed: 0.980, green: 0.982, blue: 0.988, alpha: 0.96)
            case "panel":
                return dark
                    ? NSColor(srgbRed: 0.094, green: 0.106, blue: 0.125, alpha: 0.96)
                    : NSColor(srgbRed: 1.0, green: 1.0, blue: 1.0, alpha: 0.96)
            case "panelSolid":
                return dark
                    ? NSColor(srgbRed: 0.118, green: 0.133, blue: 0.157, alpha: 1)
                    : NSColor(srgbRed: 0.968, green: 0.972, blue: 0.980, alpha: 1)
            case "ink":
                return dark
                    ? NSColor(srgbRed: 0.953, green: 0.961, blue: 0.973, alpha: 1)
                    : NSColor(srgbRed: 0.094, green: 0.110, blue: 0.133, alpha: 1)
            case "muted":
                return dark
                    ? NSColor(srgbRed: 0.659, green: 0.702, blue: 0.761, alpha: 1)
                    : NSColor(srgbRed: 0.322, green: 0.369, blue: 0.431, alpha: 1)
            case "faint":
                return dark
                    ? NSColor(srgbRed: 0.471, green: 0.518, blue: 0.588, alpha: 1)
                    : NSColor(srgbRed: 0.486, green: 0.533, blue: 0.600, alpha: 1)
            case "line":
                return dark
                    ? NSColor(white: 1, alpha: 0.07)
                    : NSColor(white: 0, alpha: 0.07)
            case "lineStrong":
                return dark
                    ? NSColor(white: 1, alpha: 0.11)
                    : NSColor(white: 0, alpha: 0.10)
            case "navItemHover":
                return dark
                    ? NSColor(white: 1, alpha: 0.055)
                    : NSColor(white: 0, alpha: 0.045)
            case "ok":
                return dark
                    ? NSColor(srgbRed: 0.22, green: 0.83, blue: 0.52, alpha: 1)
                    : NSColor(srgbRed: 0.06, green: 0.56, blue: 0.31, alpha: 1)
            case "warn":
                return dark
                    ? NSColor(srgbRed: 0.96, green: 0.73, blue: 0.22, alpha: 1)
                    : NSColor(srgbRed: 0.72, green: 0.45, blue: 0.04, alpha: 1)
            case "bad":
                return dark
                    ? NSColor(srgbRed: 0.98, green: 0.44, blue: 0.44, alpha: 1)
                    : NSColor(srgbRed: 0.82, green: 0.19, blue: 0.19, alpha: 1)
            default:
                return .labelColor
            }
        }
    }

    static func font(_ size: CGFloat, _ weight: NSFont.Weight = .regular) -> NSFont {
        NSFont.systemFont(ofSize: size, weight: weight)
    }

    /// 当前外观下解析成静态颜色。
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
