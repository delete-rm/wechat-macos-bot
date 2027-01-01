"""表情包词典：同一张表情只让模型看一次，之后用一句说明代替图片。

为什么需要：群聊里同一批梗图会被反复发。每轮都把图片塞进上下文既费 token，
也会让模型把注意力放在图上而不是正在聊的事。所以第一次看到时让模型描述一句
（"猫捂脸，表示无语"），存进本地 JSON；之后遇到同一张只用这句话。

身份怎么定：微信的 emoji XML 里带 md5，这是最稳的；没有 md5 时退化成文件内容
的哈希。文件名不能用——onebot 每次下载都会生成新的随机名字。
"""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
import threading
import urllib.error
import urllib.request

MAX_ENTRIES = 400
_ATTR = re.compile(r'([a-z0-9_]+)="([^"]*)"', re.I)


def parse_emoji_attrs(text):
    """取出整个 <emoji ...> 标签的属性表（含 cdnurl/aeskey/len）。

    parse_emoji_xml 只挑几项元数据；这里要的是能真正去下载图片的字段，
    所以单独返回一份原始属性。属性值里有 HTML 实体（&amp;），要还原。
    """
    raw = str(text or "")
    if "<emoji" not in raw:
        return {}
    start = raw.find("<emoji")
    end = raw.find(">", start)
    if end == -1:
        return {}
    attrs = {}
    for key, value in _ATTR.findall(raw[start:end]):
        attrs[key.lower()] = html.unescape(value)
    return attrs


MAX_EMOJI_BYTES = 8 * 1024 * 1024
_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15"


def _ext_of(data):
    """按文件头判断扩展名。sips 认扩展名，写错会转不出来。"""
    head = data[:12]
    if head.startswith(b"GIF8"):
        return "gif"
    if head.startswith(b"\x89PNG"):
        return "png"
    if head.startswith(b"\xff\xd8"):
        return "jpg"
    if head.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "webp"
    return "bin"


def fetch_emoji(raw_xml, cache_dir, timeout=15):
    """按 <emoji> 里的 cdnurl 下载表情原图，返回 (本地路径, md5, 错误)。

    为什么值得单独做：onebot 收到表情时只把消息写成文字「[表情]」，
    正文里没有 type=face 段、也不下载文件，于是 bot 只能回「这是啥表情」。
    但 XML 里带着 cdnurl，而且是明文（实测 GIF89a，md5 与 md5 属性一致），
    所以这里自己补下载，让表情真正能被看到。

    缓存按 md5 命名：同一张表情只下一次，重启后也复用。
    """
    attrs = parse_emoji_attrs(raw_xml)
    if not attrs:
        return "", "", "不是表情消息"
    md5 = str(attrs.get("md5") or "").strip().lower()
    url = str(attrs.get("cdnurl") or attrs.get("cdnbigimgurl") or "").strip()
    if not url:
        return "", md5, "表情没有 cdnurl"

    if md5:
        for ext in ("gif", "png", "jpg", "webp", "bin"):
            candidate = os.path.join(cache_dir, f"{md5}.{ext}")
            if os.path.exists(candidate) and os.path.getsize(candidate) > 0:
                return candidate, md5, ""

    try:
        os.makedirs(cache_dir, exist_ok=True)
    except OSError as error:
        return "", md5, f"缓存目录不可用：{error}"

    request = urllib.request.Request(url, headers={"User-Agent": _UA})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = response.read(MAX_EMOJI_BYTES + 1)
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        return "", md5, f"下载失败：{str(getattr(error, 'reason', error))[:80]}"

    if not data:
        return "", md5, "下载到空文件"
    if len(data) > MAX_EMOJI_BYTES:
        return "", md5, "表情超过 8MB，跳过"
    # 微信给的是明文，但如果哪天变成密文，这里能立刻发现而不是把乱码喂给模型。
    if md5 and hashlib.md5(data).hexdigest() != md5:
        return "", md5, "内容 md5 与声明不一致（可能是加密图）"

    path = os.path.join(cache_dir, f"{md5 or hashlib.sha1(data).hexdigest()}.{_ext_of(data)}")
    tmp = path + ".tmp"
    try:
        with open(tmp, "wb") as handle:
            handle.write(data)
        os.replace(tmp, path)
    except OSError as error:
        return "", md5, f"写入失败：{error}"
    return path, md5, ""


def parse_emoji_xml(text):
    """从 face 的 XML 里取出 md5 / desc / 尺寸。解析失败返回空 dict。"""
    raw = str(text or "")
    if "<emoji" not in raw:
        return {}
    start = raw.find("<emoji")
    end = raw.find(">", start)
    if end == -1:
        return {}
    attrs = {k.lower(): v for k, v in _ATTR.findall(raw[start:end])}
    return {
        "md5": attrs.get("md5", ""),
        "desc": (attrs.get("desc") or "").strip(),
        "product_id": attrs.get("productid", ""),
        "width": attrs.get("width", ""),
        "height": attrs.get("height", ""),
    }


def key_for(info, path=""):
    """优先用微信给的 md5；没有就按文件内容算，保证同一张图稳定同一个 key。"""
    md5 = str((info or {}).get("md5") or "").strip().lower()
    if md5:
        return "md5:" + md5
    if path and os.path.exists(path):
        try:
            with open(path, "rb") as handle:
                return "sha:" + hashlib.sha1(handle.read()).hexdigest()
        except OSError:
            pass
    return ""


class StickerBook:
    def __init__(self, path):
        self.path = path
        self._lock = threading.RLock()
        self._items = self._load()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as handle:
                data = json.load(handle)
            if isinstance(data, dict):
                return {str(k): v for k, v in data.items() if isinstance(v, dict)}
        except (OSError, ValueError):
            pass
        return {}

    def _save(self):
        directory = os.path.dirname(self.path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(self._items, handle, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    def get(self, key):
        if not key:
            return None
        with self._lock:
            return self._items.get(key)

    def put(self, key, *, description, name="", path="", verified=False):
        description = str(description or "").strip()
        if not key or not description:
            return None
        is_verified = bool(verified)
        with self._lock:
            existing = self._items.get(key)
            if existing and existing.get("verified") and not is_verified:
                return existing
            self._items[key] = {
                "description": description[:120],
                "name": str(name or "")[:40],
                "path": str(path or ""),
                "verified": is_verified,
            }
            if len(self._items) > MAX_ENTRIES:
                overflow = len(self._items) - MAX_ENTRIES
                # 优先淘汰未人工确认的旧条目，保护用户纠错后的权威描述。
                unverified = [
                    k for k, v in self._items.items()
                    if k != key and not v.get("verified")
                ]
                for stale in unverified[:overflow]:
                    self._items.pop(stale, None)
                if len(self._items) > MAX_ENTRIES:
                    remaining = [k for k in self._items if k != key]
                    for stale in remaining[: len(self._items) - MAX_ENTRIES]:
                        self._items.pop(stale, None)
            try:
                self._save()
            except OSError:
                pass
            return self._items[key]

    def correct(self, key, description):
        """人工纠错写入：保留原有 name/path 并标记 verified=True。"""
        description = str(description or "").strip()
        if not key or not description:
            return None
        with self._lock:
            existing = self._items.get(key) or {}
            return self.put(
                key,
                description=description,
                name=existing.get("name", ""),
                path=existing.get("path", ""),
                verified=True,
            )

    def entries(self, limit=200):
        with self._lock:
            rows = [{"key": k, **v} for k, v in self._items.items()]
        return rows[-limit:]

    def count(self):
        with self._lock:
            return len(self._items)
