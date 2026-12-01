"""本地管理界面：stdlib HTTP 服务 + 单页前端。

只监听 127.0.0.1。写操作校验 Host/Origin，避免浏览器里的其他页面跨站改配置。
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from botlib import config as config_mod  # noqa: E402
from botlib import console_io  # noqa: E402
from botlib import control as control_mod  # noqa: E402
from botlib import logpath as logpath_mod  # noqa: E402
from botlib import instance as instance_mod  # noqa: E402
from botlib import netutil  # noqa: E402
from botlib import pythonenv  # noqa: E402
from botlib import supervisor as supervisor_mod  # noqa: E402
from botlib import version as version_mod  # noqa: E402
from botlib import transcript as transcript_mod  # noqa: E402
from botlib import prompts as prompts_mod  # noqa: E402
from botlib import profile as profile_mod  # noqa: E402
from botlib import names as names_mod  # noqa: E402
from botlib import contacts as contacts_mod  # noqa: E402
from botlib import media as media_mod  # noqa: E402
from botlib import tasks as tasks_mod  # noqa: E402
from botlib.memory import MemoryStore  # noqa: E402
from botlib.schedule import ScheduleBook, ScheduleError  # noqa: E402
from botlib.transport import OneBotTransport  # noqa: E402
from gui import deploy, probe, schema  # noqa: E402

# Windows 控制台默认 cp936：日志里带中文/emoji 时会直接抛编码异常。
console_io.utf8_stdio()

CONFIG_PATH = os.path.join(ROOT, "bot_config.json")
INDEX_PATH = os.path.join(HERE, "index.html")
# bot.py 自己写 ROOT/bot.log（谁启动它都一样）。面板读这个文件才不会因为
# 「用 nohup 起的」还是「用界面起的」而显示不同的内容。
# 界面启动 bot 时把 stdout 收到这里，避免和 bot.log 里的同一批日志重复。
MAX_LOG_BYTES = 200_000
# 对话台账超过这个大小就不再往下读，避免界面卡住。
MAX_TRANSCRIPT_BYTES = 400_000
# 面板一次最多展示的提醒与媒体文件数。超出时让用户到文件系统清理，
# 不把整份历史塞进 HTTP 响应。
MAX_SCHEDULE_ITEMS = 100
MAX_MEDIA_FILES = 200

_write_lock = threading.Lock()
IS_WINDOWS = sys.platform.startswith("win")


def state_dir():
    # 和 bot 用同一个函数：双开时界面的台账必须跟着自己的实例目录走，
    # 否则会读到另一个实例的对话和记忆。
    return instance_mod.state_dir(read_config())


def stdout_path():
    # Resolve on every call: tests and the launcher both switch
    # WXBOT_STATE_DIR at runtime, so a module-level constant would leak output
    # into /tmp or into another profile.
    override = os.environ.get("WXBOT_STATE_DIR")
    if override:
        return os.path.join(override, "bot.out")
    if IS_WINDOWS:
        # Windows 没有 /tmp；用临时目录，别在仓库里留运行数据。
        return os.path.join(tempfile.gettempdir(), "wxbot.out")
    # 第二实例不能往 /tmp/bot.out 那份公共文件里写，否则两份实例日志混在一起。
    profile = instance_mod.profile_name()
    if profile:
        return os.path.join(tempfile.gettempdir(), "wxbot-%s.out" % profile)
    return "/tmp/bot.out"


# ---------------------------------------------------------------- 配置


def read_config():
    try:
        with open(CONFIG_PATH, encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return {}
    except json.JSONDecodeError:
        return {}


def write_config(raw):
    directory = os.path.dirname(os.path.abspath(CONFIG_PATH))
    os.makedirs(directory, mode=0o700, exist_ok=True)
    tmp = os.path.join(
        directory, f".{os.path.basename(CONFIG_PATH)}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
    )
    descriptor = None
    try:
        descriptor = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            descriptor = None
            json.dump(raw, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, CONFIG_PATH)
        try:
            os.chmod(CONFIG_PATH, 0o600)
        except OSError:
            pass
    finally:
        if descriptor is not None:
            os.close(descriptor)
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass


def mask(value):
    text = str(value or "")
    if not text:
        return ""
    if len(text) <= 8:
        return "\u2022" * len(text)
    return text[:4] + "\u2026" + text[-4:]


def config_view():
    raw = read_config()
    normalized = config_mod.normalize(raw, base_dir=ROOT)
    values = {}
    for field in schema.all_fields():
        key = field["key"]
        value = normalized.get(key)
        if key in schema.SECRET_KEYS:
            values[key] = mask(value)
            values[key + "__set"] = bool(value)
            # 与 apply_config 使用同一份掩码字符串；前端可以原样比对，
            # 而不是猜“含省略号就是掩码”。
            values[key + "__masked"] = values[key]
        else:
            values[key] = value
    return {
        "values": values,
        "schema": schema.GROUPS,
        "config_path": CONFIG_PATH,
        "root": ROOT,
    }


def apply_config(patch):
    if not isinstance(patch, dict):
        raise ValueError("配置必须是对象")
    unknown = set(patch) - schema.keys()
    if unknown:
        raise ValueError("未知配置项：" + ", ".join(sorted(unknown)))

    with _write_lock:
        raw = read_config()
        for key, value in patch.items():
            if key in schema.SECRET_KEYS:
                text = str(value or "")
                # 长密钥的掩码是 "abcd…wxyz"，不能只检查圆点开头。
                # 前端显示什么就必须原样保留什么，避免把掩码写回配置。
                if text == mask(raw.get(key)) or text.startswith("\u2022"):
                    continue
            raw[key] = value
        normalized = config_mod.normalize(raw, base_dir=ROOT)
        merged = dict(raw)
        for field in schema.all_fields():
            merged[field["key"]] = normalized[field["key"]]
        write_config(merged)
    return config_view()


# ---------------------------------------------------------------- 进程控制


def _pid(field, pattern):
    if IS_WINDOWS:
        return _windows_pid(pattern)
    try:
        result = subprocess.run(
            ["/usr/bin/pgrep", field, pattern],
            capture_output=True,
            text=True,
            timeout=3,
        )
    except (subprocess.SubprocessError, OSError):
        return None
    out = (result.stdout or "").strip()
    return out.splitlines()[0].strip() if out else None


def _windows_pid(pattern):
    """Windows 没有 pgrep：按命令行关键字找进程。

    只用来定位本仓库的 python 进程，匹配串是脚本文件名，不会误伤系统进程。
    必须排除 powershell 自己：这条查询的命令行里就带着脚本名，不排除的话
    每次都把自己当成目标进程。
    """
    script = (
        "Get-CimInstance Win32_Process | "
        "Where-Object { $_.Name -notmatch '^(powershell|pwsh)' "
        "-and $_.CommandLine -like '*%s*' } | "
        "Select-Object -First 1 -ExpandProperty ProcessId"
    ) % str(pattern).replace("'", "''")
    extra = {}
    if IS_WINDOWS:
        # 每 8 秒轮询一次面板都会调到这里，不能让 PowerShell 窗口不停闪。
        info = subprocess.STARTUPINFO()
        info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        info.wShowWindow = 0
        extra["startupinfo"] = info
        extra["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            capture_output=True,
            text=True,
            timeout=8,
            **extra,
        )
    except (subprocess.SubprocessError, OSError, ValueError):
        return None
    out = (result.stdout or "").strip()
    return out.splitlines()[-1].strip() if out else None


def bridge_pid():
    return _pid("-f", "wcferry_bridge.py")


def _autostart_enabled():
    """开机自启是否已注册。读失败一律当作未开启，不能拖垮整个状态接口。"""
    try:
        from botlib import autostart as autostart_mod

        return bool(autostart_mod.status())
    except Exception:
        return False


def runtime_view():
    """实例、版本、守护、端口——产品层面「我在跑哪一份」的信息。

    以前这些只能靠 ps 和环境变量猜，双开后尤其容易搞混：界面看着正常，
    改的却是另一个实例的配置。
    """
    cfg = read_config()
    ident = instance_mod.describe(cfg)
    guard = supervisor_mod.status(ident["state_dir"])
    return {
        "version": version_mod.read(),
        # 顶层也放一份根目录：botctl / 外部脚本判「端口是谁的」时不必再往里钻。
        "root": ROOT,
        "instance": ident,
        "supervisor": guard,
        "platform": "windows" if IS_WINDOWS else "macos",
    }


def _windows_bridge_args():
    """按当前配置拼桥的参数。

    **令牌不走命令行**：Windows 的进程命令行对同机其他用户可见（任务管理器、
    `wmic process`），把 token 写进 argv 等于把它贴在屏幕上。令牌改由
    `_windows_bridge_env()` 通过环境变量传给子进程。
    """
    cfg = _bridge_config()
    args = [pythonenv.interpreter(ROOT), "wcferry_bridge.py", "--no-block", "--follow-bot-state"]
    # 桥就是 bot 配置里那个 onebot 地址的实现。用户把 onebot 改成别的端口时，
    # 桥必须跟着改，否则 bot 连 58080 而桥在 58080 起了个"没人用"的服务。
    host, port = _onebot_endpoint(cfg)
    args += ["--host", host, "--port", str(port)]
    args += ["--bot", "http://127.0.0.1:%s" % instance_mod.bot_port()]
    # OCR 走微信自带接口，而且必须在下载图片之前调用；关掉图片理解时没必要花这次 RPC。
    if cfg.get("image_ocr", True):
        args.append("--ocr")
    if not cfg.get("voice_understanding", True):
        args.append("--no-voice")
    if cfg.get("video_understanding", True):
        args.append("--download-video")
    return args


def _onebot_endpoint(cfg=None):
    """从配置里的 onebot 地址取 (host, port)，解析失败退回 127.0.0.1:58080。"""
    cfg = cfg or _bridge_config()
    raw = str(cfg.get("onebot") or "").strip()
    parsed = urllib.parse.urlsplit(raw if "//" in raw else "//" + raw)
    host = parsed.hostname or "127.0.0.1"
    try:
        port = int(parsed.port or 58080)
    except ValueError:
        port = 58080
    return host, port


_LOCAL_HOSTS = ("127.0.0.1", "localhost", "0.0.0.0", "::1")


def _onebot_is_local(cfg=None):
    """配置里的 OneBot 是不是本机自带的那一个。

    指向远程地址时说明用户自己跑着 OneBot，wcferry 桥不该去抢那个端口。
    """
    host, _port = _onebot_endpoint(cfg)
    return host in _LOCAL_HOSTS


def _bridge_config():
    return config_mod.normalize(read_config(), base_dir=ROOT)


def _windows_bridge_env(cfg=None):
    """桥要的令牌走环境变量，不进命令行。

    event_token 必须单独透传：bot 用 `event_token or token` 验签，用户配了
    独立 event_token 时只传 token 会让每一条事件都被 401 拒掉，界面上看是
    「桥在收消息，bot 一条都不回」。
    """
    cfg = cfg or _bridge_config()
    env = dict(os.environ)
    token = str(cfg.get("token") or "")
    event = str(cfg.get("event_token") or "")
    if token:
        env["WXBOT_TOKEN"] = token
    if event and event != token:
        env["WXBOT_EVENT_TOKEN"] = event
    return env


def _windows_hidden_flags():
    """后台进程不要弹黑框：桥和 bot 都是常驻服务。"""
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
        subprocess, "CREATE_NEW_PROCESS_GROUP", 0
    )


def _windows_start_bridge():
    """后台拉起 wcferry 桥；已经在了就直接返回。"""
    existing = bridge_pid()
    if existing:
        return {"ok": True, "pid": existing, "message": "桥已在运行"}
    if not _onebot_is_local():
        # 用户把 onebot 指向了远程服务，说明 macOS 那边（或别的机器）已经在
        # 提供 OneBot。再起一个本地桥只会占一个没人连的端口。
        return {
            "ok": False,
            "message": "onebot 指向远程地址，未启动本地 wcferry 桥；请确认远程 OneBot 可用",
        }
    path = stdout_path()
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "ab") as log_handle:
        process = subprocess.Popen(
            _windows_bridge_args(),
            cwd=ROOT,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            env=_windows_bridge_env(),
            creationflags=_windows_hidden_flags(),
        )
    time.sleep(2.5)
    if process.poll() is not None:
        return {
            "ok": False,
            "message": "桥启动后立即退出（退出码 %s），检查是否已装微信 3.9.12.51"
                       % process.returncode,
        }
    return {"ok": True, "pid": process.pid, "message": "桥已启动"}


def bot_pid():
    return _pid("-f", os.path.join(ROOT, "bot.py")) or _pid("-f", "bot.py")


def stop_supervisor():
    """停掉守护并等它真的退出。

    顺序很重要：守护是 bot 的父进程，先杀 bot 会在 1 秒后被打回来，
    表现成「点了停止但还在跑」「重启后起来的是旧进程」。
    """
    guard = supervisor_mod.status(state_dir())
    if not guard:
        return False
    pid = str(guard.get("pid"))
    if IS_WINDOWS:
        _windows_kill(pid, "supervisor.py")
    else:
        try:
            os.kill(int(pid), signal.SIGTERM)
        except (TypeError, ValueError, OSError):
            pass
        for _ in range(30):
            time.sleep(0.1)
            if not supervisor_mod.status(state_dir()):
                break
    return True


def start_bot():
    existing = bot_pid()
    if existing:
        return {"ok": True, "pid": existing, "message": "bot 已在运行"}
    missing = _missing_windows_dep()
    if missing:
        return {"ok": False, "message": missing}
    if IS_WINDOWS and not bridge_pid():
        # Windows 的 OneBot 接口由桥提供。只起 bot 的话它连 58080 会一直失败，
        # 界面上看是"bot 在跑但一条消息都不回"。
        started = _windows_start_bridge()
        if not started.get("ok"):
            return started
    path = stdout_path()
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "ab") as log_handle:
        process = subprocess.Popen(
            # 和命令行一样走守护：界面启动的机器人也应该在崩溃后自愈，
            # 否则「用 GUI 起的」和「用 botctl 起的」可靠性不一样。
            [pythonenv.interpreter(ROOT), os.path.join("botlib", "supervisor.py")],
            cwd=ROOT,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            start_new_session=not IS_WINDOWS,
            creationflags=_windows_hidden_flags() if IS_WINDOWS else 0,
        )
    time.sleep(1.5)
    if process.poll() is not None:
        return {
            "ok": False,
            "message": "bot 启动后立即退出，查看日志",
            "code": process.returncode,
        }
    return {"ok": True, "pid": process.pid, "message": "已启动"}


def stop_bot():
    # 守护模式必须先停守护，否则它会把刚停掉的 bot 重新拉起来。
    if stop_supervisor():
        time.sleep(0.6)
    pid = bot_pid()
    if not pid:
        if IS_WINDOWS:
            # Windows 的「停止」连桥一起收掉：只停 bot 的话桥还在收消息、
            # 还在往 36060 转发，用户会以为根本没停。
            if bridge_pid():
                return _windows_stop_bridge()
        return {"ok": True, "message": "bot 未运行"}
    if IS_WINDOWS:
        result = _windows_kill(pid, "bot.py")
        if bridge_pid():
            bridge_result = _windows_stop_bridge()
            if not bridge_result.get("ok"):
                result = bridge_result
        return result
    try:
        os.kill(int(pid), signal.SIGTERM)
    except (ProcessLookupError, ValueError):
        return {"ok": True, "message": "bot 已退出"}
    for _ in range(20):
        time.sleep(0.1)
        if not bot_pid():
            return {"ok": True, "message": "已停止"}
    return {"ok": False, "message": "停止超时，进程仍在"}


def _windows_stop_bridge():
    """先请求桥自己清理注入，再按进程兜底。

    直接 taskkill 会跳过 wcferry 的 cleanup()：spy.dll 还留在微信进程里，
    下次启动常常卡在「注入成功但 RPC 连不上」，只能重启微信。
    """
    pid = bridge_pid()
    if not pid:
        return {"ok": True, "message": "桥未运行"}
    cfg = _bridge_config()
    token = str(cfg.get("token") or "")
    host, port = _onebot_endpoint(cfg)
    request = urllib.request.Request(
        "http://%s:%d/shutdown" % (host, port),
        b"{}",
        {"Content-Type": "application/json", "Authorization": "Bearer " + token},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=4) as response:
            response.read()
    except (urllib.error.URLError, OSError):
        # 老版本桥没有这个路由，或者端口已经没了：继续走 taskkill。
        pass
    for _ in range(40):
        time.sleep(0.25)
        if not bridge_pid():
            return {"ok": True, "message": "桥已停止并清理注入"}
    return _windows_kill(pid, "wcferry_bridge.py")


def _windows_kill(pid, pattern):
    """Windows 用 taskkill 结束整棵进程树（bot 可能拉起子进程）。"""
    try:
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (subprocess.SubprocessError, OSError) as error:
        return {"ok": False, "message": f"{type(error).__name__}: {error}"}
    for _ in range(20):
        time.sleep(0.1)
        if not _pid("-f", pattern):
            return {"ok": True, "message": "已停止"}
    return {"ok": False, "message": "停止超时，进程仍在"}


def _missing_windows_dep():
    """Windows 启动前先查 python 依赖，比让子进程闪退后再翻日志直观。"""
    if not IS_WINDOWS:
        return ""
    try:
        import importlib.util

        if importlib.util.find_spec("wcferry") is None:
            return "缺少 wcferry：先运行 python -m pip install wcferry"
        if importlib.util.find_spec("PIL") is None:
            return "缺少 Pillow：先运行 python -m pip install pillow"
    except (ImportError, ValueError):
        pass
    return ""


def restart_bot():
    stop_bot()
    time.sleep(0.5)
    return start_bot()


def restart_stack():
    """一键按正确顺序重启 微信 / OneBot / bot。

    这里最容易踩的坑：原版微信和补丁版用的是同一个可执行名 `WeChat`，
    `pkill -x WeChat` 会一起杀掉，之后必须显式启动补丁版；否则 Gadget 不注入、
    事件永远进不来，而界面上只看到"微信在运行"。
    """
    if IS_WINDOWS:
        return _windows_restart_stack()
    script = os.path.join(ROOT, "wxbot.sh")
    if not os.path.exists(script):
        return {"ok": False, "message": "找不到 wxbot.sh"}
    # wxbot.sh 自己不会管守护，不停掉的话 bot 会被立刻拉回旧进程。
    stop_supervisor()
    try:
        result = subprocess.run(
            ["/bin/bash", script, "restart"],
            capture_output=True,
            text=True,
            timeout=120,
        )
    except subprocess.SubprocessError as error:
        return {"ok": False, "message": f"{type(error).__name__}: {error}"}
    output = ((result.stdout or "") + (result.stderr or "")).strip()
    return {
        "ok": result.returncode == 0,
        "message": output[-2000:] or ("退出码 %s" % result.returncode),
    }


def _windows_restart_stack():
    """Windows 链路：wcferry_bridge.py 注入并转发，bot.py 处理消息。

    wcferry 自己负责启动/注入微信，所以这里不能像 macOS 那样去杀微信：
    杀掉会让它重新扫码。只重启桥和 bot，顺序固定为「桥先、bot 后」，
    否则 bot 一启动就连不上 OneBot 接口。
    """
    missing = _missing_windows_dep()
    if missing:
        return {"ok": False, "message": missing}
    notes = []
    # 守护会立刻把 bot 拉回来，必须先停它；否则「重启链路」等于什么都没做。
    if stop_supervisor():
        notes.append("已停守护")
    bot = _pid("-f", "bot.py")
    if bot:
        result = _windows_kill(bot, "bot.py")
        notes.append("停止 bot：%s" % result.get("message", ""))
    # 桥放在 bot 之后停：先断 bot 的入站，再摘注入，顺序反了 bot 会把
    # 桥退出时的连接错误当成一次发送失败重试。
    if bridge_pid():
        result = _windows_stop_bridge()
        notes.append("停止桥：%s" % result.get("message", ""))
    time.sleep(0.5)
    path = stdout_path()
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "ab") as log_handle:
        bridge = subprocess.Popen(
            # 和「启动」按钮用同一套参数：同一份配置、同一个 token，
            # 否则手动重启后桥拿的是默认 MuseBot，而 bot 配的是别的一串。
            _windows_bridge_args(),
            cwd=ROOT,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            env=_windows_bridge_env(),
            creationflags=_windows_hidden_flags(),
        )
    time.sleep(3.0)
    if bridge.poll() is not None:
        notes.append("桥启动后立即退出（退出码 %s），检查是否已装微信 3.9.12.51"
                     % bridge.returncode)
        return {"ok": False, "message": "；".join(notes)}
    notes.append("桥已启动 PID %s" % bridge.pid)
    started = start_bot()
    notes.append(started.get("message") or "")
    return {"ok": bool(started.get("ok")), "message": "；".join(n for n in notes if n)}


def read_log(lines=200):
    # 和 bot.py 写日志用同一个函数，不各自实现一遍规则。
    path = logpath_mod.log_path(ROOT, CONFIG_PATH)
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as handle:
            if size > MAX_LOG_BYTES:
                handle.seek(size - MAX_LOG_BYTES)
            text = handle.read().decode("utf-8", "ignore")
    except FileNotFoundError:
        return {"text": "", "lines": 0, "path": path}
    rows = text.splitlines()[-max(1, lines):]
    return {"text": "\n".join(rows), "lines": len(rows), "path": path}


# ---------------------------------------------------------------- 记忆


def memory_path():
    return os.path.join(state_dir(), "MEMORY.md")


def read_memory():
    path = memory_path()
    store = MemoryStore(path)
    digest, entries = store.parse()
    return {
        "path": path,
        "digest": digest,
        "entries": entries[:30],
        "count": len(entries),
        "text": store.read(),
    }


# ---------------------------------------------------------------- 了解这个人


def profile_book():
    raw = read_config()
    # 和台账、记忆面板用同一个 state_dir()，否则用 WXBOT_STATE_DIR
    # 起隔离界面时，这一块会读正式目录，看着像"没学到东西"。
    state = state_dir()
    return profile_mod.ProfileBook(
        state,
        min_samples=int(raw.get("profile_min_samples") or 15),
        enabled=bool(raw.get("profile_learning", True)),
    )


def name_book():
    return names_mod.NameBook(state_dir())


def read_names():
    """谁是谁：微信 4.x 的入站事件只有 wxid，名字靠引用消息里学。

    这里把「已知的名字」和「对话里出现过、但还没有名字的 wxid」一起列出来，
    否则面板只会显示已经学到的那几个，剩下的人要人肉去翻开记录找。
    """
    book = name_book()
    known = {item["wxid"]: item for item in book.stats()}
    unknown, seen = [], set()
    for key, value in profile_book().stats().items():
        uid = key[5:] if key.startswith("user:") else ""
        if not uid or uid in known or uid in seen:
            continue
        seen.add(uid)
        unknown.append({"wxid": uid, "name": "", "src": "", "ts": value.get("updated") or 0})
    rows = sorted(known.values(), key=lambda i: i.get("ts") or 0, reverse=True) + unknown
    return {
        "path": book.path,
        "count": len(known),
        "missing": len(unknown),
        "items": rows,
    }


def save_name(payload):
    action = str(payload.get("action") or "save")
    wxid = str(payload.get("wxid") or "").strip()
    if action == "forget":
        if not wxid:
            raise ValueError("缺少 wxid")
        name_book().forget(wxid)
        return read_names()
    if not wxid:
        raise ValueError("缺少 wxid")
    if not name_book().set_manual(wxid, str(payload.get("name") or "")):
        raise ValueError("名字为空或没写进去")
    return read_names()


def sync_names_from_contacts(payload):
    """从微信本地通讯录导入名字（含群昵称）。

    界面上的按钮会走到这里：让脚本导出一次 contact.db，再把结果写进
    names.json。微信没登录 / 脚本还没抓到 DB key 时给出明确原因，别假装成功。
    """
    raw = read_config()
    cfg = config_mod.normalize(raw, base_dir=ROOT)
    if sys.platform.startswith("win"):
        # Windows 没有容器和 DB key：通讯录由 wcferry 桥在登录后导出到
        # state_dir（也可以手动跑 wcferry_bridge.py --contacts 指定路径）。
        data, source = contacts_mod.load_export(
            max_age=0, extra_dirs=(state_dir(), ROOT)
        )
        if not data:
            raise ValueError(
                "还没有通讯录导出：先启动 wcferry_bridge.py 并登录微信，"
                "桥会自动写 contacts_export.json"
            )
        book = name_book()
        added, total, _ = contacts_mod.import_into(book, data)
        result = read_names()
        result["imported"] = added
        result["found"] = total
        result["source"] = source
        return result
    dirs = []
    for root in media_mod.wx_roots(cfg):
        path = os.path.join(str(root).rstrip("/"), "db_storage")
        if os.path.isdir(path) and path not in dirs:
            dirs.append(path)
    if not dirs:
        raise ValueError("没有配置微信数据目录（wechat_files_dir），无法读通讯录")
    timeout = float(payload.get("timeout") or 25)
    data, source = contacts_mod.request_export(dirs, timeout=max(3.0, min(60.0, timeout)))
    if not data:
        raise ValueError(source)
    book = name_book()
    added, total, _ = contacts_mod.import_into(book, data)
    names_mod.sync_to_hooks(book)
    result = read_names()
    result["imported"] = added
    result["found"] = total
    result["source"] = source
    return result


def profile_key(raw):
    """GUI 传进来的 key 统一成"人"的 key。

    新版按人存（user:<wxid>）；界面上的会话列表还是群/私聊两种，
    所以 group:xxx@chatroom 这种旧写法要能落到群里某个具体的人，
    找不到就原样返回，由调用方判断。
    """
    text = str(raw or "").strip()
    if not text:
        return ""
    if text.startswith("user:"):
        return text
    return prompts_mod.normalize_key(text)


def read_profile():
    book = profile_book()
    names_book = name_book()
    data = book.stats()
    raw = read_config()
    min_samples = int(raw.get("profile_min_samples") or 15)
    chats = {item["key"]: item for item in _chat_index()}
    rows = []
    for key, value in data.items():
        # 键是 user:<wxid>，会话索引里也是同一个 key；群里的人显示 wxid，
        # 名字从 profile.json 里学到的那份拿（写入时记了 name）。
        meta = chats.get(key) or {}
        statements, feedback, mute = [], [], []
        try:
            with open(book.profile_path, encoding="utf-8") as handle:
                entry = (json.load(handle) or {}).get(key) or {}
            statements = [
                {"text": s.get("text", ""), "key": s.get("key", ""), "conf": s.get("conf", 0)}
                for s in entry.get("statements") or []
            ]
            feedback = entry.get("feedback") or []
            mute = entry.get("mute") or []
        except (OSError, ValueError):
            pass
        rows.append(
            {
                "key": key,
                "name": (names_book.resolve(key[5:]) if key.startswith("user:") else "")
                        or value.get("name") or meta.get("name") or key,
                "statements": statements,
                "feedback": feedback,
                "mute": mute,
                "note": value.get("note") or "",
                "updated": value.get("updated"),
            }
        )
    # 有内容的排前面，空样本（只有 note）垫底，免得面板一打开全是"还不够了解"。
    rows.sort(key=lambda item: (bool(item["statements"]), item.get("updated") or 0), reverse=True)
    return {
        "path": book.profile_path,
        "events_path": book.events_path,
        "min_samples": min_samples,
        "enabled": bool(raw.get("profile_learning", True)),
        "count": sum(1 for item in rows if item["statements"]),
        "chats": _chat_index(),
        "people": _people_index(),
        "items": rows,
    }


def profile_feedback(payload):
    book = profile_book()
    key = profile_key(str(payload.get("key") or ""))
    text = str(payload.get("text") or "").strip()
    if not key or not text:
        raise ValueError("要说明是哪条会话、补充什么")
    book.feedback(key, text, mute=str(payload.get("mute") or ""))
    book.refresh(key)
    return read_profile()


def forget_profile(payload):
    """删掉某条会话的了解，不动原始事件。"""
    key = profile_key(str(payload.get("key") or ""))
    if not key:
        raise ValueError("缺少会话 key")
    book = profile_book()
    try:
        with open(book.profile_path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        data = {}
    if key in data:
        data.pop(key, None)
        book._save(data)
    return read_profile()


def clear_memory():
    path = memory_path()
    with _write_lock:
        MemoryStore(path).clear()
    return read_memory()


# ---------------------------------------------------------------- 控制端提醒与媒体


def normalized_config():
    cfg = config_mod.normalize(read_config(), base_dir=ROOT)
    # WXBOT_STATE_DIR 是 GUI 的隔离开关；默认媒体目录也要跟着它走，
    # 否则临时验证会偷偷列正式目录下的 control_inbox。
    state = state_dir()
    cfg["state_dir"] = state if os.path.isabs(state) else os.path.join(ROOT, state)
    return cfg


def _schedule_book():
    return ScheduleBook(os.path.join(state_dir(), "schedules.json"))


def _inside_path(root, path):
    try:
        return os.path.commonpath([root, path]) == root
    except ValueError:
        return False


def read_schedule(include_done=True, limit=MAX_SCHEDULE_ITEMS):
    """读取提醒列表，按到期时间排序并限制返回数量。

    提醒由 bot.py 的后台线程执行。面板只读写同一个 schedules.json，
    不启动第二套执行器，也不会把 pending 改成 claimed。
    """
    book = _schedule_book()
    all_items = book.list(include_done=True)
    pending = sum(
        1 for row in all_items if row.get("status") in ("pending", "claimed")
    )
    items = all_items
    if not include_done:
        items = [row for row in items if row.get("status") in ("pending", "claimed")]
    # 待发送的排前面（按到期时间），已结束的按最近更新倒序。
    active = sorted(
        (row for row in items if row.get("status") in ("pending", "claimed")),
        key=lambda row: row.get("due") or 0,
    )
    done = sorted(
        (row for row in items if row.get("status") not in ("pending", "claimed")),
        key=lambda row: row.get("updated") or row.get("due") or 0,
        reverse=True,
    )
    items = active + done
    limit = max(1, min(MAX_SCHEDULE_ITEMS, int(limit or MAX_SCHEDULE_ITEMS)))
    total = len(items)
    items = items[:limit]
    return {
        "ok": True,
        "path": os.path.join(state_dir(), "schedules.json"),
        "items": items,
        "count": len(items),
        "total": total,
        "pending": pending,
        "limited": total > limit,
    }


def read_media():
    """只列控制媒体根目录的直接文件；不递归、不跟出根目录。"""
    cfg = normalized_config()
    root = control_mod.media_root(cfg)
    real_root = os.path.realpath(root)
    files = []
    error = ""
    try:
        with os.scandir(real_root) as entries:
            for entry in entries:
                if len(files) >= MAX_MEDIA_FILES:
                    break
                try:
                    # 不跟随符号链接：目录内一个指向外部的链接也不能把外部路径列出来。
                    if not entry.is_file(follow_symlinks=False):
                        continue
                    path = os.path.realpath(entry.path)
                    if not _inside_path(real_root, path) or not os.path.isfile(path):
                        continue
                    stat = os.stat(path)
                    name = os.path.basename(path)
                    if not name:
                        continue
                    files.append({
                        "name": name,
                        "bytes": int(stat.st_size),
                        "ext": os.path.splitext(name)[1].lower(),
                        "mtime": int(stat.st_mtime),
                    })
                except (OSError, ValueError):
                    continue
    except OSError as exc:
        error = str(exc)
    files.sort(key=lambda item: (-item["mtime"], item["name"].lower()))
    return {
        "ok": not error,
        "dir": real_root,
        "files": files,
        "count": len(files),
        "bytes": sum(item["bytes"] for item in files),
        "max_image_mb": cfg["control_max_image_mb"],
        "max_file_mb": cfg["control_max_file_mb"],
        "limited": len(files) >= MAX_MEDIA_FILES,
        "error": error,
    }


def schedule_action(payload):
    """GUI 的提醒写操作；参数校验复用 ScheduleBook 的边界。"""
    action = str(payload.get("action") or "list").strip().lower()
    if action == "list":
        return read_schedule(include_done=bool(payload.get("all", True)))
    book = _schedule_book()
    if action == "add":
        targets = payload.get("targets")
        if isinstance(targets, str):
            targets = [targets]
        if not isinstance(targets, list):
            raise ValueError("targets 必须是数组")
        try:
            item = book.add(
                targets,
                payload.get("text"),
                payload.get("when"),
                source="gui",
            )
        except ScheduleError as error:
            raise ValueError(str(error)) from error
        result = read_schedule()
        result["item"] = item
        return result
    if action == "cancel":
        task_id = str(payload.get("id") or "").strip()
        try:
            cancelled = book.cancel(task_id)
        except ScheduleError as error:
            raise ValueError(str(error)) from error
        if not cancelled:
            raise ValueError("没有找到可取消的提醒（只有 pending/claimed 能取消）")
        result = read_schedule()
        result["id"] = task_id
        return result
    raise ValueError("action 只能是 list、add 或 cancel")


def schedule_summary():
    data = read_schedule()
    return {
        "pending": data["pending"],
        "count": data["count"],
        "path": data["path"],
    }


def media_summary():
    data = read_media()
    return {
        "dir": data["dir"],
        "count": data["count"],
        "bytes": data["bytes"],
        "max_image_mb": data["max_image_mb"],
        "max_file_mb": data["max_file_mb"],
    }


# ---------------------------------------------------------------- 后台任务


def read_tasks(include_all=True):
    """Read the queue shared with dsh-onebot-control; GUI never executes it."""
    if include_all:
        return tasks_mod.summary(state_dir())
    items = tasks_mod.list_tasks(state_dir(), include_all=False)
    return {
        "ok": True,
        "items": items,
        "active": sum(
            1 for task in items if task.get("state") in tasks_mod.ACTIVE_STATES
        ),
        "total": len(items),
        "root": tasks_mod.task_root(state_dir()),
    }


def read_task(task_id):
    return {"ok": True, "task": tasks_mod.detail(state_dir(), task_id)}


def task_action(payload):
    action = str((payload or {}).get("action") or "").strip().lower()
    if action == "dispatch":
        task = tasks_mod.dispatch(
            state_dir(),
            payload.get("title"),
            payload.get("instructions"),
        )
        return {"ok": True, "task": task, "message": "已加入共享队列，由 DSH 插件执行"}
    if action == "cancel":
        task = tasks_mod.cancel(state_dir(), payload.get("id"))
        return {"ok": True, "task": task, "message": "已请求取消"}
    raise ValueError("action 只能是 dispatch 或 cancel")


def _admin_transport():
    """构造只用于管理员通知的发送器；测试可替换这个函数。"""
    cfg = normalized_config()
    return OneBotTransport(
        cfg["onebot"],
        cfg["token"],
        timeout_seconds=min(12, cfg["send_timeout_seconds"]),
    )


def notify_admin(payload):
    """向配置里的 admin_target 发一条测试通知。

    目标永远来自 bot_config.json，浏览器只能提供正文。这样即使页面被
    跨站脚本诱导，也不能把通知改发到别的会话。
    """
    text = str((payload or {}).get("text") or "").strip()
    if not text:
        raise ValueError("通知内容不能为空")
    if "\n" in text or "\r" in text:
        raise ValueError("通知必须是一行")
    if len(text) > control_mod.MAX_TEXT_CHARS:
        raise ValueError(f"通知超过 {control_mod.MAX_TEXT_CHARS} 字上限")
    cfg = normalized_config()
    target = str(cfg.get("admin_target") or "").strip()
    if target.startswith(("group:", "user:")):
        target = target.split(":", 1)[1].strip()
    if not target:
        raise ValueError("管理员目标未配置（admin_target）")
    outcome = _admin_transport().send(
        target,
        text,
        confirm_seconds=min(8.0, cfg["echo_confirm_seconds"]),
    )
    result = outcome.as_dict()
    result.update({"ok": bool(outcome.ok), "target": target, "text": text[:80]})
    return result


# ---------------------------------------------------------------- 表情包词典


def sticker_book_path():
    return os.path.join(state_dir(), "sticker_book.json")


def read_stickers():
    from botlib.stickers import StickerBook

    path = sticker_book_path()
    book = StickerBook(path)
    rows = book.entries()
    # 最新的在前更好看；book.entries 按写入顺序，这里反向。
    rows.reverse()
    return {"path": path, "count": book.count(), "entries": rows}


# ---------------------------------------------------------------- 分群组提示词


def prompts_path():
    return os.path.join(state_dir(), "group_prompts.json")


def _chat_index():
    """会话清单，带上群名，给提示词面板做下拉。

    把台账里出现过的会话直接搬过来，省得用户手抄 19 位的群 id。
    """
    book = name_book()
    items = []
    for item in transcript_mod.index(state_dir()):
        # 私聊的 key 是 user:<wxid>：台账里记的名字可能是几天前写的 wxid，
        # 现在学到了名字就换成名字，界面和提示词面板才一致。
        name = item.get("name") or item["key"]
        key = item["key"]
        if key.startswith("user:"):
            name = book.resolve(key[5:], name)
        items.append(
            {
                "key": key,
                "name": name,
                "chat_type": item.get("chat_type") or "private",
                "last_ts": item.get("last_ts") or 0,
            }
        )
    return items


def _people_index():
    """人名清单，给"补充一条了解"做下拉。

    了解是按人存的（user:<wxid>），和会话不是一回事：一个群里两个人
    就有两份了解。名单从 events.jsonl 里扫出来，带上学到的最新昵称。
    """
    people, seen = [], set()
    book = profile_book()
    names_book = name_book()
    names = {}
    for key, value in book.stats().items():
        if value.get("name"):
            names[key] = value["name"]
    try:
        with open(book.events_path, encoding="utf-8") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                key = row.get("p") or ""
                if not key or key in seen:
                    continue
                seen.add(key)
                names.setdefault(key, row.get("s") or key)
                people.append({"key": key, "name": names[key], "last_ts": row.get("t") or 0})
    except OSError:
        pass
    # 只有了解、没有原始记录时（被 purge 过）也要能选到。
    for key, name in names.items():
        if key not in seen:
            people.append({"key": key, "name": name, "last_ts": 0})
    # 名字以 names.json 为准（可能刚在「谁是谁」里手动补过）。
    for person in people:
        key = person["key"]
        if key.startswith("user:"):
            person["name"] = names_book.resolve(key[5:], person["name"] or key)
    people.sort(key=lambda item: item["last_ts"], reverse=True)
    return people


def read_prompts():
    book = prompts_mod.PromptBook(prompts_path())
    entries = book.items()
    raw = read_config()
    default_persona = config_mod.normalize(raw, base_dir=ROOT).get("persona") or ""
    return {
        "path": prompts_path(),
        "count": len(entries),
        "entries": entries,
        "chats": _chat_index(),
        "default_persona": default_persona,
    }


def save_prompt(payload):
    key = str(payload.get("key") or "").strip()
    if not key:
        raise ValueError("先选一个群或私聊")
    book = prompts_mod.PromptBook(prompts_path())
    saved = book.save(
        key,
        persona=str(payload.get("persona") or ""),
        extra=str(payload.get("extra") or ""),
    )
    result = read_prompts()
    result["saved"] = saved
    result["saved_key"] = prompts_mod.normalize_key(key)
    return result


def delete_prompt(payload):
    key = str(payload.get("key") or "").strip()
    if not key:
        raise ValueError("先选一个群或私聊")
    book = prompts_mod.PromptBook(prompts_path())
    removed = book.delete(key)
    result = read_prompts()
    result["removed"] = removed
    return result


# ---------------------------------------------------------------- 试发


def test_send(target, text, is_group, at_self):
    raw = read_config()
    cfg = config_mod.normalize(raw, base_dir=ROOT)
    from botlib.transport import OneBotTransport

    # 界面上等 40 秒会被当成卡死；试发只用来确认链路，超时收窄。
    transport = OneBotTransport(
        cfg["onebot"], cfg["token"], timeout_seconds=min(12, cfg["send_timeout_seconds"])
    )
    at_list = [cfg["bot_wxid"]] if (is_group and at_self and cfg["bot_wxid"]) else []
    outcome = transport.send(
        target,
        text,
        at_list=at_list,
        confirm_seconds=min(8.0, cfg["echo_confirm_seconds"]),
    )
    return outcome.as_dict()


def probe_model():
    raw = read_config()
    cfg = config_mod.normalize(raw, base_dir=ROOT)
    from botlib import llm

    started = time.time()
    reply = llm.complete(
        cfg=cfg,
        messages=[
            {"role": "system", "content": "只回复两个字：收到"},
            {"role": "user", "content": "连通测试"},
        ],
        timeout=20,
    )
    return {"ok": True, "ms": int((time.time() - started) * 1000), "reply": reply[:120]}


# ---------------------------------------------------------------- HTTP


class Handler(BaseHTTPRequestHandler):
    server_version = "wxbot-gui/" + version_mod.read()

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._send_file(INDEX_PATH, "text/html; charset=utf-8")
        elif path.startswith("/api/") and not self._trusted():
            self._json({"ok": False, "error": "forbidden origin"}, 403)
        elif path == "/api/state":
            self._json(
                {
                    "config": config_view(),
                    "probe": probe.collect(read_config()),
                    "memory": read_memory(),
                    "profile": read_profile(),
                    "names": read_names(),
                    "stickers": read_stickers(),
                    "prompts": read_prompts(),
                    "schedule": schedule_summary(),
                    "media": media_summary(),
                    "runtime": runtime_view(),
                    "autostart": _autostart_enabled(),
                }
            )
        elif path == "/api/schedule":
            self._json(read_schedule())
        elif path == "/api/media":
            self._json(read_media())
        elif path == "/api/tasks":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            task_id = str((query.get("id") or [""])[0]).strip()
            try:
                self._json(read_task(task_id) if task_id else read_tasks())
            except tasks_mod.TaskNotFound as error:
                self._json({"ok": False, "error": str(error)}, 404)
            except ValueError as error:
                self._json({"ok": False, "error": str(error)}, 400)
        elif path == "/api/log":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            try:
                lines = int((query.get("lines") or ["200"])[0])
            except ValueError:
                lines = 200
            self._json(read_log(max(20, min(2000, lines))))
        elif path == "/api/deploy":
            self._json(deploy.patch_status())
        elif path == "/api/chats":
            # 带上实际读取的目录：界面直接显示出来，省得"这数据是哪来的"靠猜。
            # 验界面请用 WXBOT_STATE_DIR 指到临时目录，别往正式目录写测试数据。
            self._json(
                {
                    "ok": True,
                    "state_dir": state_dir(),
                    "override": bool(os.environ.get("WXBOT_STATE_DIR")),
                    # 走 _chat_index 而不是裸的 index()：它会把 user:<wxid>
                    # 换成学到的名字，否则这里永远显示 wxid。
                    "items": _chat_index(),
                }
            )
        elif path == "/api/chat":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            key = str((query.get("key") or [""])[0])
            try:
                limit = int((query.get("limit") or ["200"])[0])
            except ValueError:
                limit = 200
            if not key:
                self._json({"ok": False, "error": "缺少 key"}, 400)
            else:
                self._json(
                    {
                        "ok": True,
                        "key": key,
                        "items": transcript_mod.read(
                            state_dir(), key, max(20, min(1000, limit))
                        ),
                    }
                )
        else:
            self._json({"ok": False, "error": "not found"}, 404)

    def do_POST(self):
        if not self._trusted():
            self._json({"ok": False, "error": "forbidden origin"}, 403)
            return
        path = urllib.parse.urlparse(self.path).path
        try:
            payload = self._read_json()
        except ValueError as error:
            self._json({"ok": False, "error": str(error)}, 400)
            return

        try:
            if path == "/api/config":
                self._json({"ok": True, "config": apply_config(payload)})
            elif path == "/api/control":
                action = str(payload.get("action") or "")
                handler = {
                    "start": start_bot,
                    "stop": stop_bot,
                    "restart": restart_bot,
                    "restart-stack": restart_stack,
                }.get(action)
                if handler is None:
                    self._json({"ok": False, "error": "未知操作 " + action}, 400)
                else:
                    self._json(handler())
            elif path == "/api/memory":
                action = str(payload.get("action") or "read")
                self._json(clear_memory() if action == "clear" else read_memory())
            elif path == "/api/schedule":
                self._json(schedule_action(payload))
            elif path == "/api/tasks":
                self._json(task_action(payload))
            elif path == "/api/notify":
                result = notify_admin(payload)
                if not result.get("ok"):
                    result["error"] = result.get("detail") or "通知未送达"
                    self._json(result, 502)
                else:
                    self._json(result)
            elif path == "/api/profile":
                action = str(payload.get("action") or "read")
                if action == "feedback":
                    self._json({"ok": True, "profile": profile_feedback(payload)})
                elif action == "forget":
                    self._json({"ok": True, "profile": forget_profile(payload)})
                else:
                    self._json(read_profile())
            elif path == "/api/names":
                if str(payload.get("action") or "") == "contacts":
                    self._json({"ok": True, "names": sync_names_from_contacts(payload)})
                else:
                    self._json({"ok": True, "names": save_name(payload)})
            elif path == "/api/deploy":
                action = str(payload.get("action") or "")
                if action == "autostart":
                    from botlib import autostart as autostart_mod

                    enabled = bool(payload.get("enabled"))
                    ok, detail = (
                        autostart_mod.install() if enabled
                        else autostart_mod.uninstall()
                    )
                    self._json({"ok": ok, "enabled": autostart_mod.status(),
                                "detail": detail})
                    return
                if action == "autostart-status":
                    from botlib import autostart as autostart_mod

                    self._json({"ok": True, "enabled": autostart_mod.status()})
                    return
                if action == "patch":
                    self._json(deploy.make_patched_app(
                        source=str(payload.get("source") or ""),
                        name=str(payload.get("name") or "WeChat-Bot"),
                        bundle_id=str(payload.get("bundle_id") or ""),
                    ))
                elif action == "bundle":
                    self._json(deploy.build_bundle(
                        str(payload.get("target") or ""),
                        include_installer=bool(payload.get("installer", True)),
                    ))
                elif action == "all":
                    self._json(deploy.deploy_all())
                else:
                    self._json(deploy.patch_status())
            elif path == "/api/stickers":
                action = str(payload.get("action") or "read")
                if action == "clear":
                    with _write_lock:
                        try:
                            os.unlink(sticker_book_path())
                        except FileNotFoundError:
                            pass
                    self._json(read_stickers())
                else:
                    self._json(read_stickers())
            elif path == "/api/prompts":
                action = str(payload.get("action") or "read")
                if action == "save":
                    self._json({"ok": True, "prompts": save_prompt(payload)})
                elif action == "delete":
                    self._json({"ok": True, "prompts": delete_prompt(payload)})
                else:
                    self._json({"ok": True, "prompts": read_prompts()})
            elif path == "/api/test-send":
                target = str(payload.get("target") or "").strip()
                text = str(payload.get("text") or "").strip()
                if not target or not text:
                    self._json({"ok": False, "error": "目标和内容都不能为空"}, 400)
                else:
                    self._json(
                        test_send(
                            target,
                            text,
                            bool(payload.get("is_group")),
                            bool(payload.get("at_self")),
                        )
                    )
            elif path == "/api/test-model":
                self._json(probe_model())
            else:
                self._json({"ok": False, "error": "not found"}, 404)
        except ValueError as error:
            self._json({"ok": False, "error": str(error)}, 400)
        except Exception as error:  # 界面要看到真实原因，而不是空白
            self._json({"ok": False, "error": f"{type(error).__name__}: {error}"}, 500)

    def _trusted(self):
        host = str(self.headers.get("Host") or "")
        if not re.match(r"^(127\.0\.0\.1|localhost)(:\d+)?$", host):
            return False
        # Browsers send Sec-Fetch-Site on cross-origin requests.  Reject the
        # browser-generated cross-site values even when Origin is stripped.
        fetch_site = str(self.headers.get("Sec-Fetch-Site") or "").lower()
        if fetch_site in ("cross-site", "same-site"):
            return False
        origin = self.headers.get("Origin")
        if origin and not re.match(
            r"^http://(127\.0\.0\.1|localhost)(:\d+)?$", str(origin)
        ):
            return False
        return True

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ValueError("Content-Length 无效")
        if length <= 0:
            return {}
        if length > 1_000_000:
            raise ValueError("请求太大")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ValueError("请求不是合法 JSON")
        return data if isinstance(data, dict) else {}

    def _send_file(self, path, content_type):
        try:
            with open(path, "rb") as handle:
                body = handle.read()
        except FileNotFoundError:
            self._json({"ok": False, "error": "index.html 缺失"}, 500)
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._security_headers()
        self.end_headers()
        self.wfile.write(body)

    def _json(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._security_headers()
        self.end_headers()
        self.wfile.write(body)

    def _security_headers(self):
        """本地页面只允许加载自己的资源，且不允许被别的页面嵌套。"""
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; "
            "style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; "
            "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'",
        )

    def log_message(self, *args):
        pass


def main():
    host = os.environ.get("WXBOT_GUI_HOST", "127.0.0.1")
    port = instance_mod.gui_port()
    # Windows 的 SO_REUSEADDR 允许两个 GUI 绑同一端口，表现成「界面时好时坏」。
    class Server(netutil.WindowsExclusiveBind, ThreadingHTTPServer):
        allow_reuse_address = netutil.reuse_address()

    try:
        server = Server((host, port), Handler)
    except OSError as error:
        print(netutil.bind_error(port, error), file=sys.stderr, flush=True)
        return 1
    server.daemon_threads = True
    print(f"管理界面 http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    main()
