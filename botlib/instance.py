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
import shutil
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


DEFAULT_STATE_NAME = "state"

# 只有这些「顶层运行文件」会被迁移。目录（transcript/ brain/ 等）按目录整体搬，
# 但这里保留显式清单，避免把源码目录误当成运行数据搬走。
LEGACY_DIRS = (
    "transcript", "brain", "image_store", "sticker_cache", "cdn_dump",
    "control_inbox", "img_tmp", "doc_cache", "ocr_cache", "journal",
    "backups", "wcferry_media", "state_logs",
)


def default_state_dir():
    """没有显式配置时，运行数据落在 `<root>/state/`。

    以前默认就是仓库根目录，导致运行文件和源码混在一起，只能靠 .gitignore
    一条条兜底；漏一条就是隐私事故。集中到 state/ 后，规则只有一条。
    """
    return os.path.join(ROOT, DEFAULT_STATE_NAME)


def _legacy_names():
    """旧版留在仓库根目录的运行文件/目录名。

    和 .gitignore 的运行数据段保持一致；迁移只搬这里列出的东西，
    源码、示例配置和文档一概不动。
    """
    return (
        "names.json", "profile.json", "events.jsonl", "night.json",
        "sticker_book.json", "MEMORY.md", "usage.db", "usage.db-shm",
        "usage.db-wal", "facts.json", "kb.json", "notices.json",
        "followups.json", "handoff.json", "pollbook.json", "roster.json",
        "quiz.json", "slang.json", "watches.json", "mute.json",
        "repush.json", "digest_state.json", "weekly_push.json",
        "journal_state.json", "morning_state.json", "radar_state.json",
        "faq_state.json", "llm_breaker.json", "trace.jsonl",
        "voice_profiles.json", "voiceprints.json", "group_prompts.json",
        "prompts_backup.json", "schedules.json", "care.json",
        "supervisor.json", "contacts_export.json", "kb_guide.json",
        "kb_glance.json", "kb_bulletin.json", "notice.json",
    )


def migrate_legacy(target):
    """把旧版散落在仓库根目录的运行数据搬进 target。

    规则刻意保守：

      - 只搬白名单里的文件和目录，绝不 `move *`；
      - 目标已存在同名文件时不覆盖（宁可留两份，也不吞数据）；
      - 单个文件失败只跳过，不影响 bot 启动；
      - 迁移完成后往目标写一个 `.migrated` 标记，之后不再扫描。

    返回搬过去的条目数。
    """
    target = os.path.abspath(target)
    if not target or os.path.abspath(target) == os.path.abspath(ROOT):
        return 0
    marker = os.path.join(target, ".migrated-from-root")
    if os.path.exists(marker):
        return 0
    moved = 0
    for name in _legacy_names():
        source = os.path.join(ROOT, name)
        if not os.path.exists(source):
            continue
        destination = os.path.join(target, name)
        if os.path.exists(destination):
            continue
        try:
            os.makedirs(os.path.dirname(destination) or target, exist_ok=True)
            shutil.move(source, destination)
            moved += 1
        except OSError:
            continue
    for name in LEGACY_DIRS:
        source = os.path.join(ROOT, name)
        if not os.path.isdir(source):
            continue
        destination = os.path.join(target, name)
        if os.path.exists(destination):
            continue
        try:
            shutil.move(source, destination)
            moved += 1
        except OSError:
            continue
    try:
        os.makedirs(target, exist_ok=True)
        with open(marker, "w", encoding="utf-8") as handle:
            handle.write("migrated\n")
    except OSError:
        pass
    return moved


def state_dir(cfg=None, migrate=False):
    """实例状态目录。

    `WXBOT_STATE_DIR` 永远最高（测试和隔离实例都靠它）；其次是 profile；
    再其次是配置里的 state_dir；都没有时落到 `<root>/state/`。

    默认值从「仓库根目录」改成 `state/` 是有意的：运行数据不再和源码混放，
    忽略规则、分享包排除和发布检查只需要认一个目录。

    `migrate=True` 只给 bot 启动时用：界面或探针先跑时不应该搬文件，
    否则可能把正在被另一个进程打开的数据挪走。
    """
    override = os.environ.get("WXBOT_STATE_DIR")
    if override:
        return os.path.abspath(override)
    name = profile_name()
    if name:
        path = os.path.join(ROOT, DEFAULT_STATE_NAME, name)
        os.makedirs(path, exist_ok=True)
        return path
    raw = str((cfg or {}).get("state_dir") or "").strip()
    if raw:
        return raw if os.path.isabs(raw) else os.path.join(ROOT, raw)
    path = default_state_dir()
    os.makedirs(path, exist_ok=True)
    if migrate:
        migrate_legacy(path)
    return path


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
