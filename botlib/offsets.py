"""热订阅微信版本偏移库管理器 + 三步上手就绪检查器。

功能：
  1. `local_configs(repo_root)`：扫描 `onebot_release/wechat_version/*.json`，输出版本、键数量与合法性；
  2. `verify_offset_payload(data)`：校验偏移 JSON 结构（键类型、值类型与核心锚点/键数门槛）；
  3. `check_manifest(manifest_url, ...)`：通过 HTTPS（或测试注入 fetcher）拉取远端偏移清单并与本地对比；
  4. `install_offset(repo_root, ...)`：校验单段安全文件名、可选 SHA-256 与结构后原子写入；
  5. `onboarding_steps(repo_root, cfg=None)`：为原生 App 与 Web GUI 提供清晰的 3 步就绪清单。
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import plistlib
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

from . import urlread

SAFE_OFFSET_FILENAME_RE = re.compile(r"^[A-Za-z0-9_.-]+\.json$")
_VERSION_FROM_FILE_RE = re.compile(r"^(\d+(?:_\d+)+)")
_HEX_RE = re.compile(r"^0x[0-9a-fA-F]+$")

CORE_ANCHOR_KEYS = frozenset({
    "recvMsg",
    "serviceScopeAddr",
    "sendFuncAddr",
    "buf2RespAddr",
    "req2bufEnterAddr",
    "messageFinalizerAddr",
})

KNOWN_BUILD_CONFIGS = {
    "270135": ("4.1.15", "4_1_15_55_r3.json"),
    "270627": ("4.2.1", "4_2_1_mac.json"),
}

MAX_OFFSET_BYTES = 2 * 1024 * 1024
MAX_MANIFEST_BYTES = 1 * 1024 * 1024
DEFAULT_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _offsets_dir(repo_root: str) -> str:
    root = os.path.abspath(str(repo_root or DEFAULT_REPO_ROOT))
    return os.path.join(root, "onebot_release", "wechat_version")


def _infer_version(filename: str, data=None) -> str:
    if isinstance(data, dict):
        for k in ("version", "_version", "wechat_version"):
            val = str(data.get(k) or "").strip()
            if val:
                return val
    m = _VERSION_FROM_FILE_RE.match(os.path.basename(str(filename or "")))
    if m:
        return m.group(1).replace("_", ".")
    return os.path.splitext(os.path.basename(str(filename or "")))[0]


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _is_valid_value(value, *, depth: int = 0) -> bool:
    if depth > 4:
        return False
    if isinstance(value, (str, int, bool)):
        return True
    if isinstance(value, dict):
        return all(
            isinstance(k, str) and bool(k.strip()) and _is_valid_value(v, depth=depth + 1)
            for k, v in value.items()
        )
    return False


def verify_offset_payload(data: dict) -> tuple[bool, str]:
    """校验微信偏移 JSON 载荷结构。返回 `(valid, reason)`。"""
    if not isinstance(data, dict) or not data:
        return False, "偏移配置必须是非空 JSON 对象"

    for k, v in data.items():
        if not isinstance(k, str) or not k.strip():
            return False, "偏移配置存在空或非字符串键名"
        if not _is_valid_value(v):
            return False, f"偏移键 {k!r} 的值类型非法（仅允许字符串/整数/布尔/嵌套对象）"
        if k.endswith("Addr") and isinstance(v, str) and v.strip():
            if not _HEX_RE.match(v.strip()):
                return False, f"地址偏移键 {k!r} 不是合法十六进制值：{v!r}"

    non_meta_keys = [k for k in data.keys() if not k.startswith("_")]
    has_anchor = bool(set(non_meta_keys) & CORE_ANCHOR_KEYS)
    if not has_anchor and len(non_meta_keys) < 10:
        return False, "偏移配置缺少核心锚点键（如 recvMsg / serviceScopeAddr）且有效键数不足 10 项"

    return True, "ok"


def local_configs(repo_root: str) -> list[dict]:
    """扫描 `onebot_release/wechat_version/*.json`，返回本地偏移库条目列表。"""
    base = _offsets_dir(repo_root)
    if not os.path.isdir(base):
        return []
    out = []
    for name in sorted(os.listdir(base)):
        if not name.endswith(".json"):
            continue
        full = os.path.join(base, name)
        if not os.path.isfile(full):
            continue
        data = None
        valid = False
        keys_count = 0
        reason = ""
        try:
            with open(full, encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                keys_count = len(data)
            valid, reason = verify_offset_payload(data)
        except (OSError, ValueError) as exc:
            reason = str(exc)
        out.append({
            "file": name,
            "version": _infer_version(name, data),
            "keys_count": keys_count,
            "valid": valid,
            "reason": "" if valid else reason,
        })
    return out


def _default_https_fetch(url: str, timeout: float) -> bytes:
    parsed = urllib.parse.urlparse(str(url or "").strip())
    if parsed.scheme != "https":
        raise ValueError("偏移清单地址必须使用 https://")
    ok, reason = urlread.validate_url(url, resolve_dns=True)
    if not ok:
        raise ValueError(f"偏移清单地址未通过安全校验：{reason}")
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "WeChatbot-Offsets/1.0", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(MAX_MANIFEST_BYTES + 1)
        if len(raw) > MAX_MANIFEST_BYTES:
            raise ValueError("偏移清单体积超出上限")
        return raw


def check_manifest(
    manifest_url: str,
    *,
    timeout: float = 10.0,
    repo_root: str = "",
    fetcher=None,
) -> dict:
    """拉取远端 HTTPS 偏移清单并与本地 `onebot_release/wechat_version/` 对比。"""
    url = str(manifest_url or "").strip()
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        return {
            "ok": False,
            "error": "偏移清单地址必须为合法 https:// URL",
            "manifest_url": url,
            "versions": [],
            "available_updates": [],
        }

    try:
        if callable(fetcher):
            raw = fetcher(url, float(timeout or 10.0))
        else:
            raw = _default_https_fetch(url, float(timeout or 10.0))
        if isinstance(raw, (bytes, bytearray)):
            manifest = json.loads(raw.decode("utf-8"))
        elif isinstance(raw, str):
            manifest = json.loads(raw)
        elif isinstance(raw, dict):
            manifest = raw
        else:
            raise ValueError("清单返回类型无法解析")
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return {
            "ok": False,
            "error": f"拉取或解析偏移清单失败：{exc}",
            "manifest_url": url,
            "versions": [],
            "available_updates": [],
        }

    if not isinstance(manifest, dict) or not isinstance(manifest.get("versions"), list):
        return {
            "ok": False,
            "error": "偏移清单格式错误：缺少 versions 数组",
            "manifest_url": url,
            "versions": [],
            "available_updates": [],
        }

    root = str(repo_root or DEFAULT_REPO_ROOT)
    base_dir = _offsets_dir(root)
    local_items = local_configs(root)
    local_by_file = {item["file"]: item for item in local_items}

    versions_out = []
    available_updates = []
    for entry in manifest["versions"]:
        if not isinstance(entry, dict):
            continue
        fname = str(entry.get("file") or "").strip()
        if not fname or ".." in fname or not SAFE_OFFSET_FILENAME_RE.match(fname):
            continue
        expected_sha = str(entry.get("sha256") or "").strip().lower()
        local_path = os.path.join(base_dir, fname)
        installed = fname in local_by_file and os.path.isfile(local_path)
        local_sha = ""
        if installed:
            try:
                local_sha = _sha256_file(local_path)
            except OSError:
                local_sha = ""

        if not installed:
            status = "available"
            up_to_date = False
        elif expected_sha and local_sha and not hmac.compare_digest(local_sha, expected_sha):
            status = "update_available"
            up_to_date = False
        else:
            status = "installed"
            up_to_date = bool(local_by_file[fname].get("valid", False))

        row = {
            "version": str(entry.get("version") or _infer_version(fname)),
            "build": str(entry.get("build") or ""),
            "file": fname,
            "url": str(entry.get("url") or ""),
            "sha256": expected_sha,
            "installed": installed,
            "up_to_date": up_to_date,
            "status": status,
            "local_sha256": local_sha,
        }
        versions_out.append(row)
        if status != "installed" or not up_to_date:
            available_updates.append(row)

    return {
        "ok": True,
        "manifest_url": url,
        "local_count": len(local_items),
        "versions": versions_out,
        "available_updates": available_updates,
    }


def install_offset(
    repo_root: str,
    *,
    filename: str,
    raw_bytes: bytes,
    expected_sha256: str = "",
) -> dict:
    """安全校验文件名、SHA-256 与 JSON 偏移结构后，原子写入 `onebot_release/wechat_version/`。"""
    fname = str(filename or "").strip()
    if (
        not fname
        or "/" in fname
        or "\\" in fname
        or ".." in fname
        or not SAFE_OFFSET_FILENAME_RE.match(fname)
    ):
        return {"ok": False, "error": f"非法偏移文件名：{fname!r}"}

    if not isinstance(raw_bytes, (bytes, bytearray)) or not raw_bytes:
        return {"ok": False, "error": "偏移文件内容为空"}
    if len(raw_bytes) > MAX_OFFSET_BYTES:
        return {"ok": False, "error": "偏移文件体积超出上限"}

    data_bytes = bytes(raw_bytes)
    actual_sha = hashlib.sha256(data_bytes).hexdigest()
    want_sha = str(expected_sha256 or "").strip().lower()
    if want_sha and not hmac.compare_digest(actual_sha, want_sha):
        return {
            "ok": False,
            "error": f"SHA-256 校验失败：期望 {want_sha[:16]}…，实际 {actual_sha[:16]}…",
        }

    try:
        parsed = json.loads(data_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        return {"ok": False, "error": f"偏移 JSON 解析失败：{exc}"}

    valid, reason = verify_offset_payload(parsed)
    if not valid:
        return {"ok": False, "error": f"偏移结构校验失败：{reason}"}

    target_dir = _offsets_dir(repo_root)
    os.makedirs(target_dir, exist_ok=True)
    target_path = os.path.join(target_dir, fname)
    tmp_path = target_path + f".{os.getpid()}.tmp"
    try:
        with open(tmp_path, "wb") as fh:
            fh.write(data_bytes)
        os.replace(tmp_path, target_path)
    except OSError as exc:
        try:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
        except OSError:
            pass
        return {"ok": False, "error": f"写入偏移文件失败：{exc}"}

    return {
        "ok": True,
        "file": fname,
        "path": target_path,
        "version": _infer_version(fname, parsed),
        "keys_count": len(parsed),
        "sha256": actual_sha,
    }


def _read_macos_wechat_info(app_path: str = "/Applications/WeChat.app") -> dict:
    plist_path = os.path.join(app_path, "Contents", "Info.plist")
    if not os.path.isfile(plist_path):
        return {"installed": False, "version": "", "build": "", "path": app_path}
    try:
        with open(plist_path, "rb") as fh:
            info = plistlib.load(fh)
        return {
            "installed": True,
            "version": str(info.get("CFBundleShortVersionString") or "").strip(),
            "build": str(info.get("CFBundleVersion") or "").strip(),
            "path": app_path,
        }
    except (OSError, ValueError):
        return {"installed": True, "version": "", "build": "", "path": app_path}


def _find_matching_offset(configs: list[dict], version: str, build: str) -> str:
    valid_files = {c["file"]: c for c in configs if c.get("valid")}
    if build in KNOWN_BUILD_CONFIGS:
        preferred = KNOWN_BUILD_CONFIGS[build][1]
        if preferred in valid_files:
            return preferred
    if version:
        v_prefix = version.replace(".", "_")
        for fname in sorted(valid_files):
            if fname.startswith(v_prefix + "_") or fname == f"{v_prefix}.json":
                return fname
        for c in configs:
            if c.get("valid") and c.get("version") == version:
                return c["file"]
    return ""


def onboarding_steps(repo_root: str, cfg=None) -> list[dict]:
    """返回面向原生 App 与 Web GUI 的 3 步部署就绪清单。"""
    root = os.path.abspath(str(repo_root or DEFAULT_REPO_ROOT))
    cfg = cfg if isinstance(cfg, dict) else {}

    # Step 1: 微信版本与偏移库
    configs = local_configs(root)
    valid_configs = [c for c in configs if c.get("valid")]
    if sys.platform == "darwin":
        wx_info = _read_macos_wechat_info()
        matched = _find_matching_offset(configs, wx_info["version"], wx_info["build"])
        if wx_info["installed"] and matched:
            step1_ok = True
            step1_status = "ok"
            step1_detail = (
                f"检测到本机微信 {wx_info['version'] or '未知版本'}"
                f"（build {wx_info['build'] or '未知'}），已匹配偏移库 {matched}"
            )
            step1_action = ""
        elif wx_info["installed"]:
            step1_ok = False
            step1_status = "warn" if valid_configs else "pending"
            step1_detail = (
                f"检测到本机微信 {wx_info['version'] or '未知版本'}"
                f"（build {wx_info['build'] or '未知'}），本地 {len(valid_configs)} 份偏移库未直接匹配"
            )
            step1_action = "通过偏移订阅拉取匹配版本的 JSON，或安装已适配版本的微信"
        else:
            step1_ok = False
            step1_status = "pending"
            step1_detail = f"未找到 /Applications/WeChat.app（本地偏移库共 {len(valid_configs)} 份可用）"
            step1_action = "先安装官方微信桌面版到 /Applications/WeChat.app"
        step1_checks = {
            "platform": "darwin",
            "wechat_installed": wx_info["installed"],
            "wechat_version": wx_info["version"],
            "wechat_build": wx_info["build"],
            "matched_offset": matched,
            "local_offsets_valid": len(valid_configs),
        }
    else:
        step1_ok = len(valid_configs) > 0
        step1_status = "ok" if step1_ok else "pending"
        step1_detail = (
            f"非 macOS 环境，本地已就绪 {len(valid_configs)} 份有效偏移库"
            if step1_ok
            else "本地 onebot_release/wechat_version/ 尚无有效偏移库"
        )
        step1_action = "" if step1_ok else "同步或放入对应版本的偏移 JSON"
        step1_checks = {
            "platform": sys.platform,
            "local_offsets_valid": len(valid_configs),
        }

    # Step 2: 补丁副本与 OneBot
    patched_candidates = []
    custom_patched = str(cfg.get("patched_wechat_app") or "").strip()
    if custom_patched:
        patched_candidates.append(os.path.expanduser(custom_patched))
    patched_candidates.extend([
        os.path.expanduser("~/Applications/WeChat-421.app"),
        os.path.expanduser("~/Applications/WeChat-Bot.app"),
    ])
    patched_app = next((p for p in patched_candidates if os.path.isdir(p)), "")
    gadget_path = os.path.join(root, "vendor", "FridaGadget.dylib")
    onebot_path = os.path.join(root, "onebot_release", "onebot", "onebot")
    has_patched = bool(patched_app)
    has_gadget = os.path.isfile(gadget_path)
    has_onebot = os.path.isfile(onebot_path)
    step2_ok = has_patched and has_gadget and has_onebot
    missing2 = []
    if not has_patched:
        missing2.append("补丁版微信副本（~/Applications/WeChat-421.app 或 WeChat-Bot.app）")
    if not has_gadget:
        missing2.append("vendor/FridaGadget.dylib")
    if not has_onebot:
        missing2.append("onebot_release/onebot/onebot")
    step2_detail = (
        f"补丁副本（{os.path.basename(patched_app)}）、FridaGadget 与 OneBot 二进制均已就绪"
        if step2_ok
        else "缺少：" + "、".join(missing2)
    )

    # Step 3: 模型配置与在线运行
    has_api_key = bool(str(cfg.get("api_key") or "").strip())
    has_bot_wxid = bool(str(cfg.get("bot_wxid") or "").strip())
    step3_ok = has_api_key and has_bot_wxid
    missing3 = []
    if not has_api_key:
        missing3.append("模型 API Key（api_key）")
    if not has_bot_wxid:
        missing3.append("机器人微信 ID（bot_wxid）")
    step3_detail = (
        "模型 API Key 与机器人 bot_wxid 均已配置，可直接启动运行"
        if step3_ok
        else "尚未配置：" + "、".join(missing3)
    )

    return [
        {
            "step": 1,
            "id": "wechat_offsets",
            "title": "微信版本与偏移库",
            "ok": step1_ok,
            "status": step1_status,
            "detail": step1_detail,
            "action": step1_action,
            "checks": step1_checks,
        },
        {
            "step": 2,
            "id": "patched_onebot",
            "title": "补丁副本与 OneBot",
            "ok": step2_ok,
            "status": "ok" if step2_ok else "pending",
            "detail": step2_detail,
            "action": "" if step2_ok else "运行补丁脚本生成独立微信副本并确保 OneBot/FridaGadget 就位",
            "checks": {
                "patched_app": patched_app,
                "has_patched_app": has_patched,
                "has_frida_gadget": has_gadget,
                "has_onebot": has_onebot,
            },
        },
        {
            "step": 3,
            "id": "model_runtime",
            "title": "模型配置与在线运行",
            "ok": step3_ok,
            "status": "ok" if step3_ok else "pending",
            "detail": step3_detail,
            "action": "" if step3_ok else "在设置页填写 api_key 并完成微信登录后同步 bot_wxid",
            "checks": {
                "has_api_key": has_api_key,
                "has_bot_wxid": has_bot_wxid,
            },
        },
    ]
