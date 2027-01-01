"""秒传兜底：同一张图重发时，微信不会再落一份明文文件。

onebot 主动下载的明文图按 `<消息ID>_2.tmp` 命名。重发同一张图会拿到新的
message_id，但 CDN 侧判定「这个文件已经传过」，直接秒传，不再下载——
于是新 id 对应的文件永远不会出现，bot 只能回「图片没加载出来」。

消息 XML 里的 `md5` 对同一张图是稳定的（实测同一张图三次发送，
md5/aeskey/CDN 地址完全一致）。所以这里维护一份持久索引
`md5 -> 本地图片副本`：第一次真正拿到图时存一份，之后遇到相同 md5
（秒传、重复转发、群发）直接复用，不再等下载。

另外提供 `backfill()`：从 onebot 日志里把历史消息的
`message_id -> md5` 找出来，配上已经落盘的明文文件，
这样升级前就存在的图也能立刻复用，不用等下一次发送。
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
import time

from . import messages as messages_mod
from . import wxcdn

_LOCK = threading.Lock()
_CACHE = {"dir": "", "mtime": 0.0, "data": {}}
_LAST_BACKFILL = 0.0


def fingerprint(msg):
    """这条消息对应图片的稳定指纹；没有图片 XML 时返回空串。

    优先用 XML 的 md5：同一张图重发时它不变，而 CDN 地址、aeskey 在
    跨版本/跨端转发时可能被重写。md5 缺失才退回「aeskey + 首个 CDN 地址」。
    """
    xmls = messages_mod.image_xmls((msg or {}).get("raw_message"))
    if not xmls:
        return ""
    first = xmls[0]
    digest = str(first.get("md5") or "").strip().lower()
    if digest:
        return digest
    raw = "|".join([str(first.get("aeskey") or "")] + list(first.get("urls") or [])[:1])
    if not raw.strip("|"):
        return ""
    return hashlib.sha1(raw.encode("utf-8", "ignore")).hexdigest()


def store_dir(cfg):
    raw = str((cfg or {}).get("image_store_dir") or "").strip()
    if raw:
        return raw
    state = str((cfg or {}).get("state_dir") or "").strip()
    if not state or state == ".":
        # 单测/临时实例没有 state_dir 时不要往当前目录写仓库。
        return os.path.join(tempfile.gettempdir(), "wxbot-image-store")
    return os.path.join(state, "image_store")


def _index_path(cfg):
    return os.path.join(store_dir(cfg), "index.json")


def _load(cfg):
    path = _index_path(cfg)
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return {}
    with _LOCK:
        if _CACHE["dir"] == path and _CACHE["mtime"] == mtime:
            return dict(_CACHE["data"])
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    with _LOCK:
        _CACHE.update({"dir": path, "mtime": mtime, "data": dict(data)})
    return dict(data)


def _save(cfg, data):
    directory = store_dir(cfg)
    os.makedirs(directory, exist_ok=True)
    path = _index_path(cfg)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=0)
    os.replace(tmp, path)
    with _LOCK:
        _CACHE.update({"dir": path, "mtime": os.path.getmtime(path), "data": dict(data)})


def _ext_for(data):
    head = bytes((data or b"")[:16])
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if head.startswith(b"GIF8"):
        return ".gif"
    if head.startswith(b"RIFF") and b"WEBP" in head[8:12]:
        return ".webp"
    return ".jpg"


def _blob_path(cfg, key, data=None):
    """仓库里的文件带真实扩展名：vision.prepare 按扩展名判断 MIME。"""
    ext = _ext_for(data) if data else ".img"
    return os.path.join(store_dir(cfg), "blobs", key[:2], key + ext)


def lookup(cfg, msg, log=None):
    """按指纹找已存副本，返回 (路径, 是否缩略图)；没有则 ("", False)。

    命中前会校验文件确实还能解码，避免索引指着一个被手工删掉/
    写坏的文件，让 bot 又对着空气描述。
    """
    key = fingerprint(msg)
    if not key:
        return "", False
    strip = _load(cfg).get(key)
    if isinstance(strip, str):
        strip = {"path": strip, "thumb": False}
    if not isinstance(strip, dict):
        return "", False
    path = str(strip.get("path") or "")
    if not path:
        return "", False
    if not os.path.isabs(path):
        path = os.path.join(store_dir(cfg), path)
    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except OSError:
        return "", False
    check = getattr(wxcdn, "is_complete_image", None)
    if not wxcdn.looks_like_image(data):
        return "", False
    if callable(check) and not check(data):
        if log:
            log("[image] 索引里的图片不完整，重新找:", os.path.basename(path))
        return "", False
    return path, bool(strip.get("thumb"))


def remember_file(cfg, msg, path, thumb=False, log=None):
    """把已经拿到的图片复制进持久仓库并登记指纹。失败一律静默。"""
    key = fingerprint(msg)
    if not key or not path:
        return ""
    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except OSError:
        return ""
    if not data or not wxcdn.looks_like_image(data):
        return ""
    return remember_bytes(cfg, key, data, thumb=thumb, log=log, msg=msg)


def remember_bytes(cfg, key, data, thumb=False, log=None, msg=None):
    if not key or not data:
        return ""
    blob = _blob_path(cfg, key, data)
    # 早先按 .bin 存过同名 key：写新文件后顺手清掉，避免两份并存。
    base = os.path.join(store_dir(cfg), "blobs", key[:2], key)
    for stale_ext in (".img", ".bin", ".jpg", ".png", ".gif", ".webp"):
        stale = base + stale_ext
        if stale != blob and os.path.exists(stale):
            try:
                os.unlink(stale)
            except OSError:
                pass
    try:
        os.makedirs(os.path.dirname(blob), exist_ok=True)
        tmp = f"{blob}.{os.getpid()}.tmp"
        with open(tmp, "wb") as handle:
            handle.write(data)
        os.replace(tmp, blob)
    except OSError as error:
        if log:
            log("[image] 写图片仓库失败:", str(error)[:80])
        return ""
    data_map = _load(cfg)
    data_map[key] = {
        "path": os.path.relpath(blob, store_dir(cfg)),
        "thumb": bool(thumb),
        "at": time.time(),
        "msg_id": str((msg or {}).get("message_id") or ""),
    }
    try:
        _save(cfg, _prune(cfg, data_map, log))
    except OSError as error:
        if log:
            log("[image] 写图片索引失败:", str(error)[:80])
    return blob


def _prune(cfg, data_map, log=None):
    """按天数和总大小淘汰，别让仓库无限长。"""
    days = float((cfg or {}).get("image_index_ttl_days") or 30)
    limit = float((cfg or {}).get("image_store_max_mb") or 500) * 1024 * 1024
    now = time.time()
    root = store_dir(cfg)
    alive, total = {}, 0.0
    for key, entry in (data_map or {}).items():
        if not isinstance(entry, dict):
            continue
        path = entry.get("path") or ""
        if not os.path.isabs(path):
            path = os.path.join(root, path)
        try:
            size = os.path.getsize(path)
        except OSError:
            continue
        if days > 0 and now - float(entry.get("at") or 0) > days * 86400:
            try:
                os.unlink(path)
            except OSError:
                pass
            continue
        alive[key] = entry
        total += size
    if total > limit > 0:
        for key, entry in sorted(alive.items(), key=lambda kv: float(kv[1].get("at") or 0)):
            if total <= limit:
                break
            path = entry.get("path") or ""
            if not os.path.isabs(path):
                path = os.path.join(root, path)
            try:
                total -= os.path.getsize(path)
                os.unlink(path)
            except OSError:
                pass
            alive.pop(key, None)
        if log:
            log("[image] 图片仓库超出上限，已淘汰旧图")
    return alive


def _log_path(cfg):
    raw = str((cfg or {}).get("onebot_log") or "").strip()
    if raw:
        return raw
    state = str((cfg or {}).get("state_dir") or "").strip()
    if not state or state == ".":
        return ""
    return os.path.join(str((cfg or {}).get("state_dir") or "."),
                        "onebot_release/onebot/log/macos.log")


def backfill(cfg, log=None):
    """从 onebot 日志回填指纹 -> 已落盘明文。返回新增条数。

    升级前的图没有经过 remember，日志里却完整留着
    （message_id + 图片 XML），配合 img_tmp 里现成的文件就能补上，
    不用等用户把那张图再发一遍。
    """
    path = _log_path(cfg)
    try:
        stamp = os.path.getmtime(path)
    except OSError:
        return 0
    global _LAST_BACKFILL
    now = time.time()
    if now - _LAST_BACKFILL < 300:
        return 0
    _LAST_BACKFILL = now

    plain_dir = str((cfg or {}).get("onebot_image_dir") or "").strip()
    if not plain_dir:
        from .media import onebot_image_dirs
        dirs = onebot_image_dirs()
        plain_dir = dirs[0] if dirs else ""
    known = _load(cfg)
    added = 0
    try:
        handle = open(path, encoding="utf-8", errors="ignore")
    except OSError:
        return 0
    with handle:
        for line in handle:
            # onebot 把事件整段塞进 JSON 字符串里（`"msg":"{\"message_id\":...}"`），
            # 引号和尖括号都被二次转义，所以只按裸词粗筛，解析后再严格判断。
            if "message_id" not in line or "img" not in line:
                continue
            try:
                record = json.loads(line)
                event = record.get("msg")
                event = json.loads(event) if isinstance(event, str) else event
            except (json.JSONDecodeError, TypeError):
                continue
            if not isinstance(event, dict):
                continue
            key = fingerprint(event)
            if not key or key in known:
                continue
            message_id = str(event.get("message_id") or "").strip()
            if not message_id.isdigit():
                continue
            for kind, thumb in (("2", False), ("3", True)):
                candidate = os.path.join(plain_dir, f"{message_id}_{kind}.tmp")
                try:
                    with open(candidate, "rb") as blob:
                        data = blob.read()
                except OSError:
                    continue
                if not data or not wxcdn.looks_like_image(data):
                    continue
                blob_path = _blob_path(cfg, key, data)
                try:
                    os.makedirs(os.path.dirname(blob_path), exist_ok=True)
                    with open(blob_path, "wb") as out:
                        out.write(data)
                except OSError:
                    continue
                known[key] = {
                    "path": os.path.relpath(blob_path, store_dir(cfg)),
                    "thumb": thumb,
                    "at": stamp,
                    "msg_id": message_id,
                }
                added += 1
                break
    if added:
        try:
            _save(cfg, _prune(cfg, known, log))
        except OSError:
            return 0
        if log:
            log(f"[image] 从 onebot 日志回填 {added} 张历史图片")
    return added


def stats(cfg):
    """给 GUI 用：仓库里有多少张、占多少空间。"""
    data = _load(cfg)
    root = store_dir(cfg)
    total = 0
    for entry in data.values():
        if not isinstance(entry, dict):
            continue
        path = entry.get("path") or ""
        if not os.path.isabs(path):
            path = os.path.join(root, path)
        try:
            total += os.path.getsize(path)
        except OSError:
            continue
    return {"count": len(data), "bytes": total, "dir": root}
