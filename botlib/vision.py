"""图片理解：压缩后交给模型看图，Vision OCR 作为文字精确提取的补充。

借鉴 dsh-wechatbot 的两个做法，但按本项目的条件做了改动：

  dsh  截图微信窗口 → sips 缩到 1000px → 交给模型
  这里 图片已经是本地文件（onebot 下载解密好的）→ 直接缩放 → 交给模型

所以不需要截屏、不需要 OCR 才能"看图"。OCR 退居第二用途：需要精确文字时
（报错信息、代码、票据金额）用它，因为 Vision 对中文的逐字识别比模型稳。
"""

from __future__ import annotations

import base64
import os
import shutil
import subprocess
import sys
import tempfile
import threading

MAX_INLINE_BYTES = 4 * 1024 * 1024
DEFAULT_MAX_WIDTH = 1000

# 实测：同一个模型看同一张奶龙气球图，
#   直接问"这是什么卡通形象" → 准确答出「奶龙」
#   用聊天人设随便问 → 只说"橙色大头娃娃/小章鱼/小怪兽"
# 说明它认得，只是没人要求它去认。这段提示让它在描述外形之前先过一遍 IP，
# 认不出时明确说"认不出"，而不是拿形状硬编一个名字。
IMAGE_IP_HINT = (
    "\n\n# 看图要求\n\n"
    "先判断画面里有没有知名卡通形象、IP、吉祥物、品牌或产品。"
    "有就用它的正式名字（例如奶龙、皮卡丘、玲娜贝儿、蜜雪冰城雪王），"
    "不要用「小章鱼」「小怪兽」「小鸡」这类形状描述顶替名字。"
    "确实认不出是哪个 IP 时才描述外形，并且不要编造名字。"
)

_OCR_LOCK = threading.Lock()
_OCR_BIN = None
_OCR_FAILED = False
# OCR 是可选能力：连续失败后停用一段时间，避免每张图都等满 30 秒超时。
_OCR_FAILED_COUNT = 0
_OCR_COOLDOWN_UNTIL = 0.0
OCR_COOLDOWN_SECONDS = 300
OCR_MAX_FAILURES = 3


def vision_supported(cfg):
    """配置里显式关掉就返回 False。默认开启，由模型是否支持决定成败。"""
    return bool(cfg.get("image_understanding", True))


def prepare(path, max_width=DEFAULT_MAX_WIDTH):
    """把图片压到可内联的尺寸，返回 (bytes, media_type)。失败返回 (None, reason)。"""
    if not path or not os.path.exists(path):
        return None, "图片文件不存在"
    size = os.path.getsize(path)
    if size == 0:
        return None, "图片是空文件"

    ext = os.path.splitext(path)[1].lower().lstrip(".")
    # wcferry 下载的图片不保证扩展名（常见是 .dat / 无后缀），所以不能只看
    # 扩展名判断"是不是模型能直读的格式"——按文件头判断，再决定要不要转码。
    kind = _sniff(path)
    if ext == "gif" or kind == "gif":
        # GIF 动图走白底 + 四格关键帧拼图，避免只看第 0 帧漏掉后续动作，
        # 也避免透明底黑线条直转 JPEG 时边缘发黑糊掉。
        data, mtype, _meta = prepare_sticker(path, max_width=max_width)
        if data:
            return data, mtype
    if ext in ("gif", "webp", "heic") or kind in ("gif", "webp", "heic", "unknown"):
        # 模型对这几类支持不稳，统一转成 jpeg。
        converted = _convert(path, "jpeg", max_width)
        if converted:
            return converted, "image/jpeg"
        return None, f"无法转换 {ext or kind} 格式"

    if size <= MAX_INLINE_BYTES:
        with open(path, "rb") as handle:
            data = handle.read()
        return data, "image/png" if (ext == "png" or kind == "png") else "image/jpeg"

    converted = _convert(path, "jpeg", max_width)
    if converted:
        return converted, "image/jpeg"
    return None, "图片过大且无法压缩"


def _sniff(path):
    """按文件头认格式。认不出返回 "unknown"。"""
    try:
        with open(path, "rb") as handle:
            head = handle.read(16)
    except OSError:
        return "unknown"
    if head.startswith(b"\x89PNG"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    if head[4:8] == b"ftyp" and head[8:12] in (b"heic", b"heix", b"mif1"):
        return "heic"
    if head[:2] == b"BM":
        return "bmp"
    return "unknown"


def _convert(path, fmt, max_width):
    """按平台选缩放工具：macOS 用 sips，其余用 Pillow。

    Windows 没有 sips。Pillow 是本项目的运行依赖（requirements.txt），
    所以这里不需要额外安装；Pillow 也缺失时如实返回失败。
    """
    if sys.platform == "darwin" and shutil.which("sips"):
        return _sips(path, fmt, max_width)
    return _pillow_convert(path, fmt, max_width)


def _pillow_convert(path, fmt, max_width):
    try:
        from PIL import Image

        with Image.open(path) as image:
            image.load()
            if max(image.size) > int(max_width):
                image.thumbnail((int(max_width), int(max_width)), Image.LANCZOS)
            if image.mode not in ("RGB", "L"):
                image = image.convert("RGB")
            buffer = __import__("io").BytesIO()
            image.save(buffer, format="JPEG" if fmt == "jpeg" else fmt.upper(), quality=85)
            return buffer.getvalue()
    except Exception:
        return None


def _sips(path, fmt, max_width):
    """用系统 sips 缩放并转格式，避免引入 Pillow 依赖。"""
    out = os.path.join(tempfile.mkdtemp(prefix="wxbot-img-"), "scaled." + fmt)
    try:
        result = subprocess.run(
            ["sips", "-s", "format", fmt, "-Z", str(int(max_width)), path, "--out", out],
            capture_output=True,
            timeout=20,
        )
        if result.returncode == 0 and os.path.exists(out):
            with open(out, "rb") as handle:
                return handle.read()
    except (subprocess.SubprocessError, OSError):
        return None
    finally:
        try:
            os.unlink(out)
        except OSError:
            pass
    return None


# ---------------------------------------------------------------- Vision OCR

_OCR_SOURCE = r'''
import Foundation
import Vision
import AppKit

guard CommandLine.arguments.count > 1 else {
    fputs("usage: vision_ocr <image>\n", stderr); exit(1)
}
guard let image = NSImage(contentsOfFile: CommandLine.arguments[1]),
      let cg = image.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
    fputs("cannot load image\n", stderr); exit(1)
}
let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
request.recognitionLanguages = ["zh-Hans", "zh-Hant", "en-US"]
request.usesLanguageCorrection = true
do { try VNImageRequestHandler(cgImage: cg, options: [:]).perform([request]) }
catch { fputs("ocr failed: \(error)\n", stderr); exit(1) }

struct Line: Codable { let text: String; let confidence: Double }
var out: [Line] = []
for obs in request.results ?? [] {
    if let c = obs.topCandidates(1).first {
        out.append(Line(text: c.string, confidence: Double(c.confidence)))
    }
}
if let d = try? JSONEncoder().encode(out), let s = String(data: d, encoding: .utf8) { print(s) }
'''


def _ensure_ocr_binary():
    """编译一次 Vision OCR 小工具，失败就退化为 swift 解释执行。"""
    global _OCR_BIN, _OCR_FAILED
    if sys.platform != "darwin" or not shutil.which("swiftc"):
        # 非 macOS 直接跳过，别每次 OCR 都去试一次编译。
        _OCR_FAILED = True
        return None
    if _OCR_BIN is not None:
        return _OCR_BIN
    if _OCR_FAILED:
        return None
    with _OCR_LOCK:
        if _OCR_BIN is not None:
            return _OCR_BIN
        bin_path = os.path.join(tempfile.gettempdir(), "wxbot-vision-ocr")
        src_path = os.path.join(tempfile.gettempdir(), "wxbot-vision-ocr.swift")
        try:
            if not os.path.exists(bin_path):
                with open(src_path, "w", encoding="utf-8") as handle:
                    handle.write(_OCR_SOURCE)
                subprocess.run(
                    ["swiftc", "-O", src_path, "-o", bin_path],
                    capture_output=True,
                    timeout=180,
                )
            if os.path.exists(bin_path):
                _OCR_BIN = bin_path
                return _OCR_BIN
        except (subprocess.SubprocessError, OSError):
            pass
        _OCR_FAILED = True
        return None


def ocr(path):
    """返回 (lines, error)。lines 是 [{"text":..., "confidence":...}]。"""
    global _OCR_FAILED_COUNT, _OCR_COOLDOWN_UNTIL
    import time as _time

    if _time.time() < _OCR_COOLDOWN_UNTIL:
        return [], "OCR 连续失败，暂时停用（稍后自动恢复）"
    binary = _ensure_ocr_binary()
    if not binary:
        return _tesseract_ocr(path)
    try:
        result = subprocess.run([binary, path], capture_output=True, timeout=30)
    except (subprocess.SubprocessError, OSError) as error:
        _OCR_FAILED_COUNT += 1
        if _OCR_FAILED_COUNT >= OCR_MAX_FAILURES:
            _OCR_COOLDOWN_UNTIL = _time.time() + OCR_COOLDOWN_SECONDS
            _OCR_FAILED_COUNT = 0
        return [], f"OCR 执行失败：{error}"
    if result.returncode != 0:
        detail = (result.stderr or b"").decode("utf-8", "ignore").strip()
        _OCR_FAILED_COUNT += 1
        if _OCR_FAILED_COUNT >= OCR_MAX_FAILURES:
            _OCR_COOLDOWN_UNTIL = _time.time() + OCR_COOLDOWN_SECONDS
            _OCR_FAILED_COUNT = 0
        return [], detail or "OCR 返回非零"
    # 成功一次就把失败计数清零，偶发坏图不该拖累后面的图片。
    _OCR_FAILED_COUNT = 0
    import json

    try:
        rows = json.loads((result.stdout or b"[]").decode("utf-8", "ignore") or "[]")
    except (ValueError, UnicodeDecodeError):
        return [], "OCR 输出无法解析"
    return [{"text": r.get("text", ""), "confidence": r.get("confidence", 0)} for r in rows], None


def _tesseract_ocr(path):
    """非 macOS 的 OCR 回退。

    Windows 上优先用微信自带 OCR（由 wcferry_bridge 注入到事件里），这里是
    用户自己装了 tesseract 时的兜底。没装也不算错误：图片理解本身不依赖 OCR。
    """
    binary = shutil.which("tesseract")
    if not binary:
        return [], "本机没有可用的 OCR（macOS Vision / tesseract 均缺失）"
    try:
        result = subprocess.run(
            [binary, path, "stdout", "-l", "chi_sim+eng"],
            capture_output=True,
            timeout=30,
        )
    except (subprocess.SubprocessError, OSError) as error:
        return [], f"OCR 执行失败：{error}"
    if result.returncode != 0:
        detail = (result.stderr or b"").decode("utf-8", "ignore").strip()
        return [], detail[:160] or "OCR 返回非零"
    text = (result.stdout or b"").decode("utf-8", "ignore")
    rows = [
        {"text": line.strip(), "confidence": 1.0}
        for line in text.splitlines()
        if line.strip()
    ]
    return rows, None


def ocr_text(path, min_confidence=0.3):
    """OCR 并拼成一段文字，低置信度的行丢掉。"""
    lines, error = ocr(path)
    if error:
        return "", error
    kept = [l["text"] for l in lines if l["text"] and l["confidence"] >= min_confidence]
    return "\n".join(kept), None


def image_part(data, media_type="image/png"):
    """构造成 OpenAI 兼容的多模态 image_url 段。"""
    return {
        "type": "image_url",
        "image_url": {
            "url": f"data:{media_type};base64,{base64.b64encode(data).decode('ascii')}"
        },
    }


_STICKER_SHEET_SOURCE = r'''
import AppKit
import CoreGraphics
import Foundation
import ImageIO

guard CommandLine.arguments.count >= 3 else {
    fputs("usage: sticker_sheet <in> <out.jpg> [cell_size]\n", stderr); exit(1)
}
let inUrl = URL(fileURLWithPath: CommandLine.arguments[1])
let outUrl = URL(fileURLWithPath: CommandLine.arguments[2])
let cellSize = CGFloat(Int(CommandLine.arguments.count > 3 ? CommandLine.arguments[3] : "380") ?? 380)

guard let src = CGImageSourceCreateWithURL(inUrl as CFURL, nil) else {
    fputs("cannot open image source\n", stderr); exit(1)
}
let count = CGImageSourceGetCount(src)
guard count > 0 else { fputs("empty image\n", stderr); exit(1) }

func frameAt(_ idx: Int) -> CGImage? {
    CGImageSourceCreateImageAtIndex(src, max(0, min(idx, count - 1)), nil)
}

let indices: [Int]
let isGrid: Bool
if count >= 4 {
    indices = [0, count / 3, (count * 2) / 3, count - 1]
    isGrid = true
} else if count >= 2 {
    indices = [0, count - 1]
    isGrid = true
} else {
    indices = [0]
    isGrid = false
}

let cols: Int = isGrid ? 2 : 1
let rows: Int = (indices.count > 2) ? 2 : 1
let gap: CGFloat = isGrid ? 8 : 0
let outW = Int(CGFloat(cols) * cellSize + CGFloat(cols - 1) * gap)
let outH = Int(CGFloat(rows) * cellSize + CGFloat(rows - 1) * gap)

let rep = NSBitmapImageRep(
    bitmapDataPlanes: nil,
    pixelsWide: outW,
    pixelsHigh: outH,
    bitsPerSample: 8,
    samplesPerPixel: 4,
    hasAlpha: true,
    isPlanar: false,
    colorSpaceName: .deviceRGB,
    bytesPerRow: 0,
    bitsPerPixel: 0
)!
guard let baseCtx = NSGraphicsContext(bitmapImageRep: rep) else { exit(2) }
let cg = baseCtx.cgContext
cg.translateBy(x: 0, y: CGFloat(outH))
cg.scaleBy(x: 1, y: -1)
let ctx = NSGraphicsContext(cgContext: cg, flipped: true)
NSGraphicsContext.saveGraphicsState()
NSGraphicsContext.current = ctx

// 纯白背景：防止透明底黑线条表情转 JPEG 后变黑糊成一团
NSColor.white.setFill()
NSRect(x: 0, y: 0, width: outW, height: outH).fill()

let badgeFont = NSFont.boldSystemFont(ofSize: 18)
for (pos, fIdx) in indices.enumerated() {
    let col = pos % cols
    let row = pos / cols
    let cellX = CGFloat(col) * (cellSize + gap)
    let cellY = CGFloat(row) * (cellSize + gap)
    let cellRect = NSRect(x: cellX, y: cellY, width: cellSize, height: cellSize)

    if let img = frameAt(fIdx) {
        let iw = CGFloat(img.width)
        let ih = CGFloat(img.height)
        let pad: CGFloat = 10
        let avail = cellSize - pad * 2
        let scale = min(avail / max(1, iw), avail / max(1, ih))
        let dw = iw * scale
        let dh = ih * scale
        let dx = cellX + (cellSize - dw) / 2
        let dy = cellY + (cellSize - dh) / 2
        let nsImg = NSImage(cgImage: img, size: NSSize(width: iw, height: ih))
        nsImg.draw(in: NSRect(x: dx, y: dy, width: dw, height: dh), from: .zero, operation: .sourceOver, fraction: 1.0, respectFlipped: true, hints: [.interpolation: NSImageInterpolation.high])
    }
    if isGrid {
        NSColor(calibratedWhite: 0.85, alpha: 1.0).setStroke()
        let border = NSBezierPath(rect: cellRect.insetBy(dx: 0.5, dy: 0.5))
        border.lineWidth = 1
        border.stroke()
        let bRect = NSRect(x: cellX + 8, y: cellY + 8, width: 26, height: 26)
        NSColor(calibratedWhite: 0.1, alpha: 0.72).setFill()
        NSBezierPath(roundedRect: bRect, xRadius: 6, yRadius: 6).fill()
        ("\(pos + 1)" as NSString).draw(in: NSRect(x: cellX + 15, y: cellY + 9, width: 16, height: 22), withAttributes: [.font: badgeFont, .foregroundColor: NSColor.white])
    }
}
NSGraphicsContext.restoreGraphicsState()

guard let jpeg = rep.representation(using: .jpeg, properties: [.compressionFactor: 0.92]) else { exit(3) }
try jpeg.write(to: outUrl)
print("\(count) \(isGrid ? 1 : 0)")
'''

_SHEET_BIN = None
_SHEET_FAILED = False


def _ensure_sheet_binary():
    global _SHEET_BIN, _SHEET_FAILED
    if _SHEET_BIN is not None:
        return _SHEET_BIN
    if _SHEET_FAILED or sys.platform != "darwin" or not shutil.which("swiftc"):
        _SHEET_FAILED = True
        return None
    with _OCR_LOCK:
        if _SHEET_BIN is not None:
            return _SHEET_BIN
        bin_path = os.path.join(tempfile.gettempdir(), "wxbot-sticker-sheet-v1")
        src_path = os.path.join(tempfile.gettempdir(), "wxbot-sticker-sheet-v1.swift")
        try:
            if not os.path.exists(bin_path):
                with open(src_path, "w", encoding="utf-8") as handle:
                    handle.write(_STICKER_SHEET_SOURCE)
                subprocess.run(
                    ["swiftc", "-O", src_path, "-o", bin_path],
                    capture_output=True,
                    timeout=180,
                )
            if os.path.exists(bin_path):
                _SHEET_BIN = bin_path
                return _SHEET_BIN
        except (subprocess.SubprocessError, OSError):
            pass
        _SHEET_FAILED = True
        return None


def _pillow_sticker_sheet(path, cell_size=380):
    """非 macOS 或 swiftc 不可用时的 Pillow 兜底：白底 + 动图四格拼图。"""
    try:
        from PIL import Image

        with Image.open(path) as im:
            n_frames = int(getattr(im, "n_frames", 1) or 1)
            if n_frames >= 4:
                indices = [0, n_frames // 3, (n_frames * 2) // 3, n_frames - 1]
                is_grid = True
            elif n_frames >= 2:
                indices = [0, n_frames - 1]
                is_grid = True
            else:
                indices = [0]
                is_grid = False

            cols = 2 if is_grid else 1
            rows = 2 if len(indices) > 2 else 1
            gap = 8 if is_grid else 0
            canvas = Image.new("RGB", (cols * cell_size + (cols - 1) * gap, rows * cell_size + (rows - 1) * gap), (255, 255, 255))
            for pos, idx in enumerate(indices):
                im.seek(idx)
                frame = im.convert("RGBA")
                bg = Image.new("RGBA", frame.size, (255, 255, 255, 255))
                comp = Image.alpha_composite(bg, frame).convert("RGB")
                avail = cell_size - 20
                comp.thumbnail((avail, avail), Image.LANCZOS)
                cx = (pos % cols) * (cell_size + gap) + (cell_size - comp.width) // 2
                cy = (pos // cols) * (cell_size + gap) + (cell_size - comp.height) // 2
                canvas.paste(comp, (cx, cy))
            buf = __import__("io").BytesIO()
            canvas.save(buf, format="JPEG", quality=92)
            return buf.getvalue(), "image/jpeg", {"frames": n_frames, "is_grid": is_grid}
    except Exception:
        return None, "", {"frames": 1, "is_grid": False}


def prepare_sticker(path, max_width=800):
    """把表情包渲染成清晰白底 JPEG（动图自动拼 2x2 关键帧四格图）。返回 (bytes, media_type, meta)。"""
    if not path or not os.path.exists(path):
        return None, "图片文件不存在", {"frames": 0, "is_grid": False}
    cell = max(280, min(420, int(max_width or 800) // 2))
    binary = _ensure_sheet_binary()
    if binary:
        workdir = tempfile.mkdtemp(prefix="wxbot-sheet-")
        out = os.path.join(workdir, "sheet.jpg")
        try:
            res = subprocess.run([binary, path, out, str(cell)], capture_output=True, timeout=25)
            if res.returncode == 0 and os.path.exists(out):
                with open(out, "rb") as fh:
                    data = fh.read()
                parts = (res.stdout or b"").decode("utf-8", "ignore").strip().split()
                frames = int(parts[0]) if parts and parts[0].isdigit() else 1
                is_grid = bool(len(parts) > 1 and parts[1] == "1")
                return data, "image/jpeg", {"frames": frames, "is_grid": is_grid}
        except (subprocess.SubprocessError, OSError):
            pass
        finally:
            try:
                os.unlink(out)
            except OSError:
                pass
            try:
                os.rmdir(workdir)
            except OSError:
                pass
    data, mtype, meta = _pillow_sticker_sheet(path, cell_size=cell)
    if data:
        return data, mtype, meta
    # 严禁回调用 prepare() 导致 GIF 坏文件无限互递归，直接走单帧转换兜底
    converted = _convert(path, "jpeg", max_width)
    if converted:
        return converted, "image/jpeg", {"frames": 1, "is_grid": False}
    return None, "无法转换表情格式", {"frames": 0, "is_grid": False}


STICKER_PROMPT = (
    "这张图是微信表情包。请仔细辨认画面中的主体（如有知名卡通 IP 如奶龙/Loopy/猫猫请直呼其名）、"
    "手持物品与动作细节（看清再说，不要把画笔/筷子/话筒之类错猜成刀或烟）、图内配字以及表达的情绪或梗。"
    "用一句精炼中文概括，不超过 45 字，不要加引号或“这张图”，直接给结论。"
)

STICKER_GRID_PROMPT = (
    "这是同一张微信动态表情包按时间顺序截取的 1→2→3→4 关键帧拼图。"
    "请结合多帧的连贯动作变化，仔细看清角色、手持物品和正在做的事（不要把画笔/道具乱猜成刀或烟），"
    "如有配字或知名 IP 一并写明。用一句精炼中文概括动作与情绪，不超过 45 字，不要加引号或“这张图”。"
)


def describe_sticker(cfg, path):
    """让模型给表情包写一句说明，用于以后同一张表情不再重复传图。

    返回 (description, error)。失败不抛异常——表情理解是锦上添花，不能拖垮回复。
    """
    from . import llm  # 延迟导入：llm 依赖 vision，这里避免循环

    data, media_type, meta = prepare_sticker(path, cfg.get("image_max_width", 1000))
    if not data:
        return "", str(media_type)

    # 尝试对渲染后的白底清晰图做一次 OCR，把表情包里的配字明确告诉视觉模型。
    ocr_hint = ""
    tmp_ocr = None
    try:
        fd, tmp_ocr = tempfile.mkstemp(prefix="wxbot-stocr-", suffix=".jpg")
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        caption, _err = ocr_text(tmp_ocr)
        caption = " ".join(str(caption or "").split())[:80]
        if caption:
            ocr_hint = f"\n图内 OCR 识别到的文字：{caption}"
    except Exception:
        pass
    finally:
        if tmp_ocr:
            try:
                os.unlink(tmp_ocr)
            except OSError:
                pass

    prompt = (STICKER_GRID_PROMPT if meta.get("is_grid") else STICKER_PROMPT) + ocr_hint
    messages = [
        {
            "role": "user",
            "content": [{"type": "text", "text": prompt}, image_part(data, media_type)],
        }
    ]
    # 预算要给足：推理模型的 thinking 消耗波动很大（实测同样一张图，
    # 有时用 200 tokens，有时 600 全吃光），描述本身只要一两句。
    # 先给 800，被 thinking 吃空就抬到 2000 再试一次。
    text = ""
    last_error = None
    for budget in (800, 2000):
        try:
            text = llm.complete(
                cfg=dict(cfg, max_tokens=budget, temperature=0.2),
                messages=messages,
                timeout=90,
            )
            break
        except llm.EmptyReply as error:
            last_error = error
            continue
        except Exception as error:  # 网络/接口问题都不该影响主流程
            return "", f"{type(error).__name__}: {error}"
    if not text:
        return "", str(last_error or "模型没给出描述")
    text = " ".join(str(text or "").split())
    return text[:80], None


# ---------------------------------------------------------------- 视频抽帧

_FRAME_SOURCE = r'''
import AVFoundation
import AppKit
import Foundation

guard CommandLine.arguments.count >= 3 else {
    fputs("usage: grabframe <video> <out.jpg> [frac]\n", stderr); exit(1)
}
let asset = AVURLAsset(url: URL(fileURLWithPath: CommandLine.arguments[1]))
let duration = CMTimeGetSeconds(asset.duration)
guard duration.isFinite, duration > 0 else {
    fputs("cannot read duration\n", stderr); exit(1)
}
let frac = CommandLine.arguments.count > 3 ? Double(CommandLine.arguments[3]) ?? 0.25 : 0.25
let generator = AVAssetImageGenerator(asset: asset)
generator.appliesPreferredTrackTransform = true
generator.requestedTimeToleranceBefore = .zero
generator.requestedTimeToleranceAfter = .zero
// 太靠头尾常是黑帧，默认取 1/4 处
let at = CMTime(seconds: max(0, min(duration * frac, duration - 0.05)), preferredTimescale: 600)
do {
    let cg = try generator.copyCGImage(at: at, actualTime: nil)
    let rep = NSBitmapImageRep(cgImage: cg)
    guard let data = rep.representation(using: .jpeg, properties: [.compressionFactor: 0.85]) else {
        fputs("encode failed\n", stderr); exit(1)
    }
    try data.write(to: URL(fileURLWithPath: CommandLine.arguments[2]))
    print(String(format: "%.2f %d %d", duration, cg.width, cg.height))
} catch {
    fputs("grab failed: \\(error)\n", stderr); exit(1)
}
'''

_FRAME_BIN = None
_FRAME_FAILED = False


def _ensure_frame_binary():
    """编译一次抽帧小工具。和 OCR 一样，失败就退化为不可用。"""
    global _FRAME_BIN, _FRAME_FAILED
    if _FRAME_BIN is not None:
        return _FRAME_BIN
    if sys.platform != "darwin" or not shutil.which("swiftc"):
        _FRAME_FAILED = True
        return None
    if _FRAME_FAILED:
        return None
    with _OCR_LOCK:
        if _FRAME_BIN is not None:
            return _FRAME_BIN
        bin_path = os.path.join(tempfile.gettempdir(), "wxbot-grabframe")
        src_path = os.path.join(tempfile.gettempdir(), "wxbot-grabframe.swift")
        try:
            if not os.path.exists(bin_path):
                with open(src_path, "w", encoding="utf-8") as handle:
                    handle.write(_FRAME_SOURCE)
                subprocess.run(
                    ["swiftc", "-O", src_path, "-o", bin_path],
                    capture_output=True,
                    timeout=180,
                )
            if os.path.exists(bin_path):
                _FRAME_BIN = bin_path
                return _FRAME_BIN
        except (subprocess.SubprocessError, OSError):
            pass
        _FRAME_FAILED = True
        return None


def video_frame(video_path, frac=0.25):
    """抽一帧当图片。返回 (jpeg_bytes, error)。

    onebot 只下载了 mp4 本体，没下缩略图；但聊视频时人看的就是画面，
    所以这里自己抽一帧交给视觉理解。
    """
    binary = _ensure_frame_binary()
    if not binary:
        return _ffmpeg_frame(video_path, frac)
    if not video_path or not os.path.exists(video_path):
        return None, "视频文件不存在"

    workdir = tempfile.mkdtemp(prefix="wxbot-frame-")
    out = os.path.join(workdir, "frame.jpg")
    try:
        result = subprocess.run(
            [binary, video_path, out, str(frac)], capture_output=True, timeout=60
        )
        if result.returncode != 0 or not os.path.exists(out):
            detail = (result.stderr or b"").decode("utf-8", "ignore").strip()
            return None, detail[:160] or "抽帧失败"
        meta = (result.stdout or b"").decode("utf-8", "ignore").strip()
        with open(out, "rb") as handle:
            return {"bytes": handle.read(), "meta": meta}, None
    except (subprocess.SubprocessError, OSError) as error:
        return None, f"{type(error).__name__}: {error}"
    finally:
        try:
            os.unlink(out)
        except OSError:
            pass


def _ffmpeg_frame(video_path, frac):
    """Windows / 没装 Xcode 时用 ffmpeg 抽帧。

    没有 ffprobe 就不去猜总时长，直接用 thumbnail 过滤器挑一帧代表画面——
    对聊天里的短视频足够，且失败时如实返回错误，不编造画面。
    """
    if not video_path or not os.path.exists(video_path):
        return None, "视频文件不存在"
    binary = shutil.which("ffmpeg")
    if not binary:
        try:
            from . import voiceout

            binary = voiceout.ffmpeg_binary() or None
        except Exception:
            binary = None
    if not binary:
        return None, "抽帧工具不可用（需要 ffmpeg）"
    workdir = tempfile.mkdtemp(prefix="wxbot-frame-")
    out = os.path.join(workdir, "frame.jpg")
    try:
        result = subprocess.run(
            [binary, "-y", "-i", video_path, "-vf", "thumbnail=30",
             "-frames:v", "1", out],
            capture_output=True,
            timeout=60,
        )
        if result.returncode != 0 or not os.path.exists(out):
            detail = (result.stderr or b"").decode("utf-8", "ignore").strip()
            return None, detail[-160:] or "抽帧失败"
        with open(out, "rb") as handle:
            return {"bytes": handle.read(), "meta": "ffmpeg thumbnail"}, None
    except (subprocess.SubprocessError, OSError) as error:
        return None, f"{type(error).__name__}: {error}"
    finally:
        try:
            os.unlink(out)
        except OSError:
            pass
        try:
            os.rmdir(workdir)
        except OSError:
            pass
