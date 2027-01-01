#!/usr/bin/env python3
"""微信机器人统一入口（macOS / Windows 共用）。

    python botctl.py doctor     体检：缺什么、怎么装
    python botctl.py start      按正确顺序拉起 微信 → OneBot/桥 → bot
    python botctl.py stop       干净停止（先摘注入，再杀进程）
    python botctl.py restart    重启
    python botctl.py status     在跑什么、端口、丢了几条
    python botctl.py logs       跟踪日志
    python botctl.py gui        打开管理界面
    python botctl.py version    版本

两个平台的启动方式完全不同（Frida 补丁版 vs wcferry 注入），不该让使用者
去背四个脚本。wxbot.sh / wxbot-gui.bat 保留作双击入口。

`--profile NAME` 开第二份实例：端口按名字推导，状态目录独立（state/NAME）。
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from botlib import console_io, instance, pythonenv, version  # noqa: E402

console_io.utf8_stdio()
IS_WINDOWS = instance.IS_WINDOWS


class Palette:
    def __init__(self):
        enabled = sys.stdout.isatty() and not IS_WINDOWS
        self.green = "\033[32m" if enabled else ""
        self.red = "\033[31m" if enabled else ""
        self.yellow = "\033[33m" if enabled else ""
        self.dim = "\033[2m" if enabled else ""
        self.reset = "\033[0m" if enabled else ""


P = Palette()

# 由命令行 --no-supervise 关掉；默认开，因为常驻服务没人盯着。
_SUPERVISE = True


def args_guard():
    return _SUPERVISE


def say(text="", stream=None):
    print(text, file=stream or sys.stdout, flush=True)


def line(mark, color, label, detail=""):
    say("%s%s%s %-14s %s" % (color, mark, P.reset, label, detail))


def good(label, detail=""):
    line("[OK]  ", P.green, label, detail)


def fail(label, detail=""):
    line("[FAIL]", P.red, label, detail)


def note(label, detail=""):
    line("[WARN]", P.yellow, label, detail)


def cfg_path():
    return os.environ.get("WXBOT_CONFIG") or os.path.join(ROOT, "bot_config.json")


def read_cfg():
    path = cfg_path()
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except FileNotFoundError:
        return {}, ""
    except (OSError, ValueError) as error:
        return {}, "%s: %s" % (path, error)
    from botlib import config as config_mod

    try:
        return config_mod.normalize(raw, base_dir=os.path.dirname(path) or ROOT), ""
    except ValueError as error:
        return {}, str(error)


def port_free(port):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if IS_WINDOWS:
            exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
            if exclusive is not None:
                sock.setsockopt(socket.SOL_SOCKET, exclusive, 1)
        else:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def http_json(url, timeout=2.0):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError):
        return None


def bot_health():
    return http_json("http://127.0.0.1:%d/health" % instance.bot_port())


def bridge_status(cfg):
    return http_json("http://127.0.0.1:%d/get_status" % instance.onebot_port(cfg))


def _same_root(payload):
    """对面的进程是不是「这一份仓库」起的。

    同一台机器上可能同时存在多份副本：升级时解压出的新目录、备份、或者故意
    双开。端口能通只说明「有东西在服务」，不能说明它是本目录的实例。之前
    体检会把旧副本当成自己，用户看到「已有实例在跑」就以为装好了，实际改的
    是另一个目录的配置。

    旧版本没有 root 字段，这时退回「能响应就算」的宽松判断，不制造误报。
    """
    if not isinstance(payload, dict):
        return False
    reported = str(payload.get("root") or "")
    if not reported:
        return True
    try:
        return os.path.realpath(reported) == os.path.realpath(ROOT)
    except OSError:
        return False


def _same_gui_root(payload):
    """界面接口的根目录：新版本在 runtime.root，老版本在 runtime.instance.root。"""
    if not isinstance(payload, dict):
        return False
    runtime = payload.get("runtime")
    if isinstance(runtime, dict):
        if runtime.get("root"):
            return _same_root(runtime)
        ident = runtime.get("instance")
        if isinstance(ident, dict):
            return _same_root(ident)
    ident = payload.get("instance")
    if isinstance(ident, dict):
        return _same_root(ident)
    return _same_root(payload)


def header(extra=""):
    cfg, _ = read_cfg()
    ident = instance.describe(cfg)
    say("")
    say("微信机器人 %s%s" % (version.read(), ("  " + extra) if extra else ""))
    say(
        "%s实例 %s · bot:%d · onebot:%d · 界面:%d · %s%s"
        % (
            P.dim,
            ident["profile"],
            ident["bot_port"],
            ident["onebot_port"],
            ident["gui_port"],
            ident["state_dir"],
            P.reset,
        )
    )
    if ident["conflict"]:
        note("端口配置", ident["conflict"])


# ---------------------------------------------------------------- doctor


def _check_python():
    text = "%d.%d.%d" % sys.version_info[:3]
    target = pythonenv.venv_python(ROOT)
    if target and not pythonenv.using_venv(ROOT):
        # 依赖装在 .venv，却用系统解释器在跑：doctor 过了也会在启动时缺包。
        return False, (
            "%s，但依赖装在 %s。请用 %s botctl.py doctor"
            % (text, target, target)
        )
    if target:
        text += "（.venv）"
    if sys.version_info >= (3, 10):
        return True, text
    if sys.version_info >= (3, 9):
        return True, text + "（建议 3.10+）"
    return False, text + " 太旧，需要 3.10+"


def _check_config():
    cfg, error = read_cfg()
    if error:
        return False, error
    if not cfg:
        return False, "没有 bot_config.json，先复制 bot_config.example.json"
    if not str(cfg.get("model") or "").strip():
        return False, "model 为空"
    base = str(cfg.get("api_base") or "")
    # 本地网关（ollama、lm studio、各类 one-api）通常根本不校验 key，
    # 空 api_key 是正常配置。只有连远端地址时才提示。
    local = any(host in base for host in ("127.0.0.1", "localhost", "0.0.0.0"))
    if not str(cfg.get("api_key") or "").strip() and not local:
        return False, "api_key 为空，而 api_base 不是本机地址"
    return True, "%s @ %s" % (cfg.get("model"), cfg.get("api_base"))


def _check_state():
    directory = instance.state_dir(read_cfg()[0])
    try:
        os.makedirs(directory, exist_ok=True)
        probe = os.path.join(directory, ".write-test")
        with open(probe, "w", encoding="utf-8") as handle:
            handle.write("ok")
        os.unlink(probe)
        return True, directory
    except OSError as error:
        return False, "%s（%s）" % (directory, error)


def _check_ports():
    cfg = read_cfg()[0]
    health = bot_health()
    bridge = bridge_status(cfg) if IS_WINDOWS else None
    gui = http_json("http://127.0.0.1:%d/api/state" % instance.gui_port(), timeout=1.5)
    # 端口被占不一定是错：可能就是本实例在正常服务。只有「占了但不响应
    # 本项目的接口」才说明是别的程序。三种情况要分开说：
    #   running  本目录的实例在跑（正常）
    #   other    另一份副本在跑（升级/双开，用户需要知道改的是哪一份）
    #   foreign  完全不相干的程序占了端口
    rows = (
        ("bot", instance.bot_port(), health, _same_root(health)),
        ("onebot", instance.onebot_port(cfg), bridge, _same_root(bridge)),
        ("界面", instance.gui_port(), gui, _same_gui_root(gui)),
    )
    running, other, foreign = [], [], []
    for label, port, payload, mine in rows:
        if port_free(port):
            continue
        if payload is None:
            foreign.append("%s:%d" % (label, port))
        elif mine:
            running.append("%s:%d" % (label, port))
        else:
            other.append("%s:%d" % (label, port))
    if other:
        return False, (
            "端口被另一份副本占用：" + "、".join(other)
            + "（不是当前目录 %s；升级时请先停旧版，或用 --profile 双开）" % ROOT
        )
    if foreign:
        return False, "被其他程序占用：" + "、".join(foreign) + "（换 --profile 或先停掉它）"
    if running:
        return True, "已有实例在跑：" + "、".join(running)
    return True, "三个端口都空闲"


def _check_runtime():
    from gui import deploy

    status = deploy.patch_status()
    components = status.get("components") or {}
    problems = []
    for key, item in components.items():
        if item.get("optional"):
            continue
        if not item.get("ok"):
            problems.append("%s（%s）" % (key, item.get("detail") or "缺失"))
    if problems:
        return False, "；".join(problems)
    platform = "补丁版微信" if status.get("platform") == "macos" else "wcferry"
    return True, "%s 就绪" % platform


def _check_optional():
    from gui import deploy

    components = (deploy.patch_status().get("components") or {})
    present, absent = [], []
    for key in ("ffmpeg", "asr", "numpy", "pillow"):
        item = components.get(key) or {}
        if not item.get("optional"):
            continue
        (present if item.get("ok") else absent).append(key)
    detail = "可用：" + ("、".join(present) if present else "无")
    if absent:
        detail += "；缺：" + "、".join(absent) + "（不影响文字聊天）"
    # 语音条单独报一行：它默认关闭，但一旦打开就必须有可用 TTS，
    # 否则用户会以为"开了却没声音"是 bug。
    cfg, _ = read_cfg()
    if cfg.get("voice_reply"):
        try:
            from botlib import voiceout

            ok, voice_detail = voiceout.tts_available(cfg)
        except Exception as error:
            ok, voice_detail = False, "%s: %s" % (type(error).__name__, error)
        detail += "；语音条：" + ("可用（%s）" % voice_detail if ok else "未就绪（%s）" % voice_detail)
    return True, detail


def _check_model():
    cfg, _ = read_cfg()
    base = str(cfg.get("api_base") or "").rstrip("/")
    if not base:
        return False, "api_base 为空"
    data = http_json(base + "/models", timeout=3.0)
    if data is None:
        # 网关不一定实现 /models；能连上 TCP 也算起点通了。
        parsed = urllib.parse.urlsplit(base)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(2.0)
        try:
            sock.connect((host, port))
        except OSError:
            return False, "%s 连不上（模型网关没起？）" % base
        finally:
            sock.close()
        return True, "%s 端口可达（未实现 /models）" % base
    return True, base + " 可访问"


def cmd_doctor(args):
    header("体检")
    checks = [
        ("Python", _check_python),
        ("配置", _check_config),
        ("状态目录", _check_state),
        ("端口", _check_ports),
        ("微信链路", _check_runtime),
        ("模型网关", _check_model),
        ("可选能力", _check_optional),
    ]
    failed = 0
    for label, probe in checks:
        try:
            passed, detail = probe()
        except Exception as error:  # 体检本身不能崩
            passed, detail = False, "%s: %s" % (type(error).__name__, error)
        if passed:
            good(label, detail)
        else:
            fail(label, detail)
            failed += 1
    say("")
    if failed:
        fail("结论", "%d 项待处理" % failed)
        say("  先修上面标 X 的项；缺依赖时按 detail 里的命令装。")
        return 1
    good("结论", "可以启动：python botctl.py start")
    return 0


def cmd_selftest(args):
    """用临时档案把群内能力跑一遍，验证升级后没有悄悄坏掉。"""
    header("能力自检")
    from botlib import selftest

    result = selftest.run()
    for item in result["items"]:
        if item["ok"]:
            good(item["name"], item["detail"])
        else:
            fail(item["name"], item["detail"])
    say("")
    if result["failed"]:
        fail("结论", "%d/%d 项失败" % (result["failed"], len(result["items"])))
        return 1
    good("结论", "%d/%d 全部通过" % (result["passed"], len(result["items"])))
    return 0


# ---------------------------------------------------------------- 进程


def _pids_of(pattern):
    """按命令行找所有候选 PID。"""
    if IS_WINDOWS:
        script = (
            "Get-CimInstance Win32_Process | Where-Object { "
            "$_.Name -notmatch '^(powershell|pwsh)' -and "
            "$_.CommandLine -like '*%s*' } | "
            "Select-Object -ExpandProperty ProcessId"
        ) % pattern.replace("'", "''")
        extra = {}
        try:
            info = subprocess.STARTUPINFO()
            info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            info.wShowWindow = 0
            extra = {
                "startupinfo": info,
                "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0),
            }
        except AttributeError:
            pass
        try:
            result = subprocess.run(
                ["powershell", "-NoProfile", "-Command", script],
                capture_output=True, text=True, timeout=8, **extra
            )
        except (subprocess.SubprocessError, OSError, ValueError):
            return []
        return [line.strip() for line in (result.stdout or "").splitlines() if line.strip()]
    try:
        result = subprocess.run(
            ["pgrep", "-f", pattern], capture_output=True, text=True, timeout=3
        )
    except (subprocess.SubprocessError, OSError):
        return []
    return [line.strip() for line in (result.stdout or "").splitlines() if line.strip()]


def _pid_of(pattern):
    """找出「本目录」的进程。

    同机可能有旧副本还在跑，`pgrep -f bot.py` 会同时命中两份。以前取第一条，
    结果 stop 可能把别人的 bot 杀掉、status 显示别人的 PID。规则：
      * 命令行或工作目录里带本仓库路径 → 就是它；
      * 只有一个候选 → 用它（手动 `cd 仓库 && python bot.py`）；
      * 多个候选都对不上 → 返回空，宁可不动也不误杀。
    """
    candidates = _pids_of(pattern)
    if not candidates:
        return ""
    for pid in candidates:
        if _pid_belongs_here(pid):
            return pid
    return candidates[0] if len(candidates) == 1 else ""


def _pid_belongs_here(pid):
    if IS_WINDOWS:
        script = (
            "$p=Get-CimInstance Win32_Process -Filter 'ProcessId=%s';"
            "if($p){$p.CommandLine}" % str(pid).replace("'", "''")
        )
        try:
            result = subprocess.run(
                ["powershell", "-NoProfile", "-Command", script],
                capture_output=True, text=True, timeout=6,
            )
        except (subprocess.SubprocessError, OSError, ValueError):
            return False
        return _path_matches(str(result.stdout or ""))
    try:
        result = subprocess.run(
            ["/bin/ps", "-o", "command=", "-p", str(pid)],
            capture_output=True, text=True, timeout=4,
        )
    except (subprocess.SubprocessError, OSError):
        return False
    if _path_matches(str(result.stdout or "")):
        return True
    # 相对路径启动时看进程工作目录。
    try:
        result = subprocess.run(
            ["/usr/sbin/lsof", "-a", "-p", str(pid), "-d", "cwd", "-Fn"],
            capture_output=True, text=True, timeout=4,
        )
    except (subprocess.SubprocessError, OSError):
        return False
    for line in (result.stdout or "").splitlines():
        if line.startswith("n") and _path_matches(line[1:]):
            return True
    return False


def _path_matches(text):
    if not text:
        return False
    root = os.path.realpath(ROOT)
    if root in text:
        return True
    # Windows 的 CommandLine 用反斜杠，realpath 在 POSIX 上不会转义。
    return root.replace("/", "\\") in text


def _kill(pid, windows_tree=True):
    if not pid:
        return True
    from botlib import procutil

    if IS_WINDOWS:
        try:
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                capture_output=True, timeout=15,
            )
        except (subprocess.SubprocessError, OSError):
            return False
        for _ in range(50):
            time.sleep(0.1)
            if not procutil.pid_alive(pid):
                return True
        return True
    try:
        os.kill(int(pid), 15)
    except (ProcessLookupError, ValueError):
        return True
    except OSError:
        return False
    for _ in range(50):
        time.sleep(0.1)
        if not procutil.pid_alive(pid):
            return True
    try:
        os.kill(int(pid), 9)
    except (ProcessLookupError, ValueError, OSError):
        pass
    return True


def _popen(args, log_name):
    """后台起一个进程，输出追加到 state_dir 下的日志。"""
    directory = instance.state_dir(read_cfg()[0])
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, log_name)
    handle = open(path, "ab")
    kwargs = {"cwd": ROOT, "stdout": handle, "stderr": subprocess.STDOUT}
    if IS_WINDOWS:
        kwargs["creationflags"] = (
            getattr(subprocess, "CREATE_NO_WINDOW", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        )
    else:
        kwargs["start_new_session"] = True
    try:
        return subprocess.Popen(args, **kwargs), path
    finally:
        handle.close()


def _wait_http(url, seconds=15.0):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if http_json(url, timeout=1.0) is not None:
            return True
        time.sleep(0.3)
    return False


def _env():
    cfg, _ = read_cfg()
    env = dict(os.environ)
    token = str(cfg.get("token") or "")
    event = str(cfg.get("event_token") or "")
    if token:
        env["WXBOT_TOKEN"] = token
    if event and event != token:
        env["WXBOT_EVENT_TOKEN"] = event
    return env


def _ask(prompt, default=""):
    suffix = " [%s]" % default if default else ""
    try:
        text = input("%s%s: " % (prompt, suffix)).strip()
    except EOFError:
        return default
    return text or default


def _init_config(assume_yes=False):
    """首次运行引导：生成一份能直接跑的 bot_config.json。

    以前缺配置只是 SystemExit，用户对着 "找不到配置文件" 不知道下一步。
    这里只问三件必须由人决定的事，其余全用默认值。
    """
    example = os.path.join(ROOT, "bot_config.example.json")
    target = cfg_path()
    if not os.path.exists(example):
        fail("配置", "缺 bot_config.example.json，仓库不完整")
        return 1
    say("")
    say("没找到 %s，现在生成一份。" % target)
    if assume_yes:
        api_base = "http://127.0.0.1:8788/v1"
        model = "glm-5.3-flash"
        api_key = ""
    else:
        api_base = _ask("模型网关地址", "http://127.0.0.1:8788/v1")
        model = _ask("模型名", "glm-5.3-flash")
        api_key = _ask("API Key（本地网关可留空）", "")
    try:
        with open(example, encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, ValueError) as error:
        fail("配置", "读不了模板：%s" % error)
        return 1
    raw.update({"api_base": api_base, "model": model, "api_key": api_key})
    raw["onebot"] = "http://127.0.0.1:%d" % instance.onebot_port(raw)
    try:
        os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
        with open(target, "w", encoding="utf-8") as handle:
            json.dump(raw, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass
    except OSError as error:
        fail("配置", "写不进去：%s" % error)
        return 1
    good("配置", "已生成 %s" % target)
    note("下一步", "在界面里补 bot_wxid / 人设，然后 start")
    return 0


def _macos_chain(action):
    """调用 wxbot.sh 拉起/停止补丁版微信那条链。"""
    script = os.path.join(ROOT, "wxbot.sh")
    if not os.path.exists(script):
        fail("微信链路", "缺 wxbot.sh")
        return 1
    try:
        result = subprocess.run(
            ["/bin/bash", script, action],
            capture_output=True, text=True, timeout=240,
        )
    except subprocess.TimeoutExpired:
        fail("微信链路", "超过 4 分钟没完成，检查微信是否卡在扫码")
        return 1
    output = ((result.stdout or "") + (result.stderr or "")).strip()
    if result.returncode != 0:
        fail("微信链路", output.splitlines()[-1] if output else "退出码 %s" % result.returncode)
        return 1
    return 0


def _listening(port):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(0.6)
    try:
        return sock.connect_ex(("127.0.0.1", int(port))) == 0
    except (OSError, ValueError):
        return False
    finally:
        sock.close()


def _macos_chain_status(cfg):
    """macOS 链路分级展示。

    wxbot.sh status 里的端口是写死的 36060/58080，双开时会把主实例的状态
    当成自己的报出来。这里统一从 instance 推导，并且只把「补丁版微信在不在」
    当作严重问题：微信没登录时 OneBot 没起来是正常现象，不该标成失败。
    """
    rows = []
    # 补丁版可能叫 WeChat-Bot.app / WeChat-421.app / …，不能写死名字。
    # Gadget 只注入在补丁版里，27042 的监听进程就是它，且不会把原版微信算进来。
    patched = ""
    try:
        found = subprocess.run(
            ["/usr/sbin/lsof", "-nP", "-iTCP:27042", "-sTCP:LISTEN", "-t"],
            capture_output=True, text=True, timeout=3,
        )
        patched = (found.stdout or "").strip().splitlines()
        patched = patched[0] if patched else ""
    except (subprocess.SubprocessError, OSError):
        patched = ""
    rows.append((
        "补丁版微信",
        {
            "ok": bool(patched),
            "text": ("PID %s" % patched) if patched else "未运行（扫码后需要它）",
        },
    ))

    gadget = _listening(27042)
    rows.append((
        "Gadget",
        {
            "ok": gadget,
            "text": "27042 监听中" if gadget else "27042 未监听（补丁版启动后才会有）",
        },
    ))

    onebot = instance.onebot_port(cfg)
    onebot_up = _listening(onebot)
    onebot_linked = False
    if onebot_up:
        try:
            est = subprocess.run(
                ["/usr/sbin/lsof", "-nP", "-iTCP:27042", "-sTCP:ESTABLISHED"],
                capture_output=True, text=True, timeout=3,
            )
            onebot_linked = "onebot" in (est.stdout or "").lower()
        except (subprocess.SubprocessError, OSError):
            onebot_linked = False
    if onebot_up and onebot_linked:
        ob_ok, ob_text = True, "%d 监听中（已连 27042）" % onebot
    elif onebot_up:
        ob_ok, ob_text = False, "%d 监听中但未连 27042（僵尸连接，需重启 OneBot）" % onebot
    else:
        ob_ok, ob_text = False, "%d 未监听（微信登录后自动起）" % onebot
    rows.append(("OneBot", {"ok": ob_ok, "text": ob_text}))
    return rows


def _start_bot(cfg):
    existing = _pid_of("bot.py")
    if existing:
        return existing, "已在运行"
    if args_guard():
        args = [pythonenv.interpreter(ROOT), os.path.join(ROOT, "botlib", "supervisor.py")]
        label = "PID %s（守护模式）"
    else:
        args = [pythonenv.interpreter(ROOT), os.path.join(ROOT, "bot.py")]
        label = "PID %s"
    process, path = _popen(args, "bot.out")
    if not _wait_http("http://127.0.0.1:%d/health" % instance.bot_port(), 20.0):
        return "", "启动失败，看 %s" % path
    return str(process.pid), label % process.pid


def _start_bridge(cfg):
    """Windows 的 OneBot 由 wcferry 桥提供。"""
    if not IS_WINDOWS:
        return "", "skip"
    existing = _pid_of("wcferry_bridge.py")
    if existing:
        return existing, "已在运行"
    target = "http://127.0.0.1:%d" % instance.bot_port()
    args = [
        pythonenv.interpreter(ROOT), os.path.join(ROOT, "wcferry_bridge.py"),
        "--no-block", "--follow-bot-state",
        "--host", "127.0.0.1", "--port", str(instance.onebot_port(cfg)),
        "--bot", target,
    ]
    if cfg.get("image_ocr", True):
        args.append("--ocr")
    if not cfg.get("voice_understanding", True):
        args.append("--no-voice")
    if cfg.get("video_understanding", True):
        args.append("--download-video")
    process, path = _popen(args, "bridge.out")
    if not _wait_http("http://127.0.0.1:%d/get_status" % instance.onebot_port(cfg), 25.0):
        return "", "桥没起来，看 %s" % path
    return str(process.pid), "PID %s（微信需 3.9.12.51）" % process.pid


def _stop_bridge():
    pid = _pid_of("wcferry_bridge.py")
    if not pid:
        return "未运行"
    if IS_WINDOWS:
        # 先请求它自己摘注入，失败再 taskkill。
        cfg, _ = read_cfg()
        token = str(cfg.get("token") or "")
        url = "http://127.0.0.1:%d/shutdown" % instance.onebot_port(cfg)
        request = urllib.request.Request(
            url, b"{}", {"Content-Type": "application/json",
                         "Authorization": "Bearer " + token}, method="POST"
        )
        try:
            urllib.request.urlopen(request, timeout=4).read()
        except (urllib.error.URLError, OSError):
            pass
        for _ in range(40):
            time.sleep(0.25)
            if not _pid_of("wcferry_bridge.py"):
                return "已停止并摘下注入"
    _kill(pid)
    return "已停止"


def cmd_start(args):
    header("启动")
    cfg, error = read_cfg()
    if not cfg and not error:
        if getattr(args, "yes", False) or not sys.stdin.isatty():
            code = _init_config(assume_yes=True)
            if code:
                return code
        else:
            code = _init_config(assume_yes=False)
            if code:
                return code
        cfg, error = read_cfg()
    if error or not cfg:
        fail("配置", error or "缺 bot_config.json")
        return 1
    if not getattr(args, "skip_doctor", False):
        if not port_free(instance.bot_port()):
            fail("bot 端口", "端口 %d 已被占用，先 stop 或换 --profile"
                 % instance.bot_port())
            return 1
    if IS_WINDOWS:
        pid, detail = _start_bridge(cfg)
        if not pid:
            fail("wcferry 桥", detail)
            return 1
        good("wcferry 桥", detail)
    else:
        # macOS 的微信链路（补丁版、Gadget、OneBot）耗时可达一两分钟，而且
        # 会真的把微信拉到前台。放进默认 start 会让「启动机器人」变成一件
        # 有副作用的事，所以默认只启动 bot；整条链路用 --with-wechat 或
        # 界面上的「整条链路重启」。
        if getattr(args, "with_wechat", False):
            code = _macos_chain("start")
            if code != 0:
                return code
            good("微信链路", "补丁版 + Gadget + OneBot 已就绪")
        else:
            note(
                "微信链路",
                "未自动拉起；需要时加 --with-wechat，或用 ./wxbot-gui.sh 里的整条链路重启",
            )
    pid, detail = _start_bot(cfg)
    if not pid:
        fail("bot", detail)
        return 1
    good("bot", detail)
    good("管理界面", "http://127.0.0.1:%d/" % instance.gui_port())
    return 0


def cmd_stop(args):
    header("停止")
    from botlib import supervisor as supervisor_mod

    cfg, _ = read_cfg()
    # 守护模式必须先杀守护进程，否则杀了 bot 它会在几秒后重新拉起来，
    # 界面上看就是「点了停止但还在跑」。
    guard = supervisor_mod.status(instance.state_dir(cfg))
    if guard:
        _kill(str(guard.get("pid")))
        good("守护", "已停止")
        # 守护收到 SIGTERM 会 terminate 子进程，但给它一点时间走完；
        # 否则下面的 _pid_of("bot.py") 可能还读到正在退出的旧进程。
        time.sleep(0.8)
    else:
        note("守护", "未启用")
    pid = _pid_of("bot.py")
    if pid:
        good("bot", "已停止" if _kill(pid) else "停止失败")
    else:
        note("bot", "未运行")
    if IS_WINDOWS:
        good("wcferry 桥", _stop_bridge())
    else:
        note("微信", "补丁版保持不动（停它请用 ./wxbot.sh stop）")
    return 0


def cmd_restart(args):
    cmd_stop(args)
    time.sleep(0.6)
    # 重启是「不管现在什么状态，重新来一遍」，不该被端口预检拦住——
    # 端口被占通常正是重启要解决的问题。
    args.skip_doctor = True
    return cmd_start(args)


def cmd_status(args):
    header("状态")
    cfg, _ = read_cfg()
    bot_pid = _pid_of("bot.py")
    health = bot_health()
    foreign_root = ""
    # 同机另一份副本在跑时，端口和 /health 都会响应，但那是别人的进程。
    if health is not None and not _same_root(health):
        foreign_root = str(health.get("root") or "?")
        health = None
        bot_pid = ""
        note("bot", "端口 %d 上跑的是另一份副本（%s）"
             % (instance.bot_port(), foreign_root))
    from botlib import supervisor as supervisor_mod

    guard = supervisor_mod.status(instance.state_dir(cfg))
    if guard:
        state = guard.get("state")
        if state == "running":
            good("守护", "重启 %s 次，当前子进程 %s" % (
                guard.get("restarts", 0), guard.get("child") or "?"))
        elif state == "circuit-open":
            fail("守护", "已熔断：10 分钟内崩溃 %s 次，需人工处理"
                 % guard.get("restarts"))
        else:
            note("守护", "%s（退出码 %s）" % (state, guard.get("code")))
    if bot_pid and health:
        good("bot", "PID %s · 模型 %s" % (bot_pid, health.get("model")))
    elif bot_pid:
        note("bot", "PID %s · 健康接口无响应" % bot_pid)
    else:
        fail("bot", "未运行")

    if IS_WINDOWS:
        bridge_pid = _pid_of("wcferry_bridge.py")
        status = bridge_status(cfg) or {}
        data = status.get("data") or {}
        if bridge_pid and status:
            good(
                "wcferry 桥",
                "PID %s · 微信%s · 转发 %s 条 · 丢 %s 条"
                % (
                    bridge_pid,
                    "已登录" if data.get("online") else "未登录",
                    data.get("events", 0),
                    data.get("dropped", 0),
                ),
            )
        elif bridge_pid:
            note("wcferry 桥", "PID %s · 接口无响应" % bridge_pid)
        else:
            fail("wcferry 桥", "未运行")
    else:
        for label, detail in _macos_chain_status(cfg):
            (good if detail["ok"] else note)(label, detail["text"])

    if health:
        inbound = health.get("inbound") or {}
        if inbound.get("silent"):
            note("入站", "已静默 %s 秒，检查注入/登录" % inbound.get("silent_seconds"))
        else:
            good("入站", "正常（累计 %s 条）" % inbound.get("total", 0))
        outbox = health.get("outbox") or {}
        if outbox.get("pending"):
            note("待补发", "%s 条" % outbox.get("pending"))
    return 0


def _log_files():
    directory = instance.state_dir(read_cfg()[0])
    return [
        os.path.join(directory, "bot.log"),
        os.path.join(directory, "bot.out"),
        os.path.join(directory, "bridge.out"),
    ]


def cmd_logs(args):
    header("日志")
    files = [path for path in _log_files() if os.path.exists(path)]
    if not files:
        fail("日志", "还没有日志文件，先 start")
        return 1
    path = max(files, key=os.path.getmtime)
    good("跟踪", path)
    say(P.dim + "（Ctrl+C 退出）" + P.reset)
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as handle:
            if args.lines:
                rows = handle.readlines()[-args.lines:]
                for row in rows:
                    say(row.rstrip())
                return 0
            handle.seek(0, os.SEEK_END)
            while True:
                row = handle.readline()
                if row:
                    say(row.rstrip())
                else:
                    time.sleep(0.4)
    except KeyboardInterrupt:
        say("")
    return 0


def cmd_gui(args):
    url = "http://127.0.0.1:%d/" % instance.gui_port()
    if http_json(url + "api/state", timeout=1.5) is None:
        note("管理界面", "没在跑，先执行 wxbot-gui")
        return 1
    if IS_WINDOWS:
        os.startfile(url)  # noqa: S606 - Windows 专用
    else:
        subprocess.run(["open", url], check=False)
    good("管理界面", url)
    return 0


def cmd_version(args):
    if getattr(args, "json", False):
        say(json.dumps({
            "version": version.read(),
            "python": "%d.%d.%d" % sys.version_info[:3],
            "platform": sys.platform,
            **instance.describe(read_cfg()[0]),
        }, ensure_ascii=False, indent=2))
        return 0
    say("wechat-bot %s" % version.read())
    say("python %d.%d.%d · %s" % (sys.version_info[:3] + (sys.platform,)))
    return 0


def cmd_install(args):
    """一键部署：建 venv、装依赖、生成配置、体检。

    调 install.sh / install.bat 而不是在这里重写一遍：脚本里还有
    「微信版本必须是 3.9.12.51」这种平台专属判断，重复实现迟早两边不一致。
    """
    header("安装")
    script = os.path.join(ROOT, "install.bat" if IS_WINDOWS else "install.sh")
    if not os.path.exists(script):
        fail("安装脚本", "缺 %s" % os.path.basename(script))
        return 1
    command = [script] if IS_WINDOWS else ["/bin/bash", script]
    if getattr(args, "no_venv", False):
        command.append("--no-venv")
    say("运行 %s" % os.path.basename(script))
    try:
        result = subprocess.run(command, cwd=ROOT, timeout=1800)
    except (subprocess.SubprocessError, OSError) as error:
        fail("安装", "%s: %s" % (type(error).__name__, error))
        return 1
    if result.returncode != 0:
        fail("安装", "脚本退出码 %s" % result.returncode)
        return result.returncode
    good("安装", "完成")
    return 0


def cmd_autostart(args):
    from botlib import autostart as autostart_mod

    action = getattr(args, "action", "status")
    header("开机自启")
    if action == "status":
        enabled = autostart_mod.status()
        (good if enabled else note)(
            "状态", "已开启" if enabled else "未开启（botctl autostart on 开启）"
        )
        return 0
    ok, detail = (
        autostart_mod.install() if action == "on" else autostart_mod.uninstall()
    )
    (good if ok else fail)("配置", detail)
    return 0 if ok else 1


def build_parser():
    """真实命令表。测试直接复用，避免测试里复刻一份再慢慢漂移。"""
    parser = argparse.ArgumentParser(
        prog="botctl", description="微信机器人统一入口"
    )
    parser.add_argument("--profile", default="", help="第二实例的名字")
    sub = parser.add_subparsers(dest="command")

    doctor = sub.add_parser("doctor", help="环境体检")
    doctor.set_defaults(func=cmd_doctor)

    selftest = sub.add_parser("selftest", help="群内能力自检（临时档案，不碰真实数据）")
    selftest.set_defaults(func=cmd_selftest)

    start = sub.add_parser("start", help="启动")
    start.add_argument("--skip-doctor", action="store_true", help="跳过端口预检")
    start.add_argument(
        "--no-supervise", action="store_true",
        help="不加守护（崩溃后不自动重启）",
    )
    start.add_argument(
        "--with-wechat", action="store_true",
        help="macOS：连补丁版微信 + Gadget + OneBot 一起拉起（较慢）",
    )
    start.add_argument(
        "-y", "--yes", action="store_true",
        help="缺配置时按默认值生成，不交互",
    )
    start.set_defaults(func=cmd_start)

    sub.add_parser("stop", help="停止").set_defaults(func=cmd_stop)
    restart = sub.add_parser("restart", help="重启")
    restart.add_argument("--with-wechat", action="store_true")
    restart.set_defaults(func=cmd_restart)
    sub.add_parser("status", help="状态").set_defaults(func=cmd_status)

    logs = sub.add_parser("logs", help="看日志")
    logs.add_argument("-n", "--lines", type=int, default=0, help="只看最后 N 行")
    logs.set_defaults(func=cmd_logs)

    sub.add_parser("gui", help="打开管理界面").set_defaults(func=cmd_gui)
    install_cmd = sub.add_parser("install", help="一键部署（venv/依赖/配置/体检）")
    install_cmd.add_argument("--no-venv", action="store_true", help="直接用当前解释器")
    install_cmd.set_defaults(func=cmd_install)

    autostart_cmd = sub.add_parser("autostart", help="开机自启")
    autostart_cmd.add_argument(
        "action", nargs="?", default="status", choices=["on", "off", "status"]
    )
    autostart_cmd.set_defaults(func=cmd_autostart)

    version_cmd = sub.add_parser("version", help="版本")
    version_cmd.add_argument("--json", action="store_true", help="输出 JSON")
    version_cmd.set_defaults(func=cmd_version)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    global _SUPERVISE
    if getattr(args, "no_supervise", False):
        _SUPERVISE = False
    if args.profile:
        os.environ["WXBOT_PROFILE_NAME"] = args.profile
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
