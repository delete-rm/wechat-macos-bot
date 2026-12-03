"""OCR 结果缓存：同一张图只识别一次。

群里同一张截图经常被转来转去，或者有人先问「这写的什么」、过一会儿又问
「单号多少」。Vision OCR 本身不慢，但每问一次都要重新跑一遍解码 + 识别，
在旧机器上能到一两秒。

这里按文件内容的 sha1 缓存纯文本，命中就直接返回：

  - 只缓存成功识别出的非空文本，失败不缓存，下次还能重试；
  - 文件内容变了 sha1 就变，不会串图；
  - 有 TTL 和总条数上限，缓存不会无限长；
  - 缓存里只有图上的文字，不存图片本身，也不上传任何地方。
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time

MAX_FILES = 400
TTL_SECONDS = 30 * 86400


def digest_file(path):
    try:
        hasher = hashlib.sha1()
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 256), b""):
                hasher.update(chunk)
        return hasher.hexdigest()
    except OSError:
        return ""


class OcrCache:
    def __init__(self, root, *, max_files=MAX_FILES, ttl_seconds=TTL_SECONDS):
        self.root = str(root)
        self.max_files = int(max_files)
        self.ttl_seconds = int(ttl_seconds)
        self.lock = threading.RLock()
        self.hits = 0
        self.misses = 0

    def _path(self, key):
        return os.path.join(self.root, key[:2], key + ".json")

    def get(self, key, now=None):
        now = time.time() if now is None else float(now)
        try:
            with open(self._path(key), encoding="utf-8") as handle:
                data = json.load(handle)
            if now - float(data.get("at") or 0) > self.ttl_seconds:
                return ""
            return str(data.get("text") or "")
        except (OSError, ValueError):
            return ""

    def put(self, key, text, now=None):
        now = time.time() if now is None else float(now)
        body = str(text or "").strip()
        if not key or not body:
            return
        path = self._path(key)
        try:
            os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
            temp = path + ".tmp"
            with open(temp, "w", encoding="utf-8") as handle:
                json.dump({"text": body[:8000], "at": now}, handle, ensure_ascii=False)
            os.replace(temp, path)
        except OSError:
            return
        if self.misses % 50 == 0:
            self.prune(now)

    def prune(self, now=None):
        """按 TTL 和条数清理，失败静默——缓存只是加速，不该影响主流程。"""
        now = time.time() if now is None else float(now)
        rows = []
        try:
            for name in os.listdir(self.root):
                folder = os.path.join(self.root, name)
                if not os.path.isdir(folder):
                    continue
                for entry in os.listdir(folder):
                    if not entry.endswith(".json"):
                        continue
                    path = os.path.join(folder, entry)
                    try:
                        rows.append((os.path.getmtime(path), path))
                    except OSError:
                        continue
        except OSError:
            return
        rows.sort(reverse=True)
        for index, (mtime, path) in enumerate(rows):
            if index < self.max_files and now - mtime <= self.ttl_seconds:
                continue
            try:
                os.unlink(path)
            except OSError:
                pass

    def text(self, path, vision):
        """有缓存用缓存，没有就跑 OCR。返回 (text, error)。"""
        key = digest_file(path)
        if key:
            cached = self.get(key)
            if cached:
                self.hits += 1
                return cached, None
        self.misses += 1
        text, error = vision.ocr_text(path)
        if text and key and not error:
            self.put(key, text)
        return text, error
