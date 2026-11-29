"""检查微信 / Gadget / OneBot / bot 四个组件是否在跑。"""

from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.error
import urllib.request

BOT_URL = "http://127.0.0.1:36060"
ONEBOT_URL = "http://127.0.0.1:58080"


def _run(args, timeout=3):
    try:
        result = subprocess.run(
            args, capture_output=True, text=True, timeout=timeout
        )
        return result.returncode == 0, (result.stdout or "").strip()
    except (subprocess.SubprocessError, FileNotFoundError, OSError):
        return False, ""


def _pid(field, pattern):
    ok, out = _run(["/usr/bin/pgrep", field, pattern])
    if not ok or not out:
        return None
    first = out.splitlines()[0].strip()
    return first or None


def _port_listening(port):
    ok, out = _run(["/usr/sbin/lsof", "-nP", "-iTCP:%d" % port, "-sTCP:LISTEN"])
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
    data = _http_json(BOT_URL + "/health")
    if isinstance(data, dict) and data.get("ok"):
        return data
    return None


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
    path = os.path.join(root, "bot.log")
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


def collect(cfg):
    gadget = _port_listening(27042)
    onebot_pid = _pid("-f", "onebot -type=gadget")
    onebot_port = _port_listening(58080)
    bot_pid = _pid("-f", "bot.py")
    health = bot_health()
    apps = patched_apps()
    running_binary = running_wechat_binary()
    # 关键判断：正在跑的是不是补丁版。原版微信开着不会有 Gadget，
    # 事件永远进不来——这是最容易误判成"机器人坏了"的坑。
    # running_wechat_binary() 已经优先挑带 Gadget 的进程，所以这里直接看二进制本身。
    running_patched = bool(running_binary) and _binary_has_gadget(running_binary)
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
                "detail": ("PID %s · 58080" % onebot_pid)
                if onebot_pid
                else ("58080 有监听但没看到进程" if onebot_port else "未运行"),
            },
            "bot": {
                "label": "bot",
                "running": bool(bot_pid),
                "detail": (
                    ("PID %s · 36060" % bot_pid) if health else ("PID %s · 健康接口无响应" % bot_pid)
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
