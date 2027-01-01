"""手机端易读的微信总结卡片图渲染（基于 Pillow，零新增依赖）。

把周报要点、会议纪要、日程清单或对比表格渲染成清爽的 PNG 卡片图，
通过 4.2.1 uploadmsgimg 直发微信，比 500 字纯文本在手机屏幕上清晰得多。
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile

_FONT_CANDIDATES = (
    # macOS CJK 字体
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    # Linux 常见 CJK 字体
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    # Windows 常见字体
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
)

_THEMES = {
    "dark": {
        "bg": (18, 20, 24),
        "card": (28, 32, 38),
        "border": (46, 54, 66),
        "accent": (7, 193, 96),
        "title": (244, 247, 250),
        "subtitle": (150, 160, 174),
        "text": (222, 228, 236),
        "bullet": (7, 193, 96),
        "footer": (110, 120, 134),
    },
    "light": {
        "bg": (244, 246, 249),
        "card": (255, 255, 255),
        "border": (226, 232, 240),
        "accent": (7, 193, 96),
        "title": (24, 28, 36),
        "subtitle": (106, 116, 130),
        "text": (45, 55, 72),
        "bullet": (7, 193, 96),
        "footer": (148, 160, 176),
    },
}


def _load_font(size):
    from PIL import ImageFont

    for path in _FONT_CANDIDATES:
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _wrap_text(draw, text, font, max_width):
    """按像素宽度折行，兼容中英文混排。"""
    raw = str(text or "").strip()
    if not raw:
        return []
    lines = []
    cur = ""
    for ch in raw:
        if ch == "\n":
            if cur:
                lines.append(cur)
                cur = ""
            continue
        trial = cur + ch
        bbox = draw.textbbox((0, 0), trial, font=font)
        if cur and (bbox[2] - bbox[0]) > max_width:
            lines.append(cur)
            cur = ch
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines


_SWIFT_CARD_SRC = r"""
import AppKit
import Foundation

let args = CommandLine.arguments
guard args.count >= 3 else { exit(2) }
let specData = try Data(contentsOf: URL(fileURLWithPath: args[1]))
let spec = try JSONSerialization.jsonObject(with: specData) as! [String: Any]
let title = (spec["title"] as? String) ?? "摘要"
let subtitle = (spec["subtitle"] as? String) ?? ""
let items = (spec["items"] as? [String]) ?? []
let footer = (spec["footer"] as? String) ?? ""
let isLight = ((spec["theme"] as? String) ?? "dark") == "light"
let width = CGFloat((spec["width"] as? Int) ?? 780)

func col(_ r: CGFloat, _ g: CGFloat, _ b: CGFloat) -> NSColor {
    return NSColor(srgbRed: r/255.0, green: g/255.0, blue: b/255.0, alpha: 1.0)
}
let bgCol = isLight ? col(244, 246, 249) : col(18, 20, 24)
let cardCol = isLight ? col(255, 255, 255) : col(28, 32, 38)
let borderCol = isLight ? col(226, 232, 240) : col(46, 54, 66)
let accentCol = col(7, 193, 96)
let titleCol = isLight ? col(24, 28, 36) : col(244, 247, 250)
let subCol = isLight ? col(106, 116, 130) : col(150, 160, 174)
let bodyCol = isLight ? col(45, 55, 72) : col(222, 228, 236)
let footCol = isLight ? col(148, 160, 176) : col(110, 120, 134)

let pad: CGFloat = 36
let inner: CGFloat = 28
let cardW = width - pad * 2
let textW = cardW - inner * 2 - 22

let titleFont = NSFont(name: "PingFangSC-Semibold", size: 28) ?? NSFont.boldSystemFont(ofSize: 28)
let subFont = NSFont(name: "PingFangSC-Regular", size: 17) ?? NSFont.systemFont(ofSize: 17)
let bodyFont = NSFont(name: "PingFangSC-Regular", size: 21) ?? NSFont.systemFont(ofSize: 21)
let footFont = NSFont(name: "PingFangSC-Regular", size: 14) ?? NSFont.systemFont(ofSize: 14)

func measure(_ s: String, _ f: NSFont, _ w: CGFloat) -> CGFloat {
    let ps = NSMutableParagraphStyle()
    ps.lineSpacing = 5
    let rect = (s as NSString).boundingRect(
        with: NSSize(width: w, height: 2000),
        options: [.usesLineFragmentOrigin, .usesFontLeading],
        attributes: [.font: f, .paragraphStyle: ps]
    )
    return ceil(rect.height)
}

var totalH: CGFloat = pad + inner + 10
let titleH = measure(title, titleFont, cardW - inner * 2)
totalH += titleH
let subH = subtitle.isEmpty ? 0 : measure(subtitle, subFont, cardW - inner * 2)
if subH > 0 { totalH += 8 + subH }
totalH += 30
var itemHeights: [CGFloat] = []
for item in items {
    let h = max(28, measure(item, bodyFont, textW))
    itemHeights.append(h)
    totalH += h + 14
}
totalH += 24 + 22 + inner + pad
let height = max(260, min(2200, ceil(totalH)))

guard let rep = NSBitmapImageRep(
    bitmapDataPlanes: nil,
    pixelsWide: Int(width),
    pixelsHigh: Int(height),
    bitsPerSample: 8,
    samplesPerPixel: 4,
    hasAlpha: true,
    isPlanar: false,
    colorSpaceName: .calibratedRGB,
    bytesPerRow: 0,
    bitsPerPixel: 0
) else { exit(3) }

guard let baseCtx = NSGraphicsContext(bitmapImageRep: rep) else { exit(3) }
let cg = baseCtx.cgContext
cg.translateBy(x: 0, y: height)
cg.scaleBy(x: 1, y: -1)
let ctx = NSGraphicsContext(cgContext: cg, flipped: true)
NSGraphicsContext.saveGraphicsState()
NSGraphicsContext.current = ctx

bgCol.setFill()
NSBezierPath(rect: NSRect(x: 0, y: 0, width: width, height: height)).fill()

let cardRect = NSRect(x: pad, y: pad, width: cardW, height: height - pad * 2)
let cardPath = NSBezierPath(roundedRect: cardRect, xRadius: 20, yRadius: 20)
cardCol.setFill(); cardPath.fill()
borderCol.setStroke(); cardPath.lineWidth = 2; cardPath.stroke()

accentCol.setFill()
NSBezierPath(roundedRect: NSRect(x: pad + 24, y: pad, width: 92, height: 6), xRadius: 3, yRadius: 3).fill()

func drawText(_ s: String, _ f: NSFont, _ c: NSColor, _ rect: NSRect) {
    let ps = NSMutableParagraphStyle()
    ps.lineSpacing = 5
    (s as NSString).draw(in: rect, withAttributes: [.font: f, .foregroundColor: c, .paragraphStyle: ps])
}

var cy = pad + inner + 10
drawText(title, titleFont, titleCol, NSRect(x: pad + inner, y: cy, width: cardW - inner * 2, height: titleH + 8))
cy += titleH
if subH > 0 {
    cy += 8
    drawText(subtitle, subFont, subCol, NSRect(x: pad + inner, y: cy, width: cardW - inner * 2, height: subH + 6))
    cy += subH
}
cy += 14
borderCol.setStroke()
let div = NSBezierPath()
div.move(to: NSPoint(x: pad + inner, y: cy))
div.line(to: NSPoint(x: width - pad - inner, y: cy))
div.lineWidth = 1; div.stroke()
cy += 16

for (idx, item) in items.enumerated() {
    let ih = itemHeights[idx]
    accentCol.setFill()
    NSBezierPath(ovalIn: NSRect(x: pad + inner + 2, y: cy + 9, width: 8, height: 8)).fill()
    drawText(item, bodyFont, bodyCol, NSRect(x: pad + inner + 22, y: cy, width: textW, height: ih + 8))
    cy += ih + 14
}

if !footer.isEmpty {
    drawText(footer, footFont, footCol, NSRect(x: pad + inner, y: height - pad - inner - 16, width: cardW - inner * 2, height: 22))
}

NSGraphicsContext.restoreGraphicsState()
guard let png = rep.representation(using: .png, properties: [:]) else { exit(4) }
try png.write(to: URL(fileURLWithPath: args[2]))
"""


def _render_card_macos_swift(*, title, items, subtitle, footer, theme, width):
    """macOS 无 Pillow 时的零依赖兜底：用系统自带 swift + AppKit/PingFang 渲染 PNG。"""
    if sys.platform != "darwin" or not os.path.isfile("/usr/bin/swift"):
        return None
    with tempfile.TemporaryDirectory(prefix="wxcard-") as tmp:
        script_path = os.path.join(tmp, "card.swift")
        spec_path = os.path.join(tmp, "spec.json")
        out_path = os.path.join(tmp, "out.png")
        with open(script_path, "w", encoding="utf-8") as fh:
            fh.write(_SWIFT_CARD_SRC)
        with open(spec_path, "w", encoding="utf-8") as fh:
            json.dump(
                {
                    "title": title,
                    "subtitle": subtitle,
                    "items": items,
                    "footer": footer,
                    "theme": theme,
                    "width": int(width),
                },
                fh,
                ensure_ascii=False,
            )
        try:
            res = subprocess.run(
                ["/usr/bin/swift", script_path, spec_path, out_path],
                capture_output=True,
                timeout=15,
            )
            if res.returncode == 0 and os.path.isfile(out_path):
                with open(out_path, "rb") as fh:
                    return fh.read()
        except (subprocess.SubprocessError, OSError):
            return None
    return None


def render_card_png(
    *,
    title,
    items,
    subtitle="",
    footer="WeChat Bot · 摘要卡片",
    theme="dark",
    width=780,
):
    """把标题 + 要点列表渲染成 PNG bytes；优先 Pillow，macOS 缺 Pillow 时自动回退原生 AppKit。"""
    clean_items = [str(x).strip() for x in (items or []) if str(x).strip()][:12]
    clean_title = str(title or "摘要").strip()[:60]
    clean_sub = str(subtitle or "").strip()[:100]
    if not clean_items:
        return None

    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return _render_card_macos_swift(
            title=clean_title,
            items=clean_items,
            subtitle=clean_sub,
            footer=footer,
            theme=theme,
            width=width,
        )

    pal = _THEMES.get(theme) or _THEMES["dark"]
    pad = 36
    inner_pad = 28
    card_w = width - pad * 2
    text_w = card_w - inner_pad * 2 - 22

    f_title = _load_font(30)
    f_sub = _load_font(18)
    f_body = _load_font(22)
    f_foot = _load_font(15)

    probe = Image.new("RGB", (width, 100), pal["bg"])
    pdraw = ImageDraw.Draw(probe)

    title_lines = _wrap_text(pdraw, clean_title, f_title, card_w - inner_pad * 2)
    sub_lines = _wrap_text(pdraw, clean_sub, f_sub, card_w - inner_pad * 2) if clean_sub else []
    wrapped_items = [_wrap_text(pdraw, item, f_body, text_w) for item in clean_items]

    y = pad + inner_pad + 6
    y += len(title_lines) * 40
    if sub_lines:
        y += 6 + len(sub_lines) * 26
    y += 24  # 分割线间距
    for lines in wrapped_items:
        y += max(1, len(lines)) * 32 + 14
    y += 26 + 24 + inner_pad + pad
    height = max(240, min(2200, y))

    img = Image.new("RGB", (width, height), pal["bg"])
    draw = ImageDraw.Draw(img)

    # 圆角主卡片 + 顶部微信绿点缀条
    card_box = [pad, pad, width - pad, height - pad]
    draw.rounded_rectangle(card_box, radius=20, fill=pal["card"], outline=pal["border"], width=2)
    draw.rounded_rectangle([pad + 24, pad, pad + 112, pad + 6], radius=3, fill=pal["accent"])

    cy = pad + inner_pad + 6
    for line in title_lines:
        draw.text((pad + inner_pad, cy), line, fill=pal["title"], font=f_title)
        cy += 40
    if sub_lines:
        cy += 4
        for line in sub_lines:
            draw.text((pad + inner_pad, cy), line, fill=pal["subtitle"], font=f_sub)
            cy += 26

    cy += 12
    draw.line(
        [(pad + inner_pad, cy), (width - pad - inner_pad, cy)],
        fill=pal["border"],
        width=1,
    )
    cy += 18

    for lines in wrapped_items:
        # 绿色圆点
        draw.ellipse(
            [pad + inner_pad + 2, cy + 10, pad + inner_pad + 10, cy + 18],
            fill=pal["bullet"],
        )
        for line in lines:
            draw.text((pad + inner_pad + 22, cy), line, fill=pal["text"], font=f_body)
            cy += 32
        cy += 14

    if footer:
        draw.text((pad + inner_pad, height - pad - inner_pad - 14), footer, fill=pal["footer"], font=f_foot)

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def render_digest_card(
    *,
    title,
    sections,
    subtitle="",
    footer="WeChat Bot · 摘要卡片",
    theme="dark",
    width=780,
):
    """把多分组日报/周报渲染为一张高清卡片 PNG。

    sections: [{"heading": "今日要点", "items": ["...", "..."]}, ...]
    """
    flat = []
    for sec in sections or []:
        if not isinstance(sec, dict):
            continue
        heading = str(sec.get("heading") or "").strip()
        rows = [str(x).strip() for x in (sec.get("items") or []) if str(x).strip()]
        if not rows:
            continue
        if heading:
            flat.append(f"【{heading}】{rows[0]}")
            flat.extend(rows[1:])
        else:
            flat.extend(rows)
    if not flat:
        return None
    return render_card_png(
        title=title,
        subtitle=subtitle,
        items=flat[:12],
        footer=footer,
        theme=theme,
        width=width,
    )
