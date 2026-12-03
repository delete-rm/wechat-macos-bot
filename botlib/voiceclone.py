"""音色克隆：把一段录音变成 VoiceStudio 里可用的 voice_id。

两条入口：

  1. GUI 上传音频文件（mp3/m4a/wav/ogg/amr/视频都行，交给 ffmpeg 解码）
  2. 微信里收到的语音（onebot 已把 SILK 转成 mp3 落在 audio/）

共同点是**先本地体检再上传**。克隆模型对参考音很挑剔：太短学不出音色，
全静音会克隆出一条哑巴，超过 60 秒既慢又容易把环境噪声一起学进去。
本地先量一遍（时长、有声占比、峰值），不合格就当场告诉用户哪里不行，
比上传后等 VoiceStudio 报一个看不懂的错再回头排查强得多。

为什么不做"自动截取最像人声的一段"：参考音里常有"喂？听得到吗"这种
试音和长停顿，自动剪枝很容易把音头剪掉，反而克隆得更差。宁可拒绝并
让用户重录，也不悄悄产出一个坏音色。
"""

from __future__ import annotations

import array
import base64
import json
import os
import struct
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import uuid

from . import voiceout

# 参考音上下限。VoiceStudio 单参考音克隆，8–30 秒最稳：
# 低于 5 秒学不出音色，高于 60 秒既慢又容易混进噪声。
MIN_SECONDS = 5.0
MAX_SECONDS = 60.0
# 有声帧占比低于这个值，基本是空录音或全程静音。
MIN_VOICED_RATIO = 0.08
# 峰值太低说明录音电平过小，克隆出来会又闷又轻。
MIN_PEAK = 800
# 单个上传文件上限。一分钟 16k 单声道 PCM 才 2MB，留足原始格式的余量。
MAX_UPLOAD_BYTES = 40 * 1024 * 1024

ALLOWED_SUFFIXES = {
    ".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus",
    ".amr", ".silk", ".wma", ".mp4", ".mov", ".mkv", ".webm",
}


class CloneError(RuntimeError):
    """克隆失败。消息直接展示给用户，所以要写人话。"""


def inspect_audio(path):
    """量一段音频：时长、有声占比、峰值。返回 dict 或抛 CloneError。"""
    if not path or not os.path.isfile(path):
        raise CloneError("音频文件不存在")
    size = os.path.getsize(path)
    if size == 0:
        raise CloneError("音频是空文件")
    if size > MAX_UPLOAD_BYTES:
        raise CloneError(
            "音频超过 %d MB，先剪一段 10–30 秒的再传" % (MAX_UPLOAD_BYTES // 1024 // 1024)
        )
    binary = voiceout.ffmpeg_binary()
    if not binary:
        raise CloneError("没有 ffmpeg，无法读取音频（brew install ffmpeg）")
    result = voiceout._run(
        [
            binary, "-v", "error", "-i", path,
            "-f", "s16le", "-acodec", "pcm_s16le",
            "-ar", str(voiceout.SAMPLE_RATE), "-ac", "1", "pipe:1",
        ],
        timeout=120,
    )
    if result.returncode != 0:
        detail = (result.stderr or b"").decode("utf-8", "ignore").strip()[-200:]
        raise CloneError("解不开这个音频：" + (detail or "格式不支持"))
    pcm = result.stdout or b""
    if len(pcm) < voiceout.BYTES_PER_SAMPLE * 100:
        raise CloneError("音频太短，几乎听不到内容")
    samples = array.array("h")
    samples.frombytes(pcm[: len(pcm) - (len(pcm) % 2)])
    if sys.byteorder == "big":
        samples.byteswap()

    frame = max(1, int(voiceout.SAMPLE_RATE * 0.02))
    voiced = 0
    total_frames = 0
    peak = 0
    for start in range(0, len(samples) - frame + 1, frame):
        chunk = samples[start:start + frame]
        local_peak = max(abs(value) for value in chunk)
        peak = max(peak, local_peak)
        if local_peak >= voiceout.SILENCE_AMPLITUDE * 2:
            voiced += 1
        total_frames += 1
    seconds = len(samples) / float(voiceout.SAMPLE_RATE)
    ratio = (voiced / total_frames) if total_frames else 0.0
    return {
        "seconds": round(seconds, 2),
        "voiced_ratio": round(ratio, 3),
        "peak": peak,
        "bytes": size,
    }


def _judge(info):
    """把体检结果翻译成"能不能拿来克隆"，返回问题列表（空 = 可以）。"""
    problems = []
    if info["seconds"] < MIN_SECONDS:
        problems.append(
            "只有 %.1f 秒，太短了（至少要 %d 秒，10–30 秒最好）"
            % (info["seconds"], int(MIN_SECONDS))
        )
    if info["seconds"] > MAX_SECONDS:
        problems.append(
            "有 %.0f 秒，太长了（剪到 %d 秒以内，环境噪声会一起被学进去）"
            % (info["seconds"], int(MAX_SECONDS))
        )
    if info["voiced_ratio"] < MIN_VOICED_RATIO:
        problems.append("大部分是静音（有声只占 %.0f%%），换一段有人在说话的录音" % (info["voiced_ratio"] * 100))
    if info["peak"] < MIN_PEAK:
        problems.append("音量太小（峰值 %d），录音电平太低会克隆出很闷的声音" % info["peak"])
    return problems


def normalize_for_clone(path, workdir=None):
    """把任意格式转成 16k 单声道 WAV，克隆接口对格式最宽容。"""
    tmpdir = workdir or tempfile.mkdtemp(prefix="wxbot-clone-")
    out = os.path.join(tmpdir, "reference.wav")
    binary = voiceout.ffmpeg_binary()
    if not binary:
        raise CloneError("没有 ffmpeg，无法处理音频")
    result = voiceout._run(
        [
            binary, "-y", "-v", "error", "-i", path,
            "-ac", "1", "-ar", str(voiceout.SAMPLE_RATE),
            "-acodec", "pcm_s16le", out,
        ],
        timeout=180,
    )
    if result.returncode != 0 or not os.path.exists(out):
        detail = (result.stderr or b"").decode("utf-8", "ignore").strip()[-200:]
        raise CloneError("音频转码失败：" + (detail or "未知错误"))
    return out, tmpdir


def preview_wav(path):
    """把一段样本转成浏览器能直接播的 WAV bytes。

    GUI 里"先听再克隆"用：微信语音是 SILK 转出来的 mp3，浏览器能播 mp3，
    但样本可能是 amr/opus（Safari 不认），统一转成 WAV 最省心。
    """
    wav_path, tmpdir = normalize_for_clone(path)
    try:
        with open(wav_path, "rb") as handle:
            return handle.read()
    finally:
        try:
            os.unlink(wav_path)
        except OSError:
            pass
        try:
            os.rmdir(tmpdir)
        except OSError:
            pass


def speaking_rate(info, transcript):
    """从一段语音估对方说话多快（字/秒）。

    用转写字数除以有声时长，而不是总时长：微信语音前后常带按压延迟的空白，
    用总时长会把所有人都算成慢语速。转写为空或太短就不估，返回 None。
    """
    text = "".join(str(transcript or "").split())
    if len(text) < 4:
        return None
    try:
        seconds = float((info or {}).get("seconds") or 0)
        ratio = float((info or {}).get("voiced_ratio") or 0)
    except (TypeError, ValueError):
        return None
    voiced = seconds * max(0.2, ratio)
    if voiced <= 0.5:
        return None
    return len(text) / voiced


def similarity_score(reference_pcm, generated_pcm, cfg=None, root="."):
    """用声纹向量算"克隆出来的声音"和参考音像不像。

    为什么不在克隆时就算：克隆本身已经够慢，用户更关心"能不能出声"。
    这个评分是事后自检——给 GUI 一个 0–1 的数字，比让用户反复试听主观
    判断更靠谱。没有声纹模型时返回 None，不硬凑一个假分数。

    输入是 PCM 而不是文件：clone_voice 手里已经有合成结果的字节，
    再落一次盘纯属浪费。
    """
    from . import voiceprint

    if not voiceprint.available(root):
        return None
    import tempfile

    workdir = tempfile.mkdtemp(prefix="wxbot-voice-score-")
    try:
        paths = []
        for label, pcm in (("ref", reference_pcm), ("gen", generated_pcm)):
            path = os.path.join(workdir, label + ".wav")
            with open(path, "wb") as handle:
                handle.write(voiceout.wav_header(pcm))
            paths.append(path)
        ref = voiceprint.embed(cfg or {}, paths[0], root)
        gen = voiceprint.embed(cfg or {}, paths[1], root)
        return round(voiceprint.cosine(ref, gen), 3)
    except Exception:
        return None
    finally:
        import shutil

        shutil.rmtree(workdir, ignore_errors=True)


def _multipart(fields, files):
    """手写 multipart/form-data。标准库没有现成的，为一次上传引依赖不值得。"""
    boundary = "----wxbot" + uuid.uuid4().hex
    chunks = []
    for name, value in fields.items():
        chunks.append(
            ("--%s\r\n" % boundary).encode()
            + ('Content-Disposition: form-data; name="%s"\r\n\r\n' % name).encode()
            + str(value).encode("utf-8")
            + b"\r\n"
        )
    for name, filename, content_type, data in files:
        chunks.append(
            ("--%s\r\n" % boundary).encode()
            + (
                'Content-Disposition: form-data; name="%s"; filename="%s"\r\n'
                % (name, filename)
            ).encode("utf-8")
            + ("Content-Type: %s\r\n\r\n" % content_type).encode()
            + data
            + b"\r\n"
        )
    chunks.append(("--%s--\r\n" % boundary).encode())
    return b"".join(chunks), "multipart/form-data; boundary=" + boundary


def clone_voice(cfg, path, name, language="zh"):
    """把 path 这段录音克隆成 VoiceStudio 音色，返回 dict(voice_id, name, info)。

    上传前后各校验一次：
      - 上传前本地量时长/有声占比，不合格直接拒绝（省一次几十秒的上传推理）
      - 上传后用新 voice_id 合成一句短问候，确认它真的能出声

    第二条很关键：VoiceStudio 对参考音的接受度比它自己的体检宽松，
    偶尔会接受一段以静音为主的录音并建出一个只能输出噪声的音色。用户拿到
    这种 voice_id，要到真正发消息时才发现是哑巴。这里当场试一句，
    失败就明确说"克隆出来的音色不能出声"，而不是静默留一个坏音色。
    """
    name = str(name or "").strip()
    if not name:
        raise CloneError("给这个音色起个名字")
    if len(name) > 40:
        name = name[:40]
    base = voiceout._voicestudio_base(cfg)
    if not base:
        raise CloneError("没有配置 VoiceStudio 地址（语音条 → VoiceStudio 地址）")
    if not voiceout.voicestudio_reachable(cfg, force=True):
        raise CloneError("连不上 VoiceStudio（%s），先把它启动起来" % base)

    info = inspect_audio(path)
    problems = _judge(info)
    if problems:
        raise CloneError("；".join(problems))

    wav_path, tmpdir = normalize_for_clone(path)
    reference_pcm = b""
    try:
        with open(wav_path, "rb") as handle:
            audio = handle.read()
        # 评分要用原始参考音，必须在临时 wav 被删之前读出来。
        # audio 是完整的 WAV（带 44 字节头），similarity_score 会自己包 WAV，
        # 所以这里剥掉头，只留裸 PCM。
        reference_pcm = audio[44:] if audio[:4] == b"RIFF" else audio
        fields = {
            "name": name,
            "labels": json.dumps({"language": language or "zh"}, ensure_ascii=False),
            "remove_background_noise": "true",
        }
        body, content_type = _multipart(
            fields,
            [("files", "reference.wav", "audio/wav", audio)],
        )
    finally:
        try:
            os.unlink(wav_path)
        except OSError:
            pass
        try:
            os.rmdir(tmpdir)
        except OSError:
            pass

    endpoint = base + "/v1/voices/add"
    headers = voiceout._voicestudio_headers(cfg)
    headers["Content-Type"] = content_type
    request = urllib.request.Request(endpoint, body, headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            raw = response.read()
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "ignore")[:300]
        raise CloneError("VoiceStudio 拒绝了这个音色（%s）：%s" % (error.code, detail))
    except Exception as error:
        raise CloneError("上传到 VoiceStudio 失败：%s" % error)
    try:
        data = json.loads(raw.decode("utf-8", "ignore"))
    except ValueError:
        raise CloneError("VoiceStudio 返回了无法解析的内容：" + raw[:200].decode("utf-8", "ignore"))
    voice_id = str((data or {}).get("voice_id") or "").strip()
    if not voice_id:
        raise CloneError("VoiceStudio 没有返回 voice_id：" + json.dumps(data, ensure_ascii=False)[:200])

    # 试一句，确认这个音色真的能出声，而不是一条哑巴。
    try:
        probe = voiceout.synthesize(
            "你好，我是刚克隆好的声音。",
            dict(cfg, tts_backend="voicestudio", tts_voice=voice_id),
        )
    except voiceout.VoiceError as error:
        # 音色已建但不可用：明确告知，并给出删除它的地址，不留垃圾。
        raise CloneError(
            "音色 %s 已创建，但试用失败（%s）。到 VoiceStudio 删掉它，换一段更干净的录音重试。"
            % (voice_id, error)
        )
    return {
        "voice_id": voice_id,
        "name": name,
        "info": info,
        "probe_seconds": probe["seconds"],
        "similarity": similarity_score(
            reference_pcm,
            base64.b64decode(probe["base64"]),
            cfg,
            root=".",
        ),
    }


def delete_voice(cfg, voice_id):
    """删掉一个克隆音色。用于"克隆坏了要清理"和 GUI 的删除按钮。"""
    voice_id = str(voice_id or "").strip()
    if not voice_id or voice_id == "default":
        raise CloneError("不能删除 default 音色")
    base = voiceout._voicestudio_base(cfg)
    if not base:
        raise CloneError("没有配置 VoiceStudio 地址")
    url = base + "/v1/voices/" + urllib.parse.quote(voice_id, safe="")
    request = urllib.request.Request(url, headers=voiceout._voicestudio_headers(cfg), method="DELETE")
    try:
        with urllib.request.urlopen(request, timeout=30):
            return True
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "ignore")[:200]
        raise CloneError("删除失败（%s）：%s" % (error.code, detail))
    except Exception as error:
        raise CloneError("删除失败：%s" % error)


def wechat_voice_samples(limit=50, root="."):
    """列出 onebot 收到并存下来的微信语音文件，最新的在前。

    onebot 的 Go 侧把每条语音转成 mp3 放在可执行文件旁边的 audio/ 目录，
    文件名是 `<随机数>_<秒级时间戳>.mp3`。这里按时间戳排序，GUI 里显示成
    "2 分钟前 · 4 秒"这种人类可读的形式。
    """
    audio_dir = os.path.join(root, "onebot_release", "onebot", "audio")
    if not os.path.isdir(audio_dir):
        return []
    found = []
    try:
        names = os.listdir(audio_dir)
    except OSError:
        return []
    for filename in names:
        suffix = os.path.splitext(filename)[1].lower()
        if suffix not in ALLOWED_SUFFIXES:
            continue
        path = os.path.join(audio_dir, filename)
        try:
            stat = os.stat(path)
        except OSError:
            continue
        if stat.st_size == 0:
            continue
        found.append({
            "path": path,
            "name": filename,
            "bytes": stat.st_size,
            "mtime": stat.st_mtime,
        })
    found.sort(key=lambda item: item["mtime"], reverse=True)
    return found[: max(1, int(limit))]
