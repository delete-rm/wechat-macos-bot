"""实例身份：端口、状态目录、单实例锁。

产品化要解决的老问题：

1. **双开互相污染**。以前第二份实例只有 `WXBOT_PORT` 可改，state_dir、日志、
   schedules、transcript 还是全走同一份，两边会各自写同一批文件，提醒重复、
   记忆互相覆盖。这里把「一个实例」定义成一组端口 + 一个目录。
2. **端口靠人记**。三个端口（bot / onebot / GUI）散落在各处，只认环境变量。
   现在从 `--profile` 或 `WXBOT_PORT` 推导出一整套，并在 GUI 里显示。
3. **没有单实例保护**。POSIX 靠 bind 冲突能挡住，Windows 已用独占绑定补上；
   但「同一个状态目录被两个 bot 同时写」在两端都挡不住，所以加一把文件锁。

优先级（从高到低）：

    WXBOT_PROFILE_NAME / --profile   →  独立的 state 目录 + 端口偏移
    WXBOT_PORT                        →  只改 bot 端口，其余按 +2 推导
    bot_config.json                   →  默认值

端口偏移刻意保持 bot/onebot/GUI 的相对关系，用户记一个数就能推全套。
"""

from __future__ import annotations

import os
import sys
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DEFAULT_BOT_PORT = 36060
DEFAULT_ONEBOT_PORT = 58080
DEFAULT_GUI_PORT = 36061

# profile 名 → 端口偏移。故意跳开 3606x，避免和主实例的相邻端口撞上。
PROFILE_STEP = 100

IS_WINDOWS = sys.platform.startswith("win")


def _as_port(value):
    try:
        port = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return port if 1 <= port <= 65535 else None


def _config_port(value):
    """配置里的 onebot 可能是 "http://127.0.0.1:58080"，也可能只写端口。"""
    if isinstance(value, int):
        return _as_port(value)
    text = str(value or "").strip()
    if not text:
        return None
    if text.isdigit():
        return _as_port(text)
    parsed = urllib.parse.urlsplit(text if "//" in text else "//" + text)
    return _as_port(parsed.port)


def _profile_offset():
    """profile 名 → 端口偏移。

    用名字的稳定哈希而不是「第几个」，这样同一个 profile 每次拿到的端口一致，
    重启后不用重新告诉用户「本次端口是 36137」。
    """
    name = profile_name()
    if not name:
        return 0
    digest = 0
    for char in name:
        digest = (digest * 131 + ord(char)) & 0xFFFF
    # 1..40：避开 0（主实例），也避免偏移过大撞上系统的临时端口段。
    return 1 + digest % 40


def _shift(base, offset):
    # bot / onebot / GUI 各占一个数，按 profile 整组平移，互不重叠。
    return base + offset * 3


def bot_port():
    explicit = _as_port(os.environ.get("WXBOT_PORT"))
    if explicit:
        return explicit
    return _shift(DEFAULT_BOT_PORT, _profile_offset())


def onebot_port(cfg=None):
    """OneBot 端口优先取配置里那个地址，其次是 bot 端口 + 2。

    桥的监听端口必须和 bot 连接的目标一致，所以永远从同一个来源推导，
    不要在两个模块里各自写一个默认值。
    """
    raw = str((cfg or {}).get("onebot") or "").strip()
    # profile 实例不能用主实例的写死端口，否则两个桥会抢同一个 58080。
    if profile_name():
        explicit = _as_port(os.environ.get("WXBOT_ONEBOT_PORT"))
        return explicit or _shift(DEFAULT_ONEBOT_PORT, _profile_offset())
    if raw:
        parsed = urllib.parse.urlsplit(raw if "//" in raw else "//" + raw)
        port = _as_port(parsed.port)
        if port:
            return port
    explicit = _as_port(os.environ.get("WXBOT_ONEBOT_PORT"))
    if explicit:
        return explicit
    return _shift(DEFAULT_ONEBOT_PORT, _profile_offset())


def gui_port():
    explicit = _as_port(os.environ.get("WXBOT_GUI_PORT"))
    if explicit:
        return explicit
    return _shift(DEFAULT_GUI_PORT, _profile_offset())


def profile_name():
    raw = os.environ.get("WXBOT_PROFILE_NAME") or os.environ.get("WXBOT_PROFILE") or ""
    return str(raw).strip()


def state_dir(cfg=None):
    """实例状态目录。

    `WXBOT_STATE_DIR` 永远最高（测试和隔离实例都靠它）；其次是 profile；
    最后才是配置里的 state_dir，空值落到仓库根目录（沿用旧行为）。
    """
    override = os.environ.get("WXBOT_STATE_DIR")
    if override:
        return os.path.abspath(override)
    name = profile_name()
    if name:
        path = os.path.join(ROOT, "state", name)
        os.makedirs(path, exist_ok=True)
        return path
    raw = (cfg or {}).get("state_dir") or ROOT
    return raw if os.path.isabs(raw) else os.path.join(ROOT, raw)


def describe(cfg=None):
    """给 GUI / `botctl status` 用的一览。"""
    name = profile_name()
    onebot = onebot_port(cfg)
    cfg_port = _config_port((cfg or {}).get("onebot"))
    cfg_raw = "http://127.0.0.1:%s" % onebot
    conflict = ""
    if name and cfg_port and cfg_port != onebot:
        conflict = (
            "配置里的 onebot 端口 %s 会覆盖 profile 推导出的 %s；"
            "双开请在 bot_config.json 写成 %s"
            % (cfg_port, onebot, cfg_raw)
        )
    return {
        "profile": name or "default",
        "root": ROOT,
        "bot_port": bot_port(),
        "onebot_port": onebot,
        "gui_port": gui_port(),
        "state_dir": state_dir(cfg),
        "onebot_url": cfg_raw,
        "conflict": conflict,
    }


class InstanceLock:
    """一把跨进程的独占文件锁。

    同一份 state_dir 同时被两个 bot 写，会出现：提醒发两遍、记忆互相覆盖、
    transcript 交错。端口冲突只能挡住监听，挡不住这些。

    POSIX 用 flock，Windows 用 msvcrt.locking。拿不到锁就抛 `InstanceBusy`，
    调用方据此给出「另一个实例正在使用该目录」这种可执行的提示。
    """

    def __init__(self, directory, name="bot.lock"):
        self.path = os.path.join(directory, name)
        self._handle = None

    def acquire(self, create=True):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        handle = open(self.path, "a+b")
        try:
            if IS_WINDOWS:
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (OSError, ImportError) as error:
            handle.close()
            if create:
                raise InstanceBusy(self.path, error)
            return False
        self._handle = handle
        try:
            handle.seek(0)
            handle.truncate()
            handle.write(str(os.getpid()).encode("ascii"))
            handle.flush()
        except OSError:
            pass
        return True

    def release(self):
        handle, self._handle = self._handle, None
        if handle is None:
            return
        try:
            if IS_WINDOWS:
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except (OSError, ImportError):
            pass
        finally:
            handle.close()

    def holder(self):
        try:
            with open(self.path, "rb") as handle:
                return handle.read().decode("ascii", "ignore").strip()
        except OSError:
            return ""

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *_exc):
        self.release()


class InstanceBusy(RuntimeError):
    def __init__(self, path, error=None):
        self.path = path
        self.error = error
        super().__init__(
            "同一个状态目录已经有一个实例在跑（%s）。"
            "要双开请给第二个实例不同的 WXBOT_STATE_DIR 或 WXBOT_PROFILE" % path
        )
