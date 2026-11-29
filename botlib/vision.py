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
import subprocess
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
    if ext in ("gif", "webp", "heic"):
        # 模型对这几类支持不稳，统一转成 jpeg。
        converted = _sips(path, "jpeg", max_width)
        if converted:
            return converted, "image/jpeg"
        return None, f"无法转换 {ext} 格式"

    if size <= MAX_INLINE_BYTES:
        with open(path, "rb") as handle:
            data = handle.read()
        return data, "image/png" if ext == "png" else "image/jpeg"

    converted = _sips(path, "jpeg", max_width)
    if converted:
        return converted, "image/jpeg"
    return None, "图片过大且无法压缩"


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
    binary = _ensure_ocr_binary()
    if not binary:
        return [], "Vision OCR 不可用（swiftc 缺失）"
    try:
        result = subprocess.run([binary, path], capture_output=True, timeout=30)
    except (subprocess.SubprocessError, OSError) as error:
        return [], f"OCR 执行失败：{error}"
    if result.returncode != 0:
        detail = (result.stderr or b"").decode("utf-8", "ignore").strip()
        return [], detail or "OCR 返回非零"
    import json

    try:
        rows = json.loads((result.stdout or b"[]").decode("utf-8", "ignore") or "[]")
    except (ValueError, UnicodeDecodeError):
        return [], "OCR 输出无法解析"
    return [{"text": r.get("text", ""), "confidence": r.get("confidence", 0)} for r in rows], None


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


STICKER_PROMPT = (
    "这张图是微信里的一张表情包。用一句中文说明它画的是什么、想表达什么情绪或梗，"
    "不超过 30 字，不要加引号、不要写“这张图”，直接给结果。例如：一只猫捂着脸，表示无语。"
)


def describe_sticker(cfg, path):
    """让模型给表情包写一句说明，用于以后同一张表情不再重复传图。

    返回 (description, error)。失败不抛异常——表情理解是锦上添花，不能拖垮回复。
    """
    from . import llm  # 延迟导入：llm 依赖 vision，这里避免循环

    data, media_type = prepare(path, cfg.get("image_max_width", 1000))
    if not data:
        return "", str(media_type)
    messages = [
        {
            "role": "user",
            "content": [{"type": "text", "text": STICKER_PROMPT}, image_part(data, media_type)],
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
        return None, "抽帧工具不可用（swiftc 缺失）"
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
        try:
            os.rmdir(workdir)
        except OSError:
            pass
