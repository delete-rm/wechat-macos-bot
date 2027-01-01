"""出站语音：把文字变成微信能播的语音条。

微信语音不是 mp3，也不是 wav，而是腾讯 SILK v3（`\\x02#!SILK_V3`）。
macOS 上 onebot 只接受音频字节，自己在 Go 侧用 ffmpeg + pilk 转 SILK，
所以这里的职责只有三件事：

  1. 文字 → 音频（TTS）
  2. 音频 → 16k 单声道 PCM（统一样式，顺便算准时长）
  3. 交出去（base64），由 onebot 做 SILK 编码和 CDN 上传

为什么时长要自己算：微信语音气泡上显示的「4″」来自我们传的
`voiceDuration`，不是它自己解码出来的。算错就会显示 0″ 或很离谱的数字。
按 PCM 字节数算不受编码器影响，比"猜"可靠。

为什么先转 PCM 再交：TTS 输出可能是 22.05k/44.1k、双声道、带 BGM 的，
onebot 那边的 ffmpeg 只转采样率不裁静音。这里统一处理，两端结果一致，
而且 Windows 侧将来接到别的通道时也能复用同一份中间产物。

编码器选择（按优先级，全部本地离线）：
  a. macOS `say`（系统自带，零安装）
  b. VoiceStudio（github.com/debpalash/VoiceStudio，本地 ElevenLabs 兼容层）
  c. 任意 OpenAI 兼容 `/audio/speech`（可选，配 tts_api_base 才启用）

不做"静音兜底"：合成失败就明确报错，绝不发一条无声的语音条糊弄对方。
"""

from __future__ import annotations

import base64
import array
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

SAMPLE_RATE = 16000
BYTES_PER_SAMPLE = 2
# 微信语音条最长 60 秒。超过就截断并如实告知，而不是传一个永远播不完的文件。
MAX_SECONDS = 60
# 太短的语音（<0.6s）在微信里显示成 1″，对方根本来不及听清，不如不发。
MIN_SECONDS = 0.6
# 语速。say 的默认语速偏慢，180 更接近微信里真人的节奏。
DEFAULT_RATE = 180
# VoiceStudio 桌面版默认端口。它的 ElevenLabs 兼容层在 /elevenlabs 下。
VOICESTUDIO_DEFAULT_BASE = "http://127.0.0.1:3900/elevenlabs"

# 判定"静音"的振幅阈值（PCM16，满幅 32767）。低于它的采样点当成底噪。
# 手机麦克风底噪通常 <100，TTS 输出的数字静音是 0，取 260 比较稳。
SILENCE_AMPLITUDE = 260
# 裁剪后保留的静音余量，避免语音开头第一个字被切掉半个音头。
SILENCE_KEEP_SECONDS = 0.05

_SPEAK_LOCK = threading.Lock()
# 探测结果缓存：每次发语音都去连一次 VoiceStudio 太慢，但缓存太久会在它
# 启动/退出后判断错。5 秒足够挡住一轮连续消息。
_PROBE = {"at": 0.0, "ok": False, "base": ""}
_PROBE_TTL = 5.0


class VoiceError(RuntimeError):
    """语音合成或编码失败。调用方应该把它当"没发出去"处理。"""


def _run(args, stdin=None, timeout=60):
    try:
        return subprocess.run(
            args,
            input=stdin,
            capture_output=True,
            timeout=timeout,
        )
    except FileNotFoundError:
        raise VoiceError(f"找不到可执行文件：{args[0]}")
    except subprocess.TimeoutExpired:
        raise VoiceError(f"{os.path.basename(args[0])} 超时（{timeout}s）")


def _stderr(result):
    return (result.stderr or b"").decode("utf-8", "ignore").strip()


def ffmpeg_binary():
    """按 PATH → 仓库/常见安装位 → imageio-ffmpeg 顺序找 ffmpeg。

    launchd 与 macOS 原生 App 默认 PATH 不含 /opt/homebrew/bin 和 ~/tools/ffmpeg，
    这里一并探测，避免界面启动后找不到 ffmpeg。
    """
    found = shutil.which("ffmpeg")
    if found:
        return found
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    candidates = [
        os.path.join(here, "vendor", "ffmpeg"),
        os.path.join(os.path.expanduser("~"), "tools", "ffmpeg", "ffmpeg"),
        "/opt/homebrew/bin/ffmpeg",
        "/usr/local/bin/ffmpeg",
    ]
    for candidate in candidates:
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    try:
        import imageio_ffmpeg  # 可选依赖

        candidate = imageio_ffmpeg.get_ffmpeg_exe()
        if candidate and os.path.exists(candidate):
            return candidate
    except Exception:
        pass
    return ""


def backend_chain(cfg):
    """按优先级列出这次可以尝试的后端，最后一个是"确定能用"的兜底。

    auto 的语义是"能用的里面挑最好的"，不是"配了就假定它在跑"：
    VoiceStudio 没启动时必须能落到 say，否则用户装完配置却一个字都发不出去。
    """
    backend = str(cfg.get("tts_backend") or "auto").strip().lower()
    chain = []
    if backend in ("auto", "voicestudio") and _voicestudio_base(cfg):
        chain.append("voicestudio")
    if backend in ("auto", "say") and shutil.which("say"):
        chain.append("say")
    if backend in ("auto", "api") and str(cfg.get("tts_api_base") or "").strip():
        chain.append("api")
    return chain


def tts_available(cfg):
    """返回 (可用?, 说明)。不实际合成，只看后端在不在。"""
    backend = str(cfg.get("tts_backend") or "auto").strip().lower()
    if backend == "voicestudio" and not _voicestudio_base(cfg):
        return False, "tts_voicestudio_base 没填"
    if backend == "api":
        if not str(cfg.get("tts_api_base") or "").strip():
            return False, "tts_api_base 没填"
        if not str(cfg.get("tts_voice") or "").strip():
            return False, "tts_voice 没填"
    if backend == "say" and not shutil.which("say"):
        return False, "系统没有 say（仅 macOS 可用）"
    chain = backend_chain(cfg)
    if not chain:
        return False, "没有可用的 TTS（装 VoiceStudio，或 macOS 用 say，或配 tts_api_base）"
    labels = {
        "voicestudio": "VoiceStudio",
        "say": "macOS say",
        "api": "通用 TTS",
    }
    detail = " → ".join(labels.get(item, item) for item in chain)
    if chain[0] == "voicestudio":
        detail += "（" + _voicestudio_base(cfg) + "）"
    return True, detail


def _voicestudio_base(cfg):
    explicit = str(cfg.get("tts_voicestudio_base") or "").strip()
    if explicit:
        return explicit.rstrip("/")
    if str(cfg.get("tts_backend") or "").strip().lower() == "voicestudio":
        return VOICESTUDIO_DEFAULT_BASE
    if cfg.get("tts_voicestudio_auto", False):
        return VOICESTUDIO_DEFAULT_BASE
    return ""


def voicestudio_reachable(cfg, timeout=1.5, force=False):
    """VoiceStudio 到底在不在跑。

    「配置了地址」不等于「服务活着」。auto 模式必须实际探一下，否则没装
    VoiceStudio 的机器会一直往一个连不上的端口发请求，永远退不到 say。
    """
    base = _voicestudio_base(cfg)
    if not base:
        return False
    now = time.time()
    if (not force and _PROBE["base"] == base
            and now - _PROBE["at"] < _PROBE_TTL):
        return _PROBE["ok"]
    ok = False
    request = urllib.request.Request(
        base + "/v1/voices", headers=_voicestudio_headers(cfg)
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            ok = response.status == 200
    except Exception:
        ok = False
    _PROBE.update({"at": now, "ok": ok, "base": base})
    return ok


def _voicestudio_headers(cfg):
    headers = {"Content-Type": "application/json", "Accept": "audio/*"}
    key = str(cfg.get("tts_api_key") or "").strip()
    if key:
        # 本机请求可以不带 key；远程或 Docker 必须带，xi-api-key 是它认的头。
        headers["xi-api-key"] = key
        headers["Authorization"] = "Bearer " + key
    return headers


def list_voices(cfg, timeout=5):
    """列 VoiceStudio 里可用的音色。返回 [{id, name, ...}]，失败抛 VoiceError。"""
    base = _voicestudio_base(cfg)
    if not base:
        raise VoiceError("没有配置 VoiceStudio 地址")
    request = urllib.request.Request(base + "/v1/voices", headers=_voicestudio_headers(cfg))
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8", "ignore"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "ignore")[:160]
        raise VoiceError(f"VoiceStudio 返回 {error.code}：{detail}")
    except Exception as error:
        raise VoiceError(f"连不上 VoiceStudio（{base}）：{error}")
    voices = data.get("voices") if isinstance(data, dict) else None
    out = []
    for item in voices or []:
        if not isinstance(item, dict):
            continue
        voice_id = str(item.get("voice_id") or item.get("id") or "").strip()
        if not voice_id:
            continue
        out.append({
            "id": voice_id,
            "name": str(item.get("name") or voice_id),
            "category": str(item.get("category") or ""),
        })
    return out


def _voicestudio_to_pcm(text, cfg):
    """走 VoiceStudio 的 ElevenLabs 兼容层，直接要 16k PCM。

    直接要 PCM 而不是 mp3：省掉一次 ffmpeg 转码，没装 ffmpeg 的机器也能发语音，
    而且时长就是字节数算出来的，不会有解码器 padding 带来的 0.1s 误差。
    """
    base = _voicestudio_base(cfg)
    if not base:
        raise VoiceError("没有配置 VoiceStudio 地址")
    voice = str(cfg.get("tts_voice") or "").strip() or "default"
    model = str(cfg.get("tts_model") or "").strip() or "eleven_multilingual_v2"
    payload = {"text": text, "model_id": model}
    speed = cfg.get("tts_speed")
    try:
        speed = float(speed) if speed not in (None, "") else 0
    except (TypeError, ValueError):
        speed = 0
    if speed and 0.7 <= speed <= 1.2:
        payload["voice_settings"] = {"speed": round(speed, 2)}
    url = "%s/v1/text-to-speech/%s?output_format=pcm_16000" % (
        base,
        urllib.parse.quote(voice, safe=""),
    )
    request = urllib.request.Request(
        url,
        json.dumps(payload).encode("utf-8"),
        _voicestudio_headers(cfg),
    )
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            raw = response.read()
            ctype = str(response.headers.get("Content-Type") or "")
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8", "ignore")[:220]
        if error.code == 404:
            raise VoiceError(
                f"音色 {voice} 不存在。到 VoiceStudio 的 Voices 页复制 voice_id，"
                f"或先用 GET /v1/voices 查一下。原始响应：{body}"
            )
        raise VoiceError(f"VoiceStudio {error.code}：{body}")
    except Exception as error:
        raise VoiceError(f"连不上 VoiceStudio（{base}）：{error}")
    if not raw:
        raise VoiceError("VoiceStudio 返回空音频")
    if "json" in ctype.lower():
        # 出错时它也会带 200 返回 JSON 体，不能当成 PCM 灌进去。
        raise VoiceError("VoiceStudio 返回了 JSON 而不是音频：" + raw[:200].decode("utf-8", "ignore"))
    # 直接要的是裸 PCM，没有 ffmpeg 兜底，所以在这里裁静音。
    return _trim_silence(raw)


def _clean_text(text):
    """TTS 前的清洗。微信语音里念出「[图片]」「http://…」会非常怪。"""
    out = str(text or "")
    out = re.sub(r"```.*?```", "", out, flags=re.S)
    out = re.sub(r"https?://\S+", "链接", out)
    out = re.sub(r"\[[^\]]{0,12}\]", "", out)
    out = re.sub(r"[*_`#>|~]+", "", out)
    out = re.sub(r"\s+", " ", out).strip()
    return out


# 情绪 → 语速系数。数值来自实测：微信里真人激动时确实偏快，低落时明显拖。
# 只调语速不调音高，是因为当前后端里只有 say 能改音高，VoiceStudio 的
# 兼容层只暴露 speed；两边行为一致比"某一边更好"更重要。
EMOTION_RATE = {
    "HAPPY": 1.08,
    "SURPRISED": 1.06,
    "ANGRY": 1.12,
    "SAD": 0.92,
    "FEARFUL": 1.05,
    "DISGUSTED": 0.97,
    "NEUTRAL": 1.0,
}


def emotion_speed(emotion, base=1.0):
    """按对方情绪给一个语速。未知情绪原样返回，不做猜测。"""
    factor = EMOTION_RATE.get(str(emotion or "").upper())
    if not factor:
        return base
    try:
        base = float(base or 1.0)
    except (TypeError, ValueError):
        base = 1.0
    return max(0.7, min(1.2, round(base * factor, 2)))


def _say_to_wav(text, path, voice="", rate=DEFAULT_RATE):
    args = ["say", "-o", path, "--data-format=LEI16@16000"]
    voice = str(voice or "").strip()
    if voice:
        args += ["-v", voice]
    if rate:
        args += ["-r", str(max(90, min(400, int(rate))))]
    args.append(text)
    result = _run(args, timeout=120)
    if result.returncode != 0 or not os.path.exists(path):
        raise VoiceError("say 合成失败：" + (_stderr(result)[-200:] or "未知错误"))


def _api_to_audio(text, path, cfg):
    import json
    import urllib.error
    import urllib.request

    base = str(cfg.get("tts_api_base") or "").strip().rstrip("/")
    key = str(cfg.get("tts_api_key") or "").strip()
    model = str(cfg.get("tts_model") or "").strip()
    voice = str(cfg.get("tts_voice") or "").strip()
    payload = {
        "model": model or "tts-1",
        "input": text,
        "voice": voice,
        "response_format": "wav",
    }
    request = urllib.request.Request(
        base + "/audio/speech",
        json.dumps(payload).encode("utf-8"),
        {
            "Content-Type": "application/json",
            "Authorization": "Bearer " + key,
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            data = response.read()
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "ignore")[:200]
        raise VoiceError(f"TTS 接口 {error.code}：{detail}")
    except Exception as error:
        raise VoiceError(f"TTS 接口不可用：{error}")
    if not data:
        raise VoiceError("TTS 接口返回空音频")
    with open(path, "wb") as handle:
        handle.write(data)


def _to_pcm(audio_path, workdir):
    """任意音频 → 16k 单声道 PCM。顺便做静音裁剪，去掉 TTS 的头尾空白。"""
    binary = ffmpeg_binary()
    if not binary:
        raise VoiceError("没有 ffmpeg，无法统一音频格式（brew install ffmpeg）")
    out = os.path.join(workdir, "voice.pcm")
    result = _run(
        [
            binary, "-y", "-i", audio_path,
            "-af",
            "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.08,"
            "areverse,silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.08,areverse",
            "-f", "s16le", "-ar", str(SAMPLE_RATE), "-ac", "1",
            out,
        ],
        timeout=120,
    )
    if result.returncode != 0 or not os.path.exists(out):
        raise VoiceError("音频转码失败：" + (_stderr(result)[-200:] or "未知错误"))
    with open(out, "rb") as handle:
        pcm = handle.read()
    if not pcm:
        raise VoiceError("转码后是空音频")
    return pcm


def _render(spoken, cfg, voice, workdir=None):
    """按 backend_chain 顺序尝试，第一个成功的胜出。

    记录每个后端失败的原因：全部失败时把它们一起报出来，用户才知道到底是
    VoiceStudio 没开、还是 say 不可用，而不是只看到最后一条"通用 TTS 没配"。
    """
    chain = backend_chain(cfg)
    if not chain:
        _, detail = tts_available(cfg)
        raise VoiceError(detail)
    problems = []
    for backend in chain:
        try:
            if backend == "voicestudio":
                if not voicestudio_reachable(cfg):
                    problems.append("VoiceStudio 连不上（%s）" % _voicestudio_base(cfg))
                    continue
                with _SPEAK_LOCK:
                    return _voicestudio_to_pcm(spoken, cfg), "voicestudio"
            if backend == "say":
                with _SPEAK_LOCK:
                    return _say_pcm(spoken, cfg, voice, workdir), "say"
            if backend == "api":
                with _SPEAK_LOCK:
                    return _api_pcm(spoken, cfg, workdir), "api"
        except VoiceError as error:
            problems.append("%s: %s" % (backend, error))
        except Exception as error:
            problems.append("%s: %s: %s" % (backend, type(error).__name__, error))
    raise VoiceError("所有 TTS 后端都失败了 — " + "；".join(problems))


def _tmpdir(workdir):
    path = workdir or tempfile.mkdtemp(prefix="wxbot-tts-")
    os.makedirs(path, exist_ok=True)
    return path, workdir is None


def _say_pcm(spoken, cfg, voice, workdir=None):
    tmpdir, owned = _tmpdir(workdir)
    src = os.path.join(tmpdir, "tts_source.wav")
    try:
        _say_to_wav(
            spoken,
            src,
            voice=voice or cfg.get("tts_say_voice") or "",
            rate=cfg.get("tts_rate") or DEFAULT_RATE,
        )
        return _to_pcm(src, tmpdir)
    finally:
        _cleanup(src, tmpdir, owned)


def _api_pcm(spoken, cfg, workdir=None):
    tmpdir, owned = _tmpdir(workdir)
    src = os.path.join(tmpdir, "tts_source.wav")
    try:
        _api_to_audio(spoken, src, cfg)
        return _to_pcm(src, tmpdir)
    finally:
        _cleanup(src, tmpdir, owned)


def _cleanup(src, tmpdir, owned):
    try:
        os.unlink(src)
    except OSError:
        pass
    if owned:
        shutil.rmtree(tmpdir, ignore_errors=True)


def duration_of(pcm):
    total = len(pcm) // BYTES_PER_SAMPLE
    return total / float(SAMPLE_RATE)


def _samples(pcm):
    data = array.array("h")
    # 奇数长度说明不是完整 PCM16（上游截断/编码错误），丢掉最后一个字节。
    data.frombytes(pcm[: len(pcm) - (len(pcm) % BYTES_PER_SAMPLE)])
    if sys.byteorder == "big":
        data.byteswap()
    return data


def _trim_silence(pcm):
    """裁掉首尾静音。

    VoiceStudio 返回的 PCM 常带 0.3–1s 的尾部静音，微信气泡上的时长是按
    我们声明的秒数画的，不裁就会显示成「7″」但实际只有 4 秒有声，对方会以为
    语音卡住了。say 走 ffmpeg 时已经裁过，这里主要给 VoiceStudio 用。
    """
    data = _samples(pcm)
    if not data:
        return pcm
    keep = int(SAMPLE_RATE * SILENCE_KEEP_SECONDS)
    first = None
    for index, value in enumerate(data):
        if abs(value) >= SILENCE_AMPLITUDE:
            first = index
            break
    if first is None:
        raise VoiceError("TTS 输出是静音，检查音色或后端是否正常")
    last = first
    for index in range(len(data) - 1, first, -1):
        if abs(data[index]) >= SILENCE_AMPLITUDE:
            last = index
            break
    start = max(0, first - keep)
    end = min(len(data), last + keep + 1)
    if end - start < MIN_SECONDS * SAMPLE_RATE:
        raise VoiceError("TTS 输出有效语音太短，改发文字更合适")
    return data[start:end].tobytes()


def _cut_at_pause(pcm, max_seconds=MAX_SECONDS):
    """超过时长上限时，优先切在停顿处，而不是把半个字劈开。

    60s 是微信语音条的硬上限。硬截断经常正好落在某个字的中间，听起来像
    音频坏了；从上限往前找一段低能量窗口（字与字之间的气口）再切，至少
    听感上是一句话说完。
    """
    limit = int(max_seconds * SAMPLE_RATE)
    data = _samples(pcm)
    if len(data) <= limit:
        return pcm, False
    window = max(1, int(SAMPLE_RATE * 0.02))
    # 至少留 1 秒，别切出一段几乎没内容的语音。
    floor = max(window * 2, int(SAMPLE_RATE * 1.0))
    end = limit
    while end > floor:
        chunk = data[end - window:end]
        peak = max(abs(value) for value in chunk) if chunk else 0
        if peak < SILENCE_AMPLITUDE * 2:
            return data[:end].tobytes(), True
        end -= window
    return data[:limit].tobytes(), True


def synthesize(text, cfg, voice="", workdir=None):
    """文字 → 语音。返回 dict(base64, seconds, samples, cache_key, backend)。"""
    spoken = _clean_text(text)
    if not spoken:
        raise VoiceError("清洗后没有可朗读的内容")
    ok, detail = tts_available(cfg)
    if not ok:
        raise VoiceError(detail)

    pcm, used = _render(spoken, cfg, voice, workdir)

    truncated = False
    if duration_of(pcm) > MAX_SECONDS:
        pcm, truncated = _cut_at_pause(pcm, MAX_SECONDS)
    seconds = duration_of(pcm)
    if seconds < MIN_SECONDS:
        raise VoiceError(f"语音只有 {seconds:.2f}s，太短了，改发文字更合适")

    digest = hashlib.sha1(pcm).hexdigest()[:16]
    return {
        "base64": base64.b64encode(pcm).decode("ascii"),
        "seconds": round(seconds, 2),
        "samples": len(pcm) // BYTES_PER_SAMPLE,
        "cache_key": digest,
        "backend": used,
        "truncated": truncated,
        "spoken": spoken,
    }


def wav_header(pcm, sample_rate=SAMPLE_RATE):
    """给测试和调试用：把裸 PCM 包成可播放的 WAV。"""
    channels = 1
    bits = 16
    byte_rate = sample_rate * channels * bits // 8
    block_align = channels * bits // 8
    header = b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVE"
    header += b"fmt " + struct.pack(
        "<IHHIIHH", 16, 1, channels, sample_rate, byte_rate, block_align, bits
    )
    header += b"data" + struct.pack("<I", len(pcm))
    return header + pcm
