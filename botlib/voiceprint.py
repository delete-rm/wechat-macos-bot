"""声纹：认出群里"这条语音是谁说的"。

为什么值得做：群聊里三个人连着发语音，转写出来是三段没有主语的文字
（"我晚点到""我也要""＋1"），模型根本分不清谁是谁。声纹把每段语音绑回
一个说话人，提示词就能写成"阿明（语音）：我晚点到"，歧义立刻消失。

模型：sherpa-onnx 的 3D-Speaker ERes2Net（中文，16k，512 维）。
约 38MB，首次用到时下载，之后离线。和 SenseVoice 共用 vendor/python 里的
运行时，不增加依赖。

识别不是"认名字"，而是"聚类 + 挂名字"：每段语音算一个 embedding，和已注册
的声纹比对，余弦相似度超过阈值就算同一个人；没超过就当新说话人，先在会话内
临时编号，等用户确认后再命名。

为什么阈值要保守：宁可多出一个"未知说话人 2"，也不能把阿明的话安到小美
头上——后者会直接污染记忆和人设。默认 0.68，合成语音实测同一人 0.80–0.98、不同人 0.44–0.66；
真人录音会更离散，所以可在 GUI 里按需微调。
"""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.request

from . import speech

MODEL_NAME = "3dspeaker_speech_eres2net_base_sv_zh-cn_3dspeaker_16k.onnx"
MODEL_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
    "speaker-recongition-models/" + MODEL_NAME
)
MODEL_BYTES = 39_593_762

# 判定"同一个人"的余弦相似度下限。保守：宁可多标一个未知人，也不能张冠李戴。
DEFAULT_THRESHOLD = 0.68
# 一次注册至少要几秒语音，太短的特征不稳。
MIN_ENROLL_SECONDS = 3.0
MAX_PROFILES = 200

_LOCK = threading.Lock()
_EXTRACTOR = None
_FAILED = False
_FAIL_REASON = ""
_DOWNLOADING = threading.Lock()


class VoiceprintError(RuntimeError):
    pass


def model_path(root):
    return os.path.join(root, "vendor", "models", MODEL_NAME)


def available(root):
    """声纹能力是否可用。只检查文件存在，不做下载。"""
    return os.path.isfile(model_path(root))


def supported(cfg, root):
    return bool(cfg.get("voiceprint", True)) and available(root)


def download_model(root, log=None):
    """下载声纹模型。失败抛 VoiceprintError，调用方展示原因。"""
    target = model_path(root)
    if os.path.isfile(target) and os.path.getsize(target) > 1_000_000:
        return target
    with _DOWNLOADING:
        if os.path.isfile(target) and os.path.getsize(target) > 1_000_000:
            return target
        os.makedirs(os.path.dirname(target), exist_ok=True)
        tmp = target + ".part"
        try:
            request = urllib.request.Request(MODEL_URL, headers={"User-Agent": "wxbot"})
            with urllib.request.urlopen(request, timeout=300) as response, open(tmp, "wb") as out:
                while True:
                    chunk = response.read(256 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
        except Exception as error:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise VoiceprintError("下载声纹模型失败：%s" % error)
        size = os.path.getsize(tmp) if os.path.exists(tmp) else 0
        if size < 1_000_000:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise VoiceprintError("下载到的声纹模型不完整（%d 字节）" % size)
        os.replace(tmp, target)
        if log:
            log("[voiceprint] 已下载声纹模型（%.1f MB）" % (size / 1024 / 1024))
        return target


def _extractor(root, threads=2):
    global _EXTRACTOR, _FAILED, _FAIL_REASON
    if _EXTRACTOR is not None:
        return _EXTRACTOR, None
    if _FAILED:
        return None, _FAIL_REASON
    with _LOCK:
        if _EXTRACTOR is not None:
            return _EXTRACTOR, None
        path = model_path(root)
        if not os.path.isfile(path):
            _FAILED = True
            _FAIL_REASON = "声纹模型未下载"
            return None, _FAIL_REASON
        try:
            import sherpa_onnx

            config = sherpa_onnx.SpeakerEmbeddingExtractorConfig(
                model=path, num_threads=int(threads)
            )
            _EXTRACTOR = sherpa_onnx.SpeakerEmbeddingExtractor(config)
        except Exception as error:
            _FAILED = True
            _FAIL_REASON = "%s: %s" % (type(error).__name__, error)
            return None, _FAIL_REASON
        return _EXTRACTOR, None


def embed(cfg, path, root="."):
    """算一段音频的声纹向量，返回 list[float]；失败抛 VoiceprintError。"""
    extractor, error = _extractor(root, cfg.get("voice_num_threads", 2))
    if extractor is None:
        raise VoiceprintError(error or "声纹模型不可用")
    import shutil
    import tempfile

    import numpy as np

    workdir = tempfile.mkdtemp(prefix="wxbot-spk-")
    wav_path = os.path.join(workdir, "in.wav")
    try:
        speech.to_wav(path, wav_path)
        samples, rate = speech.read_wav(wav_path)
        if len(samples) < rate * MIN_ENROLL_SECONDS * 0.6:
            raise VoiceprintError("语音太短，至少需要 %d 秒才能认出是谁" % int(MIN_ENROLL_SECONDS))
        stream = extractor.create_stream()
        stream.accept_waveform(rate, samples)
        stream.input_finished()
        vector = np.asarray(extractor.compute(stream), dtype="float32")
        norm = float(np.linalg.norm(vector))
        if norm <= 0:
            raise VoiceprintError("声纹向量无效")
        return (vector / norm).tolist()
    except VoiceprintError:
        raise
    except Exception as error:
        raise VoiceprintError("%s: %s" % (type(error).__name__, error))
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def cosine(a, b):
    if not a or not b or len(a) != len(b):
        return 0.0
    return float(sum(x * y for x, y in zip(a, b)))


class VoiceBook:
    """声纹库：name -> embedding。存本地 JSON，不上传。"""

    def __init__(self, path):
        self.path = path
        self._lock = threading.RLock()
        self._mtime = None
        self._data = {}

    def _refresh(self):
        with self._lock:
            try:
                mtime = os.path.getmtime(self.path)
            except OSError:
                self._data = {}
                self._mtime = None
                return self._data
            if mtime == self._mtime:
                return self._data
            try:
                with open(self.path, encoding="utf-8") as handle:
                    raw = json.load(handle)
            except (OSError, ValueError):
                raw = {}
            data = {}
            if isinstance(raw, dict):
                for name, value in raw.items():
                    if not isinstance(value, dict):
                        continue
                    vector = value.get("embedding")
                    if not isinstance(vector, list) or not vector:
                        continue
                    data[str(name)] = {
                        "embedding": [float(x) for x in vector],
                        "wxid": str(value.get("wxid") or ""),
                        "updated": value.get("updated") or 0,
                    }
            self._data = data
            self._mtime = mtime
            return self._data

    def items(self):
        return dict(self._refresh())

    def names(self):
        return sorted(self._refresh())

    def embed(self, cfg, path, root="."):
        """给这个声纹库算一段音频的向量（转调模块级 embed，方便调用方只传库）。"""
        return embed(cfg, path, root)

    def enroll(self, name, embedding, wxid=""):
        name = str(name or "").strip()[:40]
        if not name:
            raise ValueError("先给这个声音起个名字")
        if not embedding:
            raise ValueError("声纹向量为空")
        with self._lock:
            data = dict(self._refresh())
            if name not in data and len(data) >= MAX_PROFILES:
                raise ValueError("最多注册 %d 个人" % MAX_PROFILES)
            data[name] = {
                "embedding": [float(x) for x in embedding],
                "wxid": str(wxid or ""),
                "updated": int(time.time()),
            }
            self._write(data)
            return data[name]

    def remove(self, name):
        with self._lock:
            data = dict(self._refresh())
            existed = data.pop(str(name or ""), None) is not None
            if existed:
                self._write(data)
            return existed

    def identify(self, embedding, threshold=DEFAULT_THRESHOLD):
        """返回 (name, score)。没人超过阈值时 name 为空。"""
        best_name, best_score = "", 0.0
        for name, value in self._refresh().items():
            score = cosine(embedding, value["embedding"])
            if score > best_score:
                best_name, best_score = name, score
        if best_score < threshold:
            return "", best_score
        return best_name, best_score

    def _write(self, data):
        directory = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(directory, mode=0o700, exist_ok=True)
        tmp = "%s.%d.tmp" % (self.path, os.getpid())
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False)
        os.replace(tmp, self.path)
        try:
            self._mtime = os.path.getmtime(self.path)
        except OSError:
            self._mtime = None
        self._data = data
