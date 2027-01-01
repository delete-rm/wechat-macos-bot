"""检查微信 / Gadget(或 wcferry 桥) / OneBot / bot 四个组件是否在跑。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from botlib import logpath as logpath_mod  # noqa: E402
from botlib import instance as instance_mod  # noqa: E402

BOT_URL = "http://127.0.0.1:36060"
ONEBOT_URL = "http://127.0.0.1:58080"
IS_WINDOWS = sys.platform.startswith("win")


def _onebot_url(cfg=None):
    """配置里的 onebot 地址；解析不出就用默认值。

    桥的监听端口由 `gui/server.py` 按同一个配置拼出来，两边必须一致，
    否则界面上永远是「58080 未响应」，而桥其实在别的端口跑得好好的。
    """
    raw = str((cfg or {}).get("onebot") or "").strip()
    if not raw:
        return ONEBOT_URL
    if "//" not in raw:
        raw = "//" + raw
    parsed = urllib.parse.urlsplit(raw)
    host = parsed.hostname or "127.0.0.1"
    try:
        port = int(parsed.port or 58080)
    except ValueError:
        port = 58080
    return "http://%s:%d" % (host, port)


def _run(args, timeout=3):
    try:
        result = subprocess.run(
            args, capture_output=True, text=True, timeout=timeout
        )
        return result.returncode == 0, (result.stdout or "").strip()
    except (subprocess.SubprocessError, FileNotFoundError, OSError):
        return False, ""


def _run_hidden(args, timeout=3):
    """Windows 上不要把 PowerShell 窗口闪到用户脸上。"""
    extra = {}
    if IS_WINDOWS:
        info = subprocess.STARTUPINFO()
        info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        info.wShowWindow = 0  # SW_HIDE
        extra["startupinfo"] = info
        extra["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        result = subprocess.run(
            args, capture_output=True, text=True, timeout=timeout, **extra
        )
        return result.returncode == 0, (result.stdout or "").strip()
    except (subprocess.SubprocessError, FileNotFoundError, OSError, ValueError):
        return False, ""


def _pid(field, pattern):
    """按关键字找 PID，优先认出「本目录」的那一个。

    `pgrep -f bot.py` 会命中同机所有副本；升级后新旧两份同时在跑时，界面会
    把旧副本的 PID 显示成自己的。三种情况：
      * 命令行里有本仓库绝对路径 → 就是它（botctl / 守护都是绝对路径启动）；
      * 只有一个候选 → 用它（用户手动 `cd 仓库 && python bot.py` 时是相对路径）；
      * 多个候选且都对不上路径 → 返回 None，宁可显示未运行也不张冠李戴。
    """
    candidates = _pids(field, pattern)
    if not candidates:
        return None
    for pid in candidates:
        if _command_has_root(pid):
            return pid
    return candidates[0] if len(candidates) == 1 else None


def _pids(field, pattern):
    if IS_WINDOWS:
        found = _windows_pid(pattern)
        return [found] if found else []
    ok, out = _run(["/usr/bin/pgrep", field, pattern])
    if not ok or not out:
        return []
    return [line.strip() for line in out.splitlines() if line.strip()]


def _pid_any(field, pattern):
    if IS_WINDOWS:
        return _windows_pid(pattern)
    ok, out = _run(["/usr/bin/pgrep", field, pattern])
    if not ok or not out:
        return None
    first = out.splitlines()[0].strip()
    return first or None


def _command_has_root(pid):
    ok, out = _run(["/bin/ps", "-o", "command=", "-p", str(pid)])
    if not ok or not out:
        return False
    root = os.path.realpath(ROOT)
    if root in out:
        return True
    # 用户手动 `cd 仓库 && python bot.py` 时命令行里只有脚本名或相对路径。
    # 用进程的 cwd 兜底，避免把「本目录的实例」误判成别人的。
    ok, cwd = _run(["/usr/sbin/lsof", "-a", "-p", str(pid), "-d", "cwd", "-Fn"])
    if ok:
        for line in cwd.splitlines():
            if line.startswith("n"):
                try:
                    if os.path.realpath(line[1:]) == root:
                        return True
                except OSError:
                    pass
    try:
        return False
    except OSError:
        return False


def _port_listening(port):
    if IS_WINDOWS:
        return _windows_port_listening(port)
    ok, out = _run(["/usr/sbin/lsof", "-nP", "-iTCP:%d" % port, "-sTCP:LISTEN"])
    return ok and bool(out.strip())


def _windows_pid(pattern):
    """Windows 没有 pgrep；用 PowerShell 查命令行里包含关键字的进程。

    要排除 powershell/pwsh 自身：查询脚本的 CommandLine 里就含目标关键字，
    不排除会把「探针自己」当成在跑的 bot。
    """
    script = (
        "Get-CimInstance Win32_Process | "
        "Where-Object { $_.Name -notmatch '^(powershell|pwsh)' "
        "-and $_.CommandLine -like '*%s*' } | "
        "Select-Object -First 1 -ExpandProperty ProcessId"
    ) % str(pattern).replace("'", "''")
    ok, out = _run_hidden(["powershell", "-NoProfile", "-Command", script], timeout=6)
    if not ok or not out.strip():
        return None
    first = out.splitlines()[-1].strip()
    return first or None


def _windows_port_listening(port):
    script = (
        "Get-NetTCPConnection -State Listen -LocalPort %d "
        "-ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty OwningProcess"
    ) % int(port)
    ok, out = _run_hidden(["powershell", "-NoProfile", "-Command", script], timeout=6)
    return ok and bool(out.strip())


def _http_json(url, timeout=2.0, payload=None):
    try:
        if payload is None:
            request = urllib.request.Request(url, method="GET")
        else:
            request = urllib.request.Request(
                url,
                json.dumps(payload).encode("utf-8"),
                {"Content-Type": "application/json"},
                method="POST",
            )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        return {"__http_error": error.code}
    except (urllib.error.URLError, OSError, ValueError):
        return None


APP_CANDIDATES = (
    "~/Applications/WeChat-421.app",
    "~/Applications/WeChat-Bot.app",
    "~/Applications/WeChat-415.app",
    "~/Applications/WeChat-Hook.app",
)

# 补丁版可以是任意名字（WeChat-Bot.app / WeChat-Bot-bH0432.app / …）。
# 写死一份清单，换一次打包就得改代码，而且探针会一直盯着一个早就被删掉的旧路径，
# 界面显示"未安装"、实际补丁版正在跑。所以主判据是 lsappinfo 里正在跑的进程，
# 目录扫描只作为兜底。
APP_DIRS = ("~/Applications", "/Applications")


def _has_gadget(app_path):
    """补丁版的标志：Mach-O 里带了 FridaGadget 的 load command。"""
    binary = os.path.join(app_path, "Contents", "MacOS", "WeChat")
    ok, out = _run(["/usr/bin/otool", "-L", binary])
    return ok and "FridaGadget" in out


def patched_apps():
    """所有装了 WeChat 的 .app：固定候选 + 目录扫描 + 当前正在跑的那个。"""
    seen = {}
    for pattern in APP_CANDIDATES:
        path = os.path.expanduser(pattern)
        if os.path.isdir(path):
            seen[path] = True
    for directory in APP_DIRS:
        base = os.path.expanduser(directory)
        try:
            names = sorted(os.listdir(base))
        except OSError:
            continue
        for name in names:
            if not name.lower().startswith("wechat") or not name.endswith(".app"):
                continue
            path = os.path.join(base, name)
            if os.path.isdir(path):
                seen[path] = True
    running = running_wechat_binary()
    if running.endswith("/Contents/MacOS/WeChat"):
        seen[os.path.dirname(os.path.dirname(os.path.dirname(running)))] = True
    found = [{"path": path, "name": os.path.basename(path), "patched": _has_gadget(path)} for path in seen]
    # 带 Gadget 的排前面：界面默认展示真正能用的那个
    found.sort(key=lambda item: (not item["patched"], item["path"]))
    return found


def running_wechat_binary():
    """当前在跑的微信可执行文件路径。用 lsof 拿，比 ps 里的相对路径可靠。"""
    # `_pid("-x", "WeChat")` 只返回第一个匹配。原版和补丁版进程名都叫 WeChat，
    # 谁先启动谁被选中，于是探针经常把"原版在跑"当成结论，而补丁版的消息链路
    # 明明通着。这里遍历全部同名进程，优先返回带 Gadget 的那个。
    ok, out = _run(["/usr/bin/pgrep", "-x", "WeChat"])
    if not ok or not out.strip():
        return ""
    fallback = ""
    for pid in out.split():
        ok, files = _run(["/usr/sbin/lsof", "-nP", "-p", pid, "-a", "-d", "txt"])
        if not ok:
            continue
        for line in files.splitlines():
            if not line.rstrip().endswith("/Contents/MacOS/WeChat"):
                continue
            binary = line.rsplit(" ", 1)[-1].strip()
            if _binary_has_gadget(binary):
                return binary
            fallback = fallback or binary
    return fallback


def _binary_has_gadget(binary):
    ok, out = _run(["/usr/bin/otool", "-L", binary])
    return ok and "FridaGadget" in out


def _pid_for_binary(binary):
    """给定可执行文件路径，找出对应进程 PID（进程名都是 WeChat，只能靠路径区分）。"""
    ok, out = _run(["/usr/bin/pgrep", "-x", "WeChat"])
    if not ok or not out.strip():
        return None
    for pid in out.split():
        ok, files = _run(["/usr/sbin/lsof", "-nP", "-p", pid, "-a", "-d", "txt"])
        if not ok:
            continue
        for line in files.splitlines():
            if line.rstrip() == binary or line.rstrip().endswith(" " + binary):
                return pid
    return None


def bot_health():
    data = _http_json(_bot_url() + "/health")
    if isinstance(data, dict) and data.get("ok"):
        # 端口能通不代表是本目录起的：同机可能有旧副本还在跑。
        reported = str(data.get("root") or "")
        if reported:
            try:
                if os.path.realpath(reported) != os.path.realpath(ROOT):
                    return None
            except OSError:
                return None
        return data
    return None


def _bot_url():
    """bot 的健康接口地址。端口可被 WXBOT_PORT 覆盖，写死会在换端口后失灵。"""
    return "http://127.0.0.1:%s" % _bot_port()


def _bot_port():
    return str(instance_mod.bot_port())


def asr_status(root):
    """语音模型是否就绪：有没有 sherpa-onnx 和 SenseVoice 权重。"""
    model_dir = os.path.join(
        root, "vendor", "models", "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"
    )
    has_model = os.path.exists(os.path.join(model_dir, "model.int8.onnx"))
    has_tokens = os.path.exists(os.path.join(model_dir, "tokens.txt"))
    has_lib = os.path.isdir(os.path.join(root, "vendor", "python", "sherpa_onnx"))
    ready = has_model and has_tokens and has_lib
    if ready:
        detail = "SenseVoice 就绪"
    elif not has_lib:
        detail = "缺 sherpa-onnx（vendor/python）"
    elif not has_model:
        detail = "缺模型 model.int8.onnx"
    else:
        detail = "缺 tokens.txt"
    return {"ready": ready, "detail": detail, "model_dir": model_dir}


def send_status(root, limit=400):
    """从 bot.log 判断发送通道到底通没通。

    为什么需要这个：R3 直发不写本地库、也不回完成回调，所以「bot 说了话」
    和「对方真收到」在日志里长得几乎一样。唯一可靠的信号是 onebot 回的
    `not-ready` / `send text failed`（缺 newsendmsg 闭包 seed）。
    没有这个探针时，界面会一直显示一切正常，而实际上一条都发不出去。
    """
    path = _send_log_path(root)
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as handle:
            handle.seek(max(0, size - 96 * 1024))
            tail = handle.read().decode("utf-8", "ignore")
    except OSError:
        return {"ready": None, "detail": "没有 bot.log，无法判断发送通道"}

    lines = [line for line in tail.splitlines() if line.strip()][-limit:]
    last_sent = None
    last_fail = None
    for line in lines:
        if "[out] ->" in line:
            last_sent = line
        if "[out] 未发出" in line or "[not-ready]" in line:
            last_fail = line

    if last_fail and (not last_sent or lines.index(last_fail) >= lines.index(last_sent)):
        return {
            "ready": False,
            "detail": "发送通道未就绪（缺 newsendmsg seed）：在微信里手动发一条文本即可",
            "hint": last_fail.strip()[:160],
        }
    if last_sent:
        return {"ready": True, "detail": "最近一次发送已交给微信", "last": last_sent.strip()[:160]}
    return {"ready": None, "detail": "还没有发送记录"}


def seed_guide(root, platform=""):
    """Windows seed 捕获的分步引导。

    wcferry 自己不需要 seed，但它桥接的 bot 在 macOS 侧的历史语义里有
    `newsendmsg` 闭包依赖；Windows 桥没有这条限制。为了让用户不被旧文案
    误导，这里只在缺少发送记录时提示「先发一条测试消息」，并明确说明
    Windows 不需要手动 seed。
    """
    status = send_status(root)
    is_windows = (platform or ("windows" if IS_WINDOWS else "macos")) == "windows"
    steps = []
    if is_windows:
        steps = [
            {"n": 1, "text": "确认 wcferry 桥和 bot 都在运行（上方状态灯为绿色）"},
            {"n": 2, "text": "在微信里给文件传输助手发一句「测试」，确认桥能收到事件"},
            {"n": 3, "text": "回到这里点「重新检测」；或直接点「发一条测试」"},
        ]
        note = "Windows 走 wcferry，不需要 macOS 的 newsendmsg seed。"
    else:
        steps = [
            {"n": 1, "text": "在补丁版微信里，给任意好友或文件传输助手手动发一条文字"},
            {"n": 2, "text": "等两秒，点「重新检测」；通道会从 not-ready 变成就绪"},
            {"n": 3, "text": "待补发的回复会自动发出；也可以点「立即补发」"},
        ]
        note = "seed 是微信进程里的堆指针，每次重启微信都会失效，只能由真实发送重新捕获。"
    return {
        "ready": status.get("ready"),
        "detail": status.get("detail") or "",
        "hint": status.get("hint") or "",
        "platform": platform or ("windows" if IS_WINDOWS else "macos"),
        "steps": steps,
        "note": note,
        "needs_seed": (not is_windows) and status.get("ready") is False,
    }


def _send_log_path(root):
    """bot 的日志在哪——和 bot.py、日志面板共用一个函数，别各写一套。"""
    return logpath_mod.log_path(root)


_CACHE_LOCK = threading.Lock()
_CACHE = {}


def _cached(key, ttl, build):
    """给昂贵的系统探测加一层短缓存。

    界面每 8 秒刷新一次，而 patched_apps / running_wechat_binary 要跑
    `lsof` + `otool`，一次两百多毫秒。这些结果在几秒内不会变，缓存 15 秒
    既不影响「刚启动微信」的观感，也不会让界面反复 fork 子进程。
    """
    now = time.time()
    with _CACHE_LOCK:
        row = _CACHE.get(key)
        if row and now - row[0] < ttl:
            return row[1]
    value = build()
    with _CACHE_LOCK:
        _CACHE[key] = (now, value)
    return value


def clear_cache():
    """测试与「整条链路重启」后强制重新探测。"""
    with _CACHE_LOCK:
        _CACHE.clear()


def collect(cfg):
    if IS_WINDOWS:
        return _collect_windows(cfg)
    gadget = _port_listening(27042)
    onebot_pid = _pid("-f", "onebot -type=gadget")
    onebot_parsed = urllib.parse.urlsplit(_onebot_url(cfg))
    onebot_port_no = onebot_parsed.port or 58080
    onebot_port = _port_listening(onebot_port_no)
    bot_pid = _pid("-f", "bot.py")
    health = bot_health()
    apps = _cached("apps", 15, patched_apps)
    running_binary = _cached("running", 5, running_wechat_binary)
    # 关键判断：正在跑的是不是补丁版。原版微信开着不会有 Gadget，
    # 事件永远进不来——这是最容易误判成"机器人坏了"的坑。
    # running_wechat_binary() 已经优先挑带 Gadget 的进程，所以这里直接看二进制本身。
    running_patched = bool(running_binary) and _cached(
        ("gadget", running_binary), 15, lambda: _binary_has_gadget(running_binary)
    )
    wechat_pid = _pid_for_binary(running_binary) if running_binary else None
    if not running_binary:
        wechat_detail = "未运行"
    elif running_patched:
        wechat_detail = "PID %s · 补丁版" % wechat_pid
    else:
        wechat_detail = "PID %s · 原版（无 Gadget，收不到消息）" % wechat_pid

    model = _http_json(
        str(cfg.get("api_base") or "").rstrip("/") + "/models", timeout=1.5
    )
    send = send_status(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    asr = asr_status(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

    return {
        "ts": time.time(),
        # 前端按这个字段切平台文案（Windows 隐藏「生成补丁版」等按钮）。
        "platform": "macos",
        "components": {
            "wechat": {
                "label": "微信",
                "running": bool(wechat_pid),
                # 微信开着但 Gadget 没注入：能收到通知，发不出也读不到 hook 事件。
                "degraded": bool(wechat_pid) and (not gadget or not running_patched),
                "detail": wechat_detail,
                "binary": running_binary,
            },
            "gadget": {
                "label": "Frida Gadget",
                "running": gadget,
                "detail": "27042 监听中" if gadget else "27042 未监听（重启用 wxbot.sh start）",
            },
            "onebot": {
                "label": "OneBot",
                "running": bool(onebot_pid) and onebot_port,
                "degraded": bool(onebot_pid) and not onebot_port,
                "detail": ("PID %s · %d" % (onebot_pid, onebot_port_no))
                if onebot_pid
                else ("%d 有监听但没看到进程" % onebot_port_no if onebot_port else "未运行"),
            },
            "bot": {
                "label": "bot",
                "running": bool(bot_pid),
                "detail": (
                    ("PID %s · %s" % (bot_pid, _bot_port())) if health
                    else ("PID %s · 健康接口无响应" % bot_pid)
                )
                if bot_pid
                else "未运行",
                "health": health,
                "recall": (health or {}).get("recall"),
                "image_store": (health or {}).get("image_store"),
                "outbox": (health or {}).get("outbox"),
                # 事件流静默：bot 活着但一条微信事件都收不到，最常见的原因是
                # Gadget 没注入。必须和 "bot 挂了" 区分开显示。
                "inbound": (health or {}).get("inbound"),
                "silent": bool(((health or {}).get("inbound") or {}).get("silent")),
            },
            "model": {
                "label": "模型端点",
                "running": isinstance(model, dict),
                "detail": str(cfg.get("api_base") or "")
                if isinstance(model, dict)
                else "连不上（可能不暴露 /models）",
            },
            "send": {
                "label": "发送通道",
                "running": send.get("ready") is True,
                "degraded": send.get("ready") is False,
                "detail": send.get("detail") or "",
                "hint": send.get("hint"),
                "platform": "macos",
                "optional": True,
            },
            "asr": {
                "label": "语音识别",
                "running": asr["ready"] and bool(cfg.get("voice_understanding", True)),
                "degraded": asr["ready"] and not bool(cfg.get("voice_understanding", True)),
                "detail": asr["detail"]
                if asr["ready"]
                else asr["detail"] + "（语音只能留占位符）",
                "optional": True,
            },
            "wechat_app": {
                "label": "微信安装",
                "running": any(a["patched"] for a in apps),
                "detail": "、".join(
                    a["name"] for a in apps if a["patched"]
                )
                or "没找到带 Gadget 的微信",
                "apps": apps,
                "optional": True,
            },
        },
        "health": health,
    }


def _collect_windows(cfg):
    """Windows：没有 Frida/Gadget，链路是 wcferry_bridge ↔ bot。

    前端沿用同一套组件结构，只是把 gadget/onebot 换成 wcferry 桥的状态，
    这样界面不用为两个平台写两套渲染。
    """
    bridge_pid = _pid("", "wcferry_bridge.py")
    onebot_url = _onebot_url(cfg)
    parsed = urllib.parse.urlsplit(onebot_url)
    bridge_port = parsed.port or 58080
    bridge_status = _http_json(onebot_url + "/get_status", timeout=2.0) or {}
    bridge_data = bridge_status.get("data") or {}
    bridge_up = bool(bridge_pid) and bool(bridge_status.get("status") == "ok")
    bridge_online = bool(bridge_data.get("online"))
    bot_pid = _pid("", "bot.py")
    health = bot_health()
    model = _http_json(
        str(cfg.get("api_base") or "").rstrip("/") + "/models", timeout=1.5
    )
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    send = send_status(root)
    asr = asr_status(root)
    return {
        "ts": time.time(),
        "platform": "windows",
        "components": {
            "wechat": {
                "label": "微信 3.9",
                "running": bridge_online,
                "degraded": bridge_up and not bridge_online,
                "detail": ("已登录 · %s" % (bridge_data.get("self_wxid") or "?"))
                if bridge_online
                else ("wcferry 桥在运行，但微信未登录（需 3.9.12.51）"
                      if bridge_up else "未登录 / 桥未运行"),
                "binary": "",
            },
            "gadget": {
                "label": "wcferry 注入",
                "running": bridge_up,
                "detail": ("PID %s · wcf.exe" % bridge_pid) if bridge_up
                else "wcferry_bridge.py 未运行",
            },
            "onebot": {
                "label": "OneBot 桥",
                "running": bool(bridge_status.get("status") == "ok"),
                "detail": (
                    "%d · 已转发 %s 条%s" % (
                        bridge_port,
                        bridge_data.get("events", 0),
                        ("· 丢 %s 条" % bridge_data["dropped"])
                        if bridge_data.get("dropped") else "",
                    )
                )
                if bridge_status else "%d 未响应" % bridge_port,
                "dropped": int(bridge_data.get("dropped") or 0),
            },
            "bot": {
                "label": "bot",
                "running": bool(bot_pid),
                "detail": (
                    ("PID %s · %s" % (bot_pid, _bot_port())) if health
                    else ("PID %s · 健康接口无响应" % bot_pid)
                ) if bot_pid else "未运行",
                "health": health,
                "recall": (health or {}).get("recall"),
                "image_store": (health or {}).get("image_store"),
                "outbox": (health or {}).get("outbox"),
                "inbound": (health or {}).get("inbound"),
                "silent": bool(((health or {}).get("inbound") or {}).get("silent")),
            },
            "model": {
                "label": "模型端点",
                "running": isinstance(model, dict),
                "detail": str(cfg.get("api_base") or "")
                if isinstance(model, dict)
                else "连不上（可能不暴露 /models）",
            },
            "send": {
                "label": "发送通道",
                "running": send.get("ready") is True,
                "degraded": send.get("ready") is False,
                "detail": send.get("detail") or "",
                "hint": send.get("hint"),
                "platform": "windows",
                "optional": True,
            },
            "asr": {
                "label": "语音识别",
                "running": asr["ready"] and bool(cfg.get("voice_understanding", True)),
                "detail": asr["detail"] if asr["ready"]
                else asr["detail"] + "（语音只能留占位符）",
                "optional": True,
            },
            "wechat_app": {
                "label": "微信安装",
                "running": bridge_online,
                "detail": "需要微信 3.9.12.51（wcferry 最后支持的版本）",
                "apps": [],
                "optional": True,
            },
        },
        "health": health,
    }
