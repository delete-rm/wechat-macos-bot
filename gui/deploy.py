"""本地部署与打包分享。

这个模块只做两件事：

1. **部署检查/打补丁**：确认这台机器具备跑起来的最小条件（macOS 版本、Python、
   微信本体、Frida Gadget、onebot 可执行、模型端点），并在需要时从原版微信
   复制一份、注入 Gadget、改成独立 bundle id。原版微信永远不动。

2. **打包分享**：产出一个 zip，里面只有代码、补丁工具和必要资源，
   不带 API Key、不带个人聊天记录、不带 names/memory/transcript、
   不带原版微信本体（那是腾讯的版权物，让使用者自己从官网装）。

为什么不做成"一键安装到别人电脑"：补丁版微信需要签名的本地副本、
登录态和 Frida 注入，只能在目标机器上做。能自动化的是"把材料和步骤准备好"。
"""

from __future__ import annotations

import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IS_WINDOWS = sys.platform.startswith("win")

ORIGINAL_APP = "/Applications/WeChat.app"
PATCH_SCRIPT = os.path.join(ROOT, "patch_wechat.sh")
VENDOR = os.path.join(ROOT, "vendor")
DEFAULT_PATCHED = os.path.expanduser("~/Applications/WeChat-Bot.app")

# hook 偏移（sendFuncAddr / req2buf / Message 布局 / R3 task 等）是逐构建逆向出来的。
# 4.1.15 有两个常见构建：270115（官网包）与 270135（逆向基线，
# version_bin/WeChatMac_4.1.15.dmg）；只有 270135 在表里。
# 4.2.1（270627 / WeChatBundleVersion 4.2.1.35）使用独立的 4_2_1_mac.json：
# 入站走 Message 终结器 0x40deefc（v4_2_1 字段布局），发送只走 R3。
# 用错构建不会报错，只会「能收不能发」甚至静默不工作，看起来像网络问题。
# 所以这里必须硬校验，宁可拒绝，也不给一个静默坏的补丁版。
SUPPORTED_BUILDS = {
    "270135": {"version": "4.1.15", "config": "4_1_15_55_r3.json"},
    "270627": {"version": "4.2.1", "config": "4_2_1_mac.json"},
}
# 兼容旧引用：默认/首选构建（仓库自带离线 DMG 的 4.1.15 基线）。
SUPPORTED_BUILD = "270135"
SUPPORTED_VERSION = "4.1.15"


def supported_builds_text():
    """给界面/报错用的一句话，如 `4.1.15（270135）/ 4.2.1（270627）`。"""
    return " / ".join(
        "%s（build %s）" % (item["version"], build)
        for build, item in SUPPORTED_BUILDS.items()
    )

# 分享包里绝不放的东西：个人数据、密钥、缓存、逆向产物、虚拟环境。
EXCLUDE_DIRS = {
    ".git", "__pycache__", ".container_backup", "staging",
    "image_store", "sticker_cache", "transcript", "cdn_dump", "brain",
    "control_inbox", "state", ".wechatbot-tasks", "codex-sessions",
    "backups",                         # 每次保存的整份配置副本，含 api_key
    "journal",                         # 每日摘要 Markdown，含真人原话
    "wcferry_media",                   # Windows 桥下载的图片/语音
    "version_bin",                     # 700MB 的 dmg/dylib，属于逆向素材
    "wechat_chatter",                  # IDA / diaphora 分析工程
    "tests",                           # 可选：分享时不需要
}
EXCLUDE_FILES = {
    "bot_config.json",                 # 含 api_key / state_dir / wxid
    "names.json", "MEMORY.md", "profile.json", "night.json",
    "sticker_book.json", "group_prompts.json", "events.jsonl",
    "bot.log", "bot.out", "bot.test.log", "prompts_backup.json",
    "schedules.json", "schedules.json.tmp", ".env",
    # 运行数据：默认 state_dir 就是仓库根目录，这些文件会和源码放在一起。
    # usage.db 含会话 key 与花费；facts/kb 含真人原话；trace 含上下文统计。
    "usage.db", "usage.db-shm", "usage.db-wal",
    "budget_alerts.json",
    "facts.json", "kb.json", "notices.json", "followups.json",
    "handoff.json", "pollbook.json", "roster.json", "quiz.json",
    "slang.json", "watches.json", "mute.json", "repush.json",
    "digest_state.json", "weekly_push.json", "journal_state.json",
    "morning_state.json", "radar_state.json", "faq_state.json",
    "llm_breaker.json", "trace.jsonl",
    "voice_profiles.json", "voiceprints.json",
    "care.json", "supervisor.json", "supervisor.json.tmp",
    "contacts_export.json",            # 通讯录导出，含真实昵称与 wxid
    "kb_guide.json", "kb_glance.json", "kb_bulletin.json", "notice.json",
}
EXCLUDE_SUFFIXES = (".bak", ".bak-", ".log", ".orig")

# 单个大文件的上限：超过它的多半是逆向素材或缓存。但部署必需的几个二进制是例外，
# 少了它们，别人拿到包也生成不了补丁版（这个坑踩过一次：57MB 的 Gadget 被跳过）。
LARGE_ALLOWED = {
    os.path.join("vendor", "FridaGadget.dylib"),
    os.path.join("vendor", "frida-gadget.dylib.xz"),
    os.path.join("onebot_release", "onebot", "onebot"),
}


def _run(args, timeout=30, cwd=None, **extra):
    try:
        result = subprocess.run(
            args, capture_output=True, text=True, timeout=timeout, cwd=cwd, **extra
        )
        return result.returncode, (result.stdout or "") + (result.stderr or "")
    except (subprocess.SubprocessError, FileNotFoundError, OSError, ValueError) as error:
        return 127, "%s: %s" % (type(error).__name__, error)


def _plist(app, key):
    try:
        with open(os.path.join(app, "Contents", "Info.plist"), "rb") as handle:
            return plistlib.load(handle).get(key)
    except (OSError, ValueError):
        return None


def _binary(app):
    return os.path.join(app, "Contents", "MacOS", "WeChat")


def _has_gadget(app):
    code, out = _run(["/usr/bin/otool", "-L", _binary(app)], timeout=10)
    return code == 0 and "FridaGadget" in out


def _codesign_ok(app):
    code, _out = _run(["/usr/bin/codesign", "--verify", "--deep", "--strict", app], timeout=60)
    return code == 0


def _entitlements(app):
    """返回 app 的 entitlements 文本。读不到就返回空串。"""
    code, out = _run(
        ["/usr/bin/codesign", "-d", "--entitlements", "-", app], timeout=20
    )
    return out if code == 0 else ""


def _main_entitlements_ok(app):
    """主程序必须是 ad-hoc 可运行的组合：三个 hardening 豁免齐全，且不带沙盒。

    实测（2026-11-29，build 270135）：主程序加 app-sandbox 后，登录约 14 秒会在
    XTypeXPCClient 处 SIGTRAP；ad-hoc 签名没有 Apple 的 application-identifier，
    进沙盒反而访问不了字体 XPC。原版主进程的沙盒状态不能照抄到重签副本上。
    """
    ent = _entitlements(app)
    return (
        "com.apple.security.app-sandbox" not in ent
        and "com.apple.security.cs.allow-jit" in ent
        and "com.apple.security.cs.allow-unsigned-executable-memory" in ent
        and "com.apple.security.cs.disable-library-validation" in ent
    )


def _child_sandbox_ok(app):
    """子 app 必须同时有 app-sandbox 和 inherit，缺一个就会在登录后闪退。"""
    targets = []
    for base, dirs, _files in os.walk(os.path.join(app, "Contents")):
        for name in dirs:
            if name in ("XPlayer.app", "WeChatHelper.app", "WeChatAppEx.app"):
                targets.append(os.path.join(base, name))
    if not targets:
        return True
    for target in targets:
        ent = _entitlements(target)
        if "com.apple.security.app-sandbox" not in ent:
            return False
        if "com.apple.security.inherit" not in ent:
            return False
    return True


def _which(name):
    if IS_WINDOWS:
        return shutil.which(name) or ""
    for base in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"):
        path = os.path.join(base, name)
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return ""


def environment():
    """部署前置条件。每项都给出「缺了会怎样」，不然用户不知道该不该管。"""
    mac_version = ""
    code, out = _run(["/usr/bin/sw_vers", "-productVersion"], timeout=5)
    if code == 0:
        mac_version = out.strip()

    python_ok = sys.version_info >= (3, 9)
    raw_id = _plist(ORIGINAL_APP, "CFBundleIdentifier")
    original_ok = os.path.isdir(ORIGINAL_APP) and bool(raw_id)
    patched = _patched_app()
    original_build = _plist(ORIGINAL_APP, "CFBundleVersion") or ""
    original_version = _plist(ORIGINAL_APP, "CFBundleShortVersionString") or ""
    original_supported = original_build in SUPPORTED_BUILDS

    # codesign --deep --verify 在完整 app 上要 3 秒以上。下面几个字段都要看它，
    # 缓存一次就够：每打开一次面板多等 10 秒纯属浪费。
    patched_has_gadget = bool(patched) and _has_gadget(patched)
    patched_signed = bool(patched) and _codesign_ok(patched)
    patched_main_ok = bool(patched) and _main_entitlements_ok(patched)
    patched_child_ok = bool(patched) and _child_sandbox_ok(patched)
    patched_complete = patched_signed and patched_main_ok and patched_child_ok
    patched_version = (_plist(patched, "CFBundleShortVersionString") or "") if patched else ""
    patched_build = (_plist(patched, "CFBundleVersion") or "") if patched else ""
    patched_supported = patched_build in SUPPORTED_BUILDS if patched_build else False

    return {
        "macos": {"ok": bool(mac_version), "detail": mac_version or "读不到版本"},
        "python": {
            "ok": python_ok,
            "detail": "%d.%d.%d" % sys.version_info[:3],
            "path": sys.executable,
        },
        "wechat": {
            "ok": original_ok,
            "detail": (
                "%s · build %s%s" % (
                    raw_id, original_build or "?",
                    "" if original_supported else "（本工具只支持 %s）" % supported_builds_text(),
                )
                if original_ok else "未安装微信（需要 %s）" % supported_builds_text()
            ),
            "path": ORIGINAL_APP,
            "version": original_version,
            "build": original_build,
            # 环境本身"有这个 app"算 ok，但能不能打补丁是另一回事。
            "supported": original_supported,
        },
        "source": _source_info(),
        "patched": {
            "ok": bool(patched),
            "detail": (
                "%s · %s (build %s)%s · gadget %s · 签名 %s · 沙盒 %s" % (
                    os.path.basename(patched),
                    patched_version or "?",
                    patched_build or "?",
                    "" if patched_supported else "（未适配）",
                    "有" if patched_has_gadget else "无",
                    "通过" if patched_signed else "不通过",
                    "按实测关闭" if patched_main_ok else "不匹配",
                ) if patched else "还没生成补丁版（点「生成补丁版微信」）"
            ),
            "path": patched or "",
            "bundle_id": _plist(patched, "CFBundleIdentifier") if patched else "",
            "version": patched_version,
            "build": patched_build,
            "supported": patched_supported,
            "sandbox": False,
            "main_entitlements": patched_main_ok,
            "child_sandbox": patched_child_ok,
        },
        "signing": {
            "ok": patched_complete,
            "detail": (
                "签名与 entitlements 完整"
                if patched_complete
                else ("补丁版签名或 entitlements 不匹配，运行 ./sign_bot.sh repair 修复"
                      if patched else "生成补丁版后再检查")
            ),
        },
        "gadget": {
            "ok": os.path.isfile(os.path.join(VENDOR, "FridaGadget.dylib")),
            "detail": "vendor/FridaGadget.dylib",
        },
        "insert_dylib": {
            "ok": os.path.isfile(os.path.join(VENDOR, "insert_dylib", "insert_dylib_bin")),
            "detail": "vendor/insert_dylib",
        },
        "onebot": {
            "ok": os.path.isfile(os.path.join(ROOT, "onebot_release", "onebot", "onebot")),
            "detail": "onebot_release/onebot/onebot（arm64）",
        },
        "codesign": {
            "ok": bool(_which("codesign")),
            "detail": "Xcode Command Line Tools",
        },
        "frida": {
            "ok": _has_module("frida"),
            "detail": "python3 -m pip install frida",
        },
        "pillow": {
            "ok": _has_module("PIL"),
            "detail": "python3 -m pip install pillow",
        },
        "numpy": {
            "ok": _has_module("numpy"),
            "detail": "语音理解可选；没有时只影响语音",
            "optional": True,
        },
        "asr": {
            "ok": os.path.isdir(os.path.join(VENDOR, "python", "sherpa_onnx"))
                 and os.path.isfile(os.path.join(
                     VENDOR, "models",
                     "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17",
                     "model.int8.onnx")),
            "detail": "语音转文字可选；分享包里不含模型权重",
            "optional": True,
        },
        "ffmpeg": {
            "ok": bool(_which("ffmpeg")),
            "detail": "视频取帧可选；brew install ffmpeg",
            "optional": True,
        },
    }


def _has_module(name):
    try:
        __import__(name)
        return True
    except Exception:
        return False


def _running_patched_app():
    """正在监听 27042 的补丁版 .app 路径（和 wxbot.sh / botctl.py 同一判据）。"""
    if IS_WINDOWS:
        return ""
    code, out = _run(
        ["/usr/sbin/lsof", "-nP", "-iTCP:27042", "-sTCP:LISTEN", "-t"], timeout=3
    )
    if code != 0 or not out.strip():
        return ""
    pid = out.strip().splitlines()[0].strip()
    if not pid.isdigit():
        return ""
    code, files = _run(
        ["/usr/sbin/lsof", "-nP", "-p", pid, "-a", "-d", "txt"], timeout=3
    )
    if code != 0:
        return ""
    suffix = "/Contents/MacOS/WeChat"
    for line in files.splitlines():
        parts = line.split(None, 8)
        if len(parts) < 9:
            continue
        path = parts[8].strip()
        if path.endswith(suffix):
            app = path[:-len(suffix)]
            if os.path.isdir(app) and _has_gadget(app):
                return app
    return ""


def _patched_app():
    """找一个可用的补丁版：优先正在跑的 Gadget 实例，其次 4.2.1 / 默认路径。"""
    running = _running_patched_app()
    if running:
        return running
    for candidate in (
        os.path.expanduser("~/Applications/WeChat-421.app"),
        DEFAULT_PATCHED,
    ):
        if os.path.isdir(candidate) and _has_gadget(candidate):
            return candidate
    if os.path.isdir(DEFAULT_PATCHED):
        return DEFAULT_PATCHED
    base = os.path.expanduser("~/Applications")
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return ""
    for name in names:
        if not name.lower().startswith("wechat") or not name.endswith(".app"):
            continue
        path = os.path.join(base, name)
        if _has_gadget(path):
            return path
    return ""


def _dmg_path():
    """仓库里带的离线安装包（逆向后留下的），有就能直接拿来打补丁。"""
    for name in ("WeChatMac_4.1.15.dmg", "WeChatMac_4.2.1.dmg"):
        path = os.path.join(ROOT, "version_bin", name)
        if os.path.isfile(path):
            return path
    return ""


def _source_info():
    """打补丁的源：优先用本机已装的正确构建，否则用仓库里的 DMG。

    为什么需要"源"这一项：官网现在给的是 270115，而 hook 偏移只对 270135 有效。
    直接拿 /Applications/WeChat.app 打出来的补丁版能登录、能收消息，但发不出去，
    而且不报错。必须先告诉用户源对不对。
    """
    file_build = _plist(ORIGINAL_APP, "CFBundleVersion") or ""
    if os.path.isdir(ORIGINAL_APP) and file_build in SUPPORTED_BUILDS:
        info = SUPPORTED_BUILDS[file_build]
        return {
            "ok": True,
            "kind": "app",
            "path": ORIGINAL_APP,
            "detail": "本机 /Applications/WeChat.app 是 %s / build %s，可直接打补丁"
                      % (info["version"], file_build),
        }
    dmg = _dmg_path()
    if dmg:
        return {
            "ok": True,
            "kind": "dmg",
            "path": dmg,
            "detail": "用仓库内 %s 挂载" % os.path.basename(dmg),
        }
    if os.path.isdir(ORIGINAL_APP):
        return {
            "ok": False,
            "kind": "app",
            "path": ORIGINAL_APP,
            "detail": "本机微信是 build %s，但本工具只支持 %s；需要对应版本的安装包"
                      % (file_build or "?", supported_builds_text()),
        }
    return {"ok": False, "kind": "", "path": "", "detail": "没有可用的微信安装源"}


def patch_status():
    if IS_WINDOWS:
        return _patch_status_windows()
    env = environment()
    required = [key for key, item in env.items() if not item.get("optional")]
    missing = [key for key in required if not env[key]["ok"]]
    return {
        "ok": not missing,
        # 前端按这个字段切换「补丁版 / wcferry」两套文案。缺省曾经被当成
        # macOS 兜底，显式给出来免得以后再加平台时又要改前端。
        "platform": "macos",
        "missing": missing,
        "components": env,
        "can_patch": env["wechat"]["ok"] and env["gadget"]["ok"] and env["insert_dylib"]["ok"],
        "patched": env["patched"]["path"],
    }


WINDOWS_WECHAT_VERSIONS = ("3.9.12.51",)


def _windows_wechat():
    """找 Windows 微信并读出文件版本。

    wcferry 只能注入 3.9.12.51（32 位）。装成 4.x 时它能启动、能登录，
    但一条消息都收不到，看起来像"桥坏了"。这里提前把版本摆出来。
    """
    candidates = []
    for env in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if not base:
            continue
        candidates.append(os.path.join(base, "Tencent", "WeChat", "WeChat.exe"))
        candidates.append(os.path.join(base, "Tencent", "Weixin", "Weixin.exe"))
    found = next((path for path in candidates if os.path.isfile(path)), "")
    if not found:
        return {
            "found": False,
            "path": "",
            "version": "",
            "supported": False,
            "detail": "没找到微信。需要 3.9.12.51（32 位），装之前先退出微信",
        }
    version = _windows_file_version(found)
    supported = any(version.startswith(item) for item in WINDOWS_WECHAT_VERSIONS)
    if not version:
        detail = "%s · 读不到版本，确认是不是 3.9.12.51" % found
    elif supported:
        detail = "%s · %s ✓" % (os.path.basename(found), version)
    else:
        detail = "%s · %s（wcferry 只支持 3.9.12.51）" % (os.path.basename(found), version)
    return {
        "found": True,
        "path": found,
        "version": version,
        "supported": supported,
        "detail": detail,
    }


def _windows_file_version(path):
    """用 PowerShell 读 exe 的文件版本；读不到返回空串。"""
    script = (
        "(Get-Item -LiteralPath '%s').VersionInfo.FileVersion"
        % str(path).replace("'", "''")
    )
    try:
        info = subprocess.STARTUPINFO()
        info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        info.wShowWindow = 0
        code, out = _run(
            ["powershell", "-NoProfile", "-Command", script], timeout=8,
            startupinfo=info,
        )
    except (AttributeError, ValueError):
        return ""
    if code != 0:
        return ""
    return (out or "").strip().splitlines()[0].strip() if out.strip() else ""


def _patch_status_windows():
    """Windows 不需要打补丁：wcferry 直接注入官方微信 3.9.12.51。

    所以这里的「部署」变成检查依赖，而不是复制/重签微信。组件名保持与 macOS
    一致（python/wechat/frida/...），前端那套渲染逻辑继续可用。
    """
    python_ok = sys.version_info >= (3, 9)
    wcf_ok = _has_module("wcferry")
    wechat = _windows_wechat()
    bridge_ok = os.path.isfile(os.path.join(ROOT, "wcferry_bridge.py"))
    components = {
        "macos": {
            "ok": True,
            "detail": "Windows（wcferry 后端）",
            "optional": True,
        },
        "python": {
            "ok": python_ok,
            "detail": "%d.%d.%d" % sys.version_info[:3],
            "path": sys.executable,
        },
        "wechat": {
            # 装没装微信是环境事实，能不能用是另一回事（4.x 装了也白装）。
            "ok": wechat["found"],
            "detail": wechat["detail"],
            "path": wechat["path"],
            "version": wechat["version"],
            "build": wechat["version"],
            "supported": wechat["supported"],
        },
        "patched": {
            "ok": bridge_ok,
            "detail": "wcferry 不修改微信本体，无需补丁版" if bridge_ok
            else "缺 wcferry_bridge.py",
            "path": os.path.join(ROOT, "wcferry_bridge.py") if bridge_ok else "",
        },
        "signing": {"ok": True, "detail": "Windows 无需重签"},
        "gadget": {
            "ok": wcf_ok,
            "detail": "wcferry 注入器（wcf.exe + spy.dll）" if wcf_ok
            else "pip install wcferry",
        },
        "insert_dylib": {"ok": True, "detail": "macOS 专用，Windows 不适用", "optional": True},
        "onebot": {
            "ok": bridge_ok,
            "detail": "wcferry_bridge.py 提供 OneBot 兼容接口",
        },
        "codesign": {"ok": True, "detail": "macOS 专用，Windows 不适用", "optional": True},
        "frida": {"ok": True, "detail": "macOS 专用，Windows 用 wcferry", "optional": True},
        "pillow": {"ok": _has_module("PIL"), "detail": "python -m pip install pillow"},
        "numpy": {
            "ok": _has_module("numpy"),
            "detail": "语音理解可选；没有时只影响语音",
            "optional": True,
        },
        "asr": {
            "ok": os.path.isdir(os.path.join(VENDOR, "python", "sherpa_onnx"))
            and os.path.isfile(os.path.join(
                VENDOR, "models",
                "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17",
                "model.int8.onnx")),
            "detail": "语音转文字可选；分享包里不含模型权重",
            "optional": True,
        },
        "ffmpeg": {
            "ok": bool(_which("ffmpeg")),
            "detail": "语音转码与视频取帧需要；winget install Gyan.FFmpeg",
            "optional": True,
        },
    }
    required = [key for key, item in components.items() if not item.get("optional")]
    missing = [key for key in required if not components[key]["ok"]]
    return {
        "ok": not missing,
        "missing": missing,
        "components": components,
        "can_patch": False,
        "patched": components["patched"]["path"],
        "platform": "windows",
    }


def _mount_dmg(path):
    """挂载 DMG，返回 (挂载点, 卸载函数)。失败返回 (None, None)。"""
    code, out = _run(["/usr/bin/hdiutil", "attach", "-readonly", "-nobrowse",
                      "-noautoopen", "-plist", path], timeout=180)
    if code != 0:
        return None, None
    mount_point = ""
    try:
        import plistlib as _pl
        data = _pl.loads(out.encode("utf-8"))
        for entity in data.get("system-entities") or []:
            point = entity.get("mount-point")
            if point:
                mount_point = point
                break
    except Exception:
        # 老版本 hdiutil 的 -plist 输出也可能解析失败，从 /Volumes 里找最新的。
        volumes = sorted(
            (os.path.join("/Volumes", name) for name in os.listdir("/Volumes")),
            key=lambda p: os.path.getmtime(p), reverse=True)
        mount_point = volumes[0] if volumes else ""
    if not mount_point:
        return None, None

    def unmount():
        _run(["/usr/bin/hdiutil", "detach", mount_point], timeout=60)

    return mount_point, unmount


def _app_in(mount_point):
    for name in os.listdir(mount_point):
        if not name.endswith(".app"):
            continue
        path = os.path.join(mount_point, name)
        if os.path.isdir(path) and os.path.isfile(_binary(path)):
            return path
    return ""


def make_patched_app(source="", name="WeChat-Bot", bundle_id=""):
    """从原版微信复制一份并注入 Gadget。原版目录只读，不会被改。

    产物：~/Applications/<name>.app，bundle id 默认改成 <原id>.bot，
    这样它有自己的沙盒容器，不会和原版抢登录态。
    """
    source = str(source or "").strip()
    unmount = None
    if not source:
        info = _source_info()
        if not info["ok"]:
            return {"ok": False, "message": info["detail"]}
        source = info["path"]
    if source.lower().endswith(".dmg"):
        mount_point, unmount = _mount_dmg(source)
        if not mount_point:
            return {"ok": False, "message": "挂载 DMG 失败：%s" % source}
        app = _app_in(mount_point)
        if not app:
            if unmount:
                unmount()
            return {"ok": False, "message": "DMG 里没找到 WeChat.app"}
        source = app
    if not os.path.isdir(source):
        return {"ok": False, "message": "找不到微信本体：%s" % source}
    if source == DEFAULT_PATCHED or source.startswith(os.path.expanduser("~/Applications")):
        return {"ok": False, "message": "源必须是原版微信，不能拿补丁版再打一次"}
    build = _plist(source, "CFBundleVersion") or ""
    if build not in SUPPORTED_BUILDS:
        return {
            "ok": False,
            "message": "源微信是 build %s，但 hook 偏移只支持 %s。"
                       "用不匹配的版本打补丁会「能收不能发」，而且不报错。"
                       % (build or "?", supported_builds_text()),
            "build": build,
        }
    for key, path in (
        ("FridaGadget.dylib", os.path.join(VENDOR, "FridaGadget.dylib")),
        ("insert_dylib", os.path.join(VENDOR, "insert_dylib", "insert_dylib_bin")),
        ("patch_wechat.sh", PATCH_SCRIPT),
    ):
        if not os.path.exists(path):
            return {"ok": False, "message": "缺少 %s：%s" % (key, path)}

    env = dict(os.environ)
    if bundle_id:
        env["WXBOT_BUNDLE_ID"] = str(bundle_id).strip()
    started = time.time()
    try:
        code, out = _run(
            ["/bin/bash", PATCH_SCRIPT, source, name],
            timeout=1800,
            cwd=ROOT,
            env=env,
        )
    finally:
        if unmount:
            unmount()
    # patch_wechat.sh 几十秒到几分钟（1.4G 复制 + 重签），超时说明卡住了。
    target = os.path.join(os.path.expanduser("~/Applications"), name + ".app")
    ok = code == 0 and os.path.isdir(target)
    return {
        "ok": ok,
        "message": out.strip()[-3000:],
        "path": target if ok else "",
        "seconds": round(time.time() - started, 1),
        "bundle_id": _plist(target, "CFBundleIdentifier") if ok else "",
        "patched": _has_gadget(target) if ok else False,
        "signed": _codesign_ok(target) if ok else False,
    }


def _sanitized_config():
    """生成一份可分享的配置：去掉密钥、个人路径、wxid。"""
    # 和 bot / GUI 用同一条规则：WXBOT_CONFIG 指向哪份就读哪份。
    path = os.environ.get("WXBOT_CONFIG") or os.path.join(ROOT, "bot_config.json")
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, ValueError):
        # 隔离配置常常还不存在；不要因此生成一份「只有默认值」的分享包，
        # 否则别人拿到手会发现所有开关都是默认、模型端点也是空的。
        try:
            with open(os.path.join(ROOT, "bot_config.example.json"), encoding="utf-8") as handle:
                raw = json.load(handle)
        except (OSError, ValueError):
            raw = {}
    raw.pop("api_key", None)
    raw["api_key"] = ""
    raw["state_dir"] = ""
    raw["wechat_files_dir"] = ""
    raw["cdn_dump_dir"] = ""
    raw["onebot_image_dir"] = ""
    raw["bot_wxid"] = ""
    raw["bot_name"] = ""
    raw["at_keywords"] = []
    raw["night_targets"] = ""
    raw["group_whitelist"] = []
    # persona 里常写着本人的称呼、身份和关系，不能原样带走。
    raw["persona"] = (
        "你是这个微信号本人，说话自然、简短，像真人微信聊天，"
        "一般 1-3 句，不用 Markdown，不列条目，不解释自己是 AI。"
    )
    return raw


def _portable_config():
    """分享包里的 bot_config.json：能直接跑，但不含任何个人数据。

    state_dir 留空 → botlib.config 会回落到配置文件所在目录（也就是解压后的
    项目根），别人换台机器不用改路径。wechat_files_dir 留空 → 由 botlib 自动
    探测补丁版容器。模型端点和 token 保留结构，值需要使用者自己填。
    """
    raw = _sanitized_config()
    raw["api_base"] = "http://127.0.0.1:3425/v1"
    raw["model"] = "zcode/GLM-5.4"
    raw["onebot"] = "http://127.0.0.1:58080"
    raw["token"] = "MuseBot"
    raw["bot_name"] = "小号"
    raw["at_keywords"] = ["@机器人", "机器人"]
    raw["persona"] = (
        "你是这个微信号本人，说话自然、简短，像真人微信聊天，"
        "一般 1-3 句，不用 Markdown，不列条目，不解释自己是 AI。"
    )
    return raw


def _iter_files(include_installer=False):
    for dirpath, dirnames, filenames in os.walk(ROOT):
        rel_dir = os.path.relpath(dirpath, ROOT)
        parts = [] if rel_dir == "." else rel_dir.split(os.sep)
        excluded_dirs = set(EXCLUDE_DIRS)
        if include_installer:
            # 完整包要带上 version_bin/ 里的离线安装包（4.1.15 / 270135 或
            # 4.2.1 / 270627）：官网现在给的构建不一定是对得上的那一个，
            # 用错构建打出来的补丁版会「能收不能发」。没有 dmg，别人装了也用不了。
            excluded_dirs.discard("version_bin")
        if any(part in excluded_dirs for part in parts):
            dirnames[:] = []
            continue
        dirnames[:] = sorted(
            name for name in dirnames
            if name not in excluded_dirs and not name.startswith(".")
        )
        for name in sorted(filenames):
            if name in EXCLUDE_FILES:
                continue
            if name.startswith("."):
                continue
            if any(name.endswith(suffix) or suffix + "-" in name for suffix in EXCLUDE_SUFFIXES):
                continue
            # 补丁版脚本的备份是几 MB 的无用副本
            if name.startswith("script.js.bak"):
                continue
            path = os.path.join(dirpath, name)
            if not os.path.isfile(path):
                continue
            rel = os.path.relpath(path, ROOT)
            if rel.startswith("version_bin" + os.sep):
                # 只带 dmg，逆向用的 dylib 不带（170MB，且没有独立用途）。
                if not (include_installer and name.endswith(".dmg")):
                    continue
            if (os.path.getsize(path) > 40 * 1024 * 1024
                    and rel.replace(os.sep, "/") not in
                    {item.replace(os.sep, "/") for item in LARGE_ALLOWED}
                    and not (include_installer and name.endswith(".dmg"))):
                continue
            yield path, rel


def build_bundle(target="", include_installer=True):
    """打一个可分发的 zip。返回路径、大小、包含/排除清单。"""
    stamp = time.strftime("%Y%m%d-%H%M")
    target = str(target or "").strip() or os.path.join(
        os.path.expanduser("~/Desktop"), "wxbot-share-%s.zip" % stamp)
    target = os.path.abspath(os.path.expanduser(target))
    os.makedirs(os.path.dirname(target) or ".", exist_ok=True)

    tmp_config = json.dumps(_sanitized_config(), ensure_ascii=False, indent=2) + "\n"
    included, excluded = [], []
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path, rel in _iter_files(include_installer=include_installer):
            if rel == "bot_config.json":
                continue
            try:
                archive.write(path, "wxbot/" + rel)
                included.append(rel)
            except OSError:
                excluded.append(rel)
        archive.writestr("wxbot/bot_config.example.json", tmp_config)
        # 解压后直接能跑：bot.py 找不到 bot_config.json 会 SystemExit，
        # 别人八成不会想到要先改名。给一份填好本地目录的默认配置。
        archive.writestr("wxbot/bot_config.json", json.dumps(
            _portable_config(), ensure_ascii=False, indent=2) + "\n")
        archive.writestr("wxbot/README-SHARE.md", _share_readme(include_installer))
    # 打包后立刻自检：缺了这些，别人拿到会用不了，而且现场很难判断原因。
    required = [
        "wxbot/bot.py",
        "wxbot/gui/server.py",
        "wxbot/gui/index.html",
        "wxbot/onebot_release/onebot/onebot",
        "wxbot/onebot_release/onebot/script.js",
        "wxbot/vendor/FridaGadget.dylib",
        "wxbot/vendor/insert_dylib/insert_dylib_bin",
        "wxbot/patch_wechat.sh",
        "wxbot/bot_config.example.json",
        "wxbot/bot_config.json",
    ]
    with zipfile.ZipFile(target) as archive:
        present = set(archive.namelist())
    missing = [name for name in required if name not in present]
    return {
        "ok": True,
        "path": target,
        "size": os.path.getsize(target),
        "files": len(included),
        "excluded": excluded[:20],
        "has_secrets": False,
        "missing": missing,
        "ready": not missing,
        "include_installer": bool(include_installer),
    }


def _share_readme(include_installer=True):
    installer_line = (
        "本包已附带 `version_bin/` 下的离线微信安装包（`WeChatMac_4.1.15.dmg` 为 "
        "4.1.15 / build 270135，`WeChatMac_4.2.1.dmg` 为 4.2.1 / build 270627），"
        "不需要自己找安装包。\n"
        if include_installer else
        "**本包不含微信安装包。** 你必须自备受支持构建的安装包："
        "4.1.15 / build 270135（放到 `version_bin/WeChatMac_4.1.15.dmg`），"
        "或 4.2.1 / build 270627（本机 `/Applications/WeChat.app` 即是）。"
        "4.1.15 的 build 270115 没有适配，用它打补丁会「能收不能发」。\n"
    )
    return """# 微信机器人（分享包）

这是一个 macOS 微信 AI 机器人。它不改原版微信，而是复制一份注入 Frida Gadget，
用自己的沙盒容器登录一个小号；原版微信可以继续照常用。

""" + installer_line + """

## 前置

- macOS（Apple Silicon）
- 微信：4.1.15 / build 270135，或 4.2.1 / build 270627（hook 偏移按构建校验）
- Xcode Command Line Tools（`xcode-select --install`）
- Python 3.9+

## 步骤

1. 解压后进入目录，双击 `wxbot-gui.sh` 或执行：

       ./wxbot-gui.sh start

2. 打开 http://127.0.0.1:36061/ ，在「本地部署」面板点「检查环境」。
3. 点「生成补丁版微信」。它会把 `/Applications/WeChat.app` 复制到
   `~/Applications/WeChat-Bot.app`，注入 Gadget、改成独立 bundle id 并重签。
   原版微信全程不动。
4. 填 `bot_config.json`（或直接在界面里改）：模型端点、API Key、机器人 wxid。
5. 在「运行控制」里点「整条链路重启」，用手机扫码登录补丁版微信。
6. 在微信里手动发一条消息，给发送通道注入 seed（每次重启微信都要做一次）。

## 不要分享的东西

`bot_config.json` 里有 API Key；`names.json`、`transcript/`、`MEMORY.md` 有聊天记录。
本包已移除这些文件，只保留 `bot_config.example.json`。

## 已知限制

- 补丁版登录的是独立容器，看不到原版微信的历史聊天记录。
- 发送通道依赖「手动发一条消息」拿到 seed，微信每次重启都会失效。
- 如果你把微信安装包一起分发，请注意那是腾讯的版权物；只应在你自己有权使用的
  范围内传递，并自行确认合规。
"""


def deploy_all():
    """一键：检查 → 打补丁（没有的话）。不自动登录、不自动重启微信。"""
    status = patch_status()
    if not status["can_patch"] and not status["patched"]:
        return {"ok": False, "stage": "check", "message": "环境缺项，先看检查结果",
                "status": status}
    if status["patched"]:
        return {"ok": True, "stage": "done", "message": "补丁版已存在，无需重新生成",
                "path": status["patched"], "status": status}
    result = make_patched_app()
    result["stage"] = "patch"
    result["status"] = patch_status()
    return result
