"""语音转文字：sherpa-onnx + SenseVoice，全程本地，不上传音频。

为什么不用系统自带的 Speech 框架：SFSpeechRecognizer 必须跑在签名的 App bundle
里并弹授权，常驻服务里调用会直接 abort（实测退出码 134）。sherpa-onnx 是纯
C++ 推理，pip 装完就能用，离线、无授权弹窗。

流程：
  onebot 已经把 SILK 转成 mp3 存到本地（utils.go SaveAudioFile）
  → afconvert 转成 16k 单声道 PCM
  → SenseVoice 识别

为什么用 afconvert 而不是 ffmpeg：macOS 自带，不用装任何东西。它写出的是
WAVE_FORMAT_EXTENSIBLE(0xFFFE)，Python 标准库 wave 读不了，所以自己解析 RIFF。
"""

from __future__ import annotations

import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time

SAMPLE_RATE = 16000
_LOCK = threading.Lock()
_RECOGNIZER = None
_FAILED = False
_FAIL_REASON = ""

# SenseVoice 的输出里，标签长这样：<|HAPPY|>、<|Speech|>、<|zh|>。
# 它其实一直在算情绪/事件/语种，只是原来的代码只取了 text 把它们丢了。
_TAG = re.compile(r"<\|([^|]+)\|>")

# 情绪 → 中文说法。模型偶尔会给出别的值，未知的就原样留着，不猜。
EMOTION_LABELS = {
    "HAPPY": "开心",
    "SAD": "难过",
    "ANGRY": "生气",
    "NEUTRAL": "平静",
    "FEARFUL": "害怕",
    "DISGUSTED": "厌恶",
    "SURPRISED": "惊讶",
    "EMO_UNKNOWN": "",
}

# 音频事件。BGM 说明这条语音不是纯人声，转写可信度要打折。
EVENT_LABELS = {
    "Speech": "人声",
    "BGM": "背景音乐",
    "Applause": "掌声",
    "Laughter": "笑声",
    "Crying": "哭声",
    "Cough": "咳嗽",
    "Sneeze": "喷嚏",
    "Breath": "呼吸声",
    "Noise": "噪声",
}


def model_dir(root):
    name = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"
    return os.path.join(root, "vendor", "models", name)


def speech_supported(cfg):
    return bool(cfg.get("voice_understanding", True))


def read_wav(path):
    """手写 RIFF 解析：兼容 PCM(1) 与 WAVE_FORMAT_EXTENSIBLE(0xFFFE)。"""
    import numpy as np

    with open(path, "rb") as handle:
        buf = handle.read()
    if len(buf) < 12 or buf[:4] != b"RIFF" or buf[8:12] != b"WAVE":
        raise ValueError("不是 WAV 文件")

    fmt, data = None, None
    pos = 12
    while pos + 8 <= len(buf):
        chunk_id = buf[pos:pos + 4]
        size = struct.unpack("<I", buf[pos + 4:pos + 8])[0]
        body = buf[pos + 8:pos + 8 + size]
        if chunk_id == b"fmt ":
            fmt = body
        elif chunk_id == b"data":
            data = body
        pos += 8 + size + (size & 1)  # RIFF 块按偶数对齐

    if fmt is None or data is None:
        raise ValueError("WAV 缺少 fmt 或 data 块")
    tag, channels, rate = struct.unpack("<HHI", fmt[:8])
    bits = struct.unpack("<H", fmt[14:16])[0]
    if tag == 0xFFFE and len(fmt) >= 26:
        tag = struct.unpack("<H", fmt[24:26])[0]
    if tag != 1 or bits != 16:
        raise ValueError(f"只支持 PCM16，收到 tag={tag} bits={bits}")

    samples = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    return samples, rate


def to_wav(src_path, dst_path):
    """任意能被 afconvert 读的音频 → 16k 单声道 PCM WAV。"""
    # Windows 没有 afconvert；ffmpeg 是唯一跨平台的可靠转码器。
    if sys.platform != "darwin" or not shutil.which("afconvert"):
        return _ffmpeg_to_wav(src_path, dst_path)

    def convert(source):
        result = subprocess.run(
            ["afconvert", "-f", "WAVE", "-d", f"LEI16@{SAMPLE_RATE}", "-c", "1",
             "--mix", source, dst_path],
            capture_output=True,
            timeout=60,
        )
        detail = (result.stderr or b"").decode("utf-8", "ignore").strip()
        return result.returncode, detail

    code, detail = convert(src_path)
    if code == 0 and os.path.exists(dst_path):
        return

    # afconvert 按扩展名挑解析器。onebot 有时给出「.mp3 文件名 + m4a 内容」
    # 这种错配，换个候选扩展名再试一次通常就通了。
    ext = os.path.splitext(src_path)[1].lower()
    for candidate in (".m4a", ".aac", ".wav", ".amr"):
        if candidate == ext:
            continue
        alt = os.path.join(os.path.dirname(dst_path), "probe" + candidate)
        try:
            with open(src_path, "rb") as src, open(alt, "wb") as dst:
                dst.write(src.read())
        except OSError:
            continue
        code, detail2 = convert(alt)
        try:
            os.unlink(alt)
        except OSError:
            pass
        if code == 0 and os.path.exists(dst_path):
            return
        detail = detail or detail2

    # afconvert 在这台机器上会对某些输入报 "Couldn't set audio converter
    # property (-50)"（实测 16k 单声道 WAV 也会失败）。它并不是唯一选择：
    # 只要装了 ffmpeg（含 imageio-ffmpeg 自带的那份）就还能继续转。
    try:
        return _ffmpeg_to_wav(src_path, dst_path)
    except RuntimeError as error:
        raise RuntimeError(
            "afconvert 转换失败（%s），ffmpeg 也没成功：%s"
            % ((detail or "未知错误")[:80], error)
        )


def _ffmpeg_to_wav(src_path, dst_path):
    binary = shutil.which("ffmpeg")
    if not binary:
        # 视频抽帧已经依赖 imageio-ffmpeg，这里复用同一份二进制，
        # 不让用户为了识别语音再 brew 一次。
        try:
            import imageio_ffmpeg

            candidate = imageio_ffmpeg.get_ffmpeg_exe()
            if candidate and os.path.exists(candidate):
                binary = candidate
        except Exception:
            binary = None
    if not binary:
        raise RuntimeError("缺少音频转码工具（Windows 需要安装 ffmpeg）")
    result = subprocess.run(
        [binary, "-y", "-i", src_path, "-ac", "1", "-ar", str(SAMPLE_RATE),
         "-f", "wav", dst_path],
        capture_output=True,
        timeout=60,
    )
    if result.returncode == 0 and os.path.exists(dst_path):
        return
    detail = (result.stderr or b"").decode("utf-8", "ignore").strip()
    raise RuntimeError((detail[-160:] if detail else "") or "ffmpeg 转码失败")


def _recognizer(root, threads=2):
    """加载一次就复用。SenseVoice int8 约 228MB，加载 0.8 秒。"""
    global _RECOGNIZER, _FAILED, _FAIL_REASON
    if _RECOGNIZER is not None:
        return _RECOGNIZER, None
    if _FAILED:
        return None, _FAIL_REASON
    with _LOCK:
        if _RECOGNIZER is not None:
            return _RECOGNIZER, None
        directory = model_dir(root)
        model_path = os.path.join(directory, "model.int8.onnx")
        tokens_path = os.path.join(directory, "tokens.txt")
        if not (os.path.exists(model_path) and os.path.exists(tokens_path)):
            _FAILED = True
            _FAIL_REASON = f"模型缺失：{directory}"
            return None, _FAIL_REASON
        try:
            import sherpa_onnx

            _RECOGNIZER = sherpa_onnx.OfflineRecognizer.from_sense_voice(
                model=model_path,
                tokens=tokens_path,
                num_threads=int(threads),
                use_itn=True,      # 把"十点"规范成"10点"，更像人话
                language="zh",
                debug=False,
            )
        except Exception as error:
            _FAILED = True
            _FAIL_REASON = f"{type(error).__name__}: {error}"
            return None, _FAIL_REASON
        return _RECOGNIZER, None


def _clean_tag(value):
    """把 `<|HAPPY|>` 这种原始标签洗成裸值，兼容模型直接给裸值的情况。"""
    text = str(value or "").strip()
    found = _TAG.search(text)
    return found.group(1).strip() if found else text


def analyze(cfg, path, root="."):
    """识别一段语音，返回 (结果 dict, error)。

    结果字段：text / emotion / emotion_label / event / event_label / lang。
    情绪、事件、语种是 SenseVoice 本来就会输出的；之前只取 text 等于白扔。
    失败仍不抛异常，调用方退回占位符。
    """
    empty = {
        "text": "",
        "emotion": "",
        "emotion_label": "",
        "event": "",
        "event_label": "",
        "lang": "",
        "duration": 0.0,
    }
    if not path or not os.path.exists(path):
        return empty, "音频文件不存在"
    if os.path.getsize(path) == 0:
        return empty, "音频是空文件"

    recognizer, error = _recognizer(root, cfg.get("voice_num_threads", 2))
    if recognizer is None:
        return empty, error

    workdir = tempfile.mkdtemp(prefix="wxbot-asr-")
    wav_path = os.path.join(workdir, "in.wav")
    try:
        to_wav(path, wav_path)
        samples, rate = read_wav(wav_path)
        if len(samples) < rate // 10:
            return empty, "音频太短"
        stream = recognizer.create_stream()
        stream.accept_waveform(rate, samples)
        recognizer.decode_stream(stream)
        result = stream.result
        text = " ".join(str(getattr(result, "text", "") or "").split())
        emotion = _clean_tag(getattr(result, "emotion", "")).upper()
        event = _clean_tag(getattr(result, "event", ""))
        lang = _clean_tag(getattr(result, "lang", "")).lower()
        return {
            "text": text,
            "emotion": emotion if emotion in EMOTION_LABELS else "",
            "emotion_label": EMOTION_LABELS.get(emotion, ""),
            "event": event if event in EVENT_LABELS else "",
            "event_label": EVENT_LABELS.get(event, ""),
            "lang": lang[:8],
            "duration": round(len(samples) / float(rate), 2),
        }, None
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        return empty, f"{type(error).__name__}: {error}"
    finally:
        for name in ("in.wav",):
            try:
                os.unlink(os.path.join(workdir, name))
            except OSError:
                pass
        try:
            os.rmdir(workdir)
        except OSError:
            pass


def transcribe(cfg, path, root="."):
    """返回 (text, error)。保留旧签名，内部走 analyze()。"""
    result, error = analyze(cfg, path, root)
    return result.get("text") or "", error
