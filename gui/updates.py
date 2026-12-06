"""GUI 的「有没有新版本」检查。

只做一件事：拿 GitHub 上最新的 release tag 和本地 VERSION 比一下。
刻意保持三项约束：

  - 不写磁盘。检查结果只活在内存里，TTL 到了再查；
  - 不阻塞界面。/api/state 是 8 秒一次的轮询，网络慢时绝不能把它拖死；
  - 失败静默。没网、被墙、GitHub 限流都只返回 checked=False，
    界面不弹任何东西——更新提示不该变成新的噪音源。

版本比较用数字元组，不做字符串比较（"0.10.0" < "0.9.0" 是经典坑）。
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.request

API_URL = os.environ.get(
    "WXBOT_UPDATE_API",
    "https://api.github.com/repos/delete-rm/wechat-macos-bot/releases/latest",
)
RELEASE_URL = os.environ.get(
    "WXBOT_RELEASE_URL",
    "https://github.com/delete-rm/wechat-macos-bot/releases/latest",
)
TTL_SECONDS = 6 * 60 * 60      # 成功结果缓存 6 小时
RETRY_SECONDS = 30 * 60        # 失败后 30 分钟再试，别把限流当常态
TIMEOUT_SECONDS = 4
USER_AGENT = "wxbot-gui-update-check"

_lock = threading.Lock()
_cache = {"at": 0.0, "payload": None}
_inflight = False

_VERSION = re.compile(r"^v?(\d+(?:\.\d+)*)", re.I)


def parse_version(text):
    """'v0.8.2' -> (0, 8, 2)。解析不出数字返回空元组。"""
    match = _VERSION.match(str(text or "").strip())
    if not match:
        return ()
    return tuple(int(part) for part in match.group(1).split("."))


def is_newer(remote, local):
    """远端版本是否严格高于本地。等长补齐后逐段比较。"""
    left, right = parse_version(remote), parse_version(local)
    if not left or not right:
        return False
    width = max(len(left), len(right))
    left += (0,) * (width - len(left))
    right += (0,) * (width - len(right))
    return left > right


def _fetch():
    request = urllib.request.Request(
        API_URL,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": USER_AGENT,
        },
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        data = json.load(response)
    tag = str(data.get("tag_name") or "")
    return {
        "remote_version": tag.lstrip("vV"),
        "url": str(data.get("html_url") or RELEASE_URL),
        "name": str(data.get("name") or tag),
        "published_at": str(data.get("published_at") or ""),
    }


def _worker(local):
    global _inflight
    payload = None
    try:
        remote = _fetch()
        payload = dict(remote)
        payload["checked"] = True
        payload["update_available"] = is_newer(
            remote.get("remote_version"), local
        )
    except Exception as error:  # 网络问题不是错误状态，只是一次没查到
        payload = {
            "checked": False,
            "update_available": False,
            "error": type(error).__name__,
        }
    finally:
        with _lock:
            _cache["at"] = time.time()
            _cache["payload"] = payload
            _inflight = False


def _recent(now, local):
    payload = _cache["payload"]
    if payload is None:
        return None
    age = now - _cache["at"]
    limit = TTL_SECONDS if payload.get("checked") else RETRY_SECONDS
    if age > limit:
        return None
    # 缓存里存的是「相对当时本地版本」的判断；本地升级后必须重算。
    if payload.get("remote_version"):
        payload = dict(payload)
        payload["update_available"] = is_newer(
            payload["remote_version"], local
        )
    return payload


def status(local=None, now=None):
    """返回当前已知的更新状态，必要时在后台发起一次检查。永不阻塞。"""
    global _inflight
    local = local or _local_version()
    now = time.time() if now is None else now
    with _lock:
        cached = _recent(now, local)
        if cached is not None:
            return dict(cached, local_version=local)
        start = not _inflight
        if start:
            _inflight = True
    if start:
        threading.Thread(
            target=_worker, args=(local,), name="update-check", daemon=True
        ).start()
    return {
        "checked": False,
        "update_available": False,
        "pending": True,
        "local_version": local,
        "url": RELEASE_URL,
    }


def _local_version():
    from botlib import version as version_mod

    return version_mod.read()


def reset():
    """测试用：清空缓存。"""
    global _inflight
    with _lock:
        _cache["at"] = 0.0
        _cache["payload"] = None
        _inflight = False
