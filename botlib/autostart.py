"""开机自启：macOS launchd / Windows 计划任务 / Linux systemd。

为什么不用「登录项」或启动文件夹跑一个 .bat：那些方式都会弹终端窗口，
用户一关就把服务带走。这里注册的是系统级托管：
  * macOS：LaunchAgent，RunAtLoad + KeepAlive 交给 launchd；
  * Windows：计划任务，登录时触发，pythonw 起 GUI，bot 由守护拉；
  * Linux：systemd --user 单元。

统一约定：始终「启动管理界面」，而不是直接起 bot。界面的进程管理会按正确
顺序拉桥和 bot，用户开机后打开浏览器就能看到状态，也方便手动停。
"""

from __future__ import annotations

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IS_WINDOWS = sys.platform.startswith("win")
IS_MACOS = sys.platform == "darwin"

LABEL = "com.wxbot.gui"
WINDOWS_TASK = "WeChatBotGUI"


def _gui_command():
    """自启跑的命令。

    必须和「现在跑的这个解释器」同源：依赖装在 .venv 里，注册成系统
    python 的话开机后第一次 import 就会缺 PIL/frida。Windows 用 pythonw
    是为了不弹黑框，.venv 里没有就退回 python.exe。
    """
    from botlib import pythonenv

    python = pythonenv.interpreter(ROOT, windowless=IS_WINDOWS)
    if IS_WINDOWS:
        windowless = os.path.join(os.path.dirname(python), "pythonw.exe")
        if os.path.exists(windowless):
            python = windowless
    return python, os.path.join(ROOT, "gui", "server.py")


def plist_path():
    return os.path.expanduser("~/Library/LaunchAgents/%s.plist" % LABEL)


def unit_path():
    return os.path.expanduser("~/.config/systemd/user/wxbot-gui.service")


def _xml_escape(text):
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _plist():
    python, script = _gui_command()
    return """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>{label}</string>
  <key>ProgramArguments</key>
  <array>
    <string>{python}</string>
    <string>{script}</string>
  </array>
  <key>WorkingDirectory</key><string>{root}</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>{log}</string>
  <key>StandardErrorPath</key><string>{log}</string>
  <key>EnvironmentVariables</key>
  <dict><key>PYTHONUNBUFFERED</key><string>1</string></dict>
</dict>
</plist>
""".format(
        label=LABEL,
        python=_xml_escape(python),
        script=_xml_escape(script),
        root=_xml_escape(ROOT),
        log=_xml_escape(os.path.join(ROOT, "state", "launchd.log")),
    )


def _unit():
    python, script = _gui_command()
    return """[Unit]
Description=WeChat Bot GUI
After=network-online.target

[Service]
Type=simple
WorkingDirectory={root}
ExecStart={python} {script}
Restart=always
RestartSec=3
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=default.target
""".format(root=ROOT, python=python, script=script)


def install():
    if IS_MACOS:
        return _install_launchd()
    if IS_WINDOWS:
        return _install_task()
    return _install_systemd()


def uninstall():
    if IS_MACOS:
        return _uninstall_launchd()
    if IS_WINDOWS:
        return _uninstall_task()
    return _uninstall_systemd()


def status():
    if IS_MACOS:
        return os.path.exists(plist_path())
    if IS_WINDOWS:
        return _run(["schtasks", "/Query", "/TN", WINDOWS_TASK]).returncode == 0
    return os.path.exists(unit_path())


def atomic_write(path, text):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(temporary, path)


def _run(args):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=30)
    except (subprocess.SubprocessError, OSError) as error:
        return subprocess.CompletedProcess(args, 1, "", str(error))


def _install_launchd():
    path = plist_path()
    atomic_write(path, _plist())
    # 先摘掉旧的，否则同名 label 会报 already loaded。
    _run(["launchctl", "bootout", "gui/%d/%s" % (os.getuid(), LABEL)])
    result = _run(["launchctl", "bootstrap", "gui/%d" % os.getuid(), path])
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        return False, "launchctl 注册失败：%s" % (detail or result.returncode)
    return True, "已注册开机自启（LaunchAgent %s）" % LABEL


def _uninstall_launchd():
    _run(["launchctl", "bootout", "gui/%d/%s" % (os.getuid(), LABEL)])
    try:
        os.remove(plist_path())
    except FileNotFoundError:
        return True, "本来就没有配置开机自启"
    except OSError as error:
        return False, "删除 plist 失败：%s" % error
    return True, "已取消开机自启"


def _install_task():
    python, script = _gui_command()
    result = _run([
        "schtasks", "/Create", "/TN", WINDOWS_TASK, "/F",
        "/SC", "ONLOGON", "/RL", "LIMITED",
        "/TR", '"%s" "%s"' % (python, script),
    ])
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        return False, "计划任务创建失败：%s" % (detail or result.returncode)
    return True, "已注册登录自启（计划任务 %s）" % WINDOWS_TASK


def _uninstall_task():
    result = _run(["schtasks", "/Delete", "/TN", WINDOWS_TASK, "/F"])
    if result.returncode != 0:
        return True, "本来就没有配置开机自启"
    return True, "已取消开机自启"


def _install_systemd():
    path = unit_path()
    atomic_write(path, _unit())
    _run(["systemctl", "--user", "daemon-reload"])
    result = _run(["systemctl", "--user", "enable", "--now", "wxbot-gui.service"])
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        return False, "systemd 启用失败：%s" % (detail or result.returncode)
    return True, "已注册开机自启（systemd --user）"


def _uninstall_systemd():
    _run(["systemctl", "--user", "disable", "--now", "wxbot-gui.service"])
    try:
        os.remove(unit_path())
    except FileNotFoundError:
        return True, "本来就没有配置开机自启"
    except OSError as error:
        return False, "删除 unit 失败：%s" % error
    return True, "已取消开机自启"
