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
import subprocess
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


# ---------------------------------------------------------------- 一键升级
#
# 约束比「检查更新」严格得多：这会改用户的源码目录，做错一次就可能是
# 丢改动或把仓库卡在半升级状态。因此只允许：
#   * 本仓库是 git 工作区，且没有未提交改动（用户改过的文件绝不覆盖）；
#   * 远端只取一个指定的 tag/branch，且本地是它的祖先（纯 fast-forward）；
#   * 升级前记录原 HEAD，失败时 `git reset --keep` 回滚；
#   * 不碰 state/、bot_config.json、backups/：它们本来就不在版本控制里。

GIT_TIMEOUT = 120


def _git(root, *args, timeout=30):
    result = subprocess.run(
        ["git", *args],
        cwd=str(root),
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    return result.returncode, (result.stdout or "").strip(), (result.stderr or "").strip()


def upgrade_plan(root=None):
    """升级前检查。返回 ok/原因/当前与目标 commit，不修改任何东西。"""
    root = os.path.abspath(str(root or os.path.dirname(os.path.dirname(__file__))))
    code, inside, _ = _git(root, "rev-parse", "--is-inside-work-tree")
    if code != 0 or inside != "true":
        return {"ok": False, "error": "这个目录不是 git 仓库，无法一键升级"}
    code, dirty, _ = _git(root, "status", "--porcelain", "--untracked-files=no")
    if code != 0:
        return {"ok": False, "error": "读取 git 状态失败"}
    if dirty:
        # porcelain 的格式是 "XY path"：前两列是状态码，路径从第 3 列开始。
        # 不能先 strip 整体输出，否则第一行的前导空格会被吃掉，路径少一个字符。
        files = [line[2:].strip() for line in dirty.splitlines() if line.strip()][:12]
        return {
            "ok": False,
            "error": "工作区有未提交改动，先提交或恢复后再升级",
            "dirty": files,
        }
    code, branch, _ = _git(root, "rev-parse", "--abbrev-ref", "HEAD")
    if code != 0 or branch in ("", "HEAD"):
        return {"ok": False, "error": "当前不在分支上（detached HEAD），请先切回 main"}
    code, remote_url, _ = _git(root, "remote", "get-url", "origin")
    if code != 0:
        remote_url = ""
    code, head, _ = _git(root, "rev-parse", "HEAD")
    return {
        "ok": True,
        "root": root,
        "branch": branch,
        "remote": remote_url,
        "head": head,
    }


def upgrade(root=None, target="main", fetch=True):
    """把当前分支 fast-forward 到 origin/<target>。

    返回 {ok, before, after, message}；任何一步失败都不留下半升级状态。
    `fetch=False` 只做本地判断，测试用。
    """
    plan = upgrade_plan(root)
    if not plan.get("ok"):
        return plan
    if not plan.get("remote"):
        return {"ok": False, "error": "没有配置 origin 远端"}
    root = plan["root"]
    if fetch:
        code, _out, err = _git(root, "fetch", "--prune", "origin", timeout=GIT_TIMEOUT)
        if code != 0:
            return {"ok": False, "error": "拉取远端失败：" + (err or "网络或权限问题")[:300]}
    code, remote, _ = _git(root, "rev-parse", "origin/" + str(target))
    if code != 0:
        return {"ok": False, "error": "远端没有 %s 分支" % target}
    if remote == plan["head"]:
        return {
            "ok": True,
            "up_to_date": True,
            "before": plan["head"],
            "after": remote,
            "message": "已经是最新版本",
        }
    # 只接受 fast-forward：本地有任何独有提交都停下来，让用户自己决定。
    code, _out, _err = _git(root, "merge-base", "--is-ancestor", plan["head"], remote)
    if code != 0:
        return {
            "ok": False,
            "error": "本地有远端没有的提交，不能自动升级；请先 push 或手动处理",
            "before": plan["head"],
            "remote": remote,
        }
    code, _out, err = _git(root, "merge", "--ff-only", remote, timeout=GIT_TIMEOUT)
    if code != 0:
        # ff-only 理论上不会写一半，但升级这种操作不能赌：确认 HEAD 还在原处，
        # 不在就 reset --keep 回去。--keep 会保留工作区里任何未跟踪文件。
        code_now, head_now, _ = _git(root, "rev-parse", "HEAD")
        if code_now == 0 and head_now.strip() != plan["head"]:
            _git(root, "reset", "--keep", plan["head"], timeout=GIT_TIMEOUT)
        return {
            "ok": False,
            "error": "fast-forward 失败：" + (err or "未知原因")[:300],
            "before": plan["head"],
        }
    code, after, _ = _git(root, "rev-parse", "HEAD")
    return {
        "ok": True,
        "before": plan["head"],
        "after": after.strip() if code == 0 else remote,
        "message": "升级完成，重启 bot 后生效",
    }
