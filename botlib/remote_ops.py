"""随身 Mac 远程指挥台（Remote Ops）：有边界的只读查询 + 高危动作二次确认护栏。

定位：出门在外用手机微信（仅限管理员私聊）或 /control/remote 安全查询自己的 Mac 状态、
在白名单目录下搜文件、看脱敏日志；任何带副作用或传出本机文件的动作都必须走
「编号工单 #R1 → 5 分钟内同管理员回复『确认 R1』」的二次确认流程。

铁律（零妥协）：
  1. 默认关闭（remote_ops_enabled=False），必须管理员显式开启；
  2. 绝不支持任意 shell eval；
  3. 文件搜索与外发严格限制在白名单目录（remote_ops_roots）且 realpath 防穿越，
     永久拒绝 .ssh / .gnupg / .aws / Keychain / .env / bot_config.json / *.pem / *.key。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time

DEFAULT_TTL_SECONDS = 300
MAX_APPROVALS = 100
MAX_FILE_BYTES = 20 * 1024 * 1024

_FORBIDDEN_NAMES = {
    ".env", ".env.local", ".env.production",
    "bot_config.json", "id_rsa", "id_ed25519", "id_ecdsa",
    "known_hosts", "credentials", "netrc", ".netrc",
    "keychain", "login.keychain-db",
}
_FORBIDDEN_DIRS = {".ssh", ".gnupg", ".aws", ".kube", ".docker", "Keychains"}
_FORBIDDEN_EXTS = {".pem", ".key", ".p12", ".pfx", ".kdbx", ".keystore"}

_SECRET_SCRUB = [
    re.compile(r"sk-[A-Za-z0-9_-]{12,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{12,}"),
    re.compile(r"(?i)(api[_-]?key|token|password|secret)\s*[:=]\s*['\"]?[^\s'\",;]{6,}"),
]


def scrub_text(text: str) -> str:
    out = str(text or "")
    for pat in _SECRET_SCRUB:
        out = pat.sub("[REDACTED]", out)
    return out


def allowed_roots(cfg) -> list[str]:
    """解析允许远程搜索/读取的白名单目录（全部 realpath 规范化）。"""
    raw = (cfg or {}).get("remote_ops_roots")
    if not raw:
        candidates = [
            os.path.expanduser("~/Desktop"),
            os.path.expanduser("~/Documents"),
            os.path.expanduser("~/Downloads"),
        ]
    elif isinstance(raw, (list, tuple)):
        candidates = [os.path.expanduser(str(x).strip()) for x in raw if str(x).strip()]
    else:
        candidates = [
            os.path.expanduser(x.strip())
            for x in re.split(r"[,，;]+", str(raw))
            if x.strip()
        ]
    roots = []
    for path in candidates:
        real = os.path.realpath(os.path.abspath(path))
        if os.path.isdir(real) and real not in roots:
            roots.append(real)
    return roots


def is_safe_path(path: str, roots: list[str]) -> tuple[bool, str]:
    """校验路径是否严格落在白名单目录内且非敏感凭证文件。"""
    if not path or not roots:
        return False, "未配置允许访问的白名单目录"
    real = os.path.realpath(os.path.abspath(os.path.expanduser(str(path))))
    inside = False
    for root in roots:
        r_real = os.path.realpath(os.path.abspath(os.path.expanduser(str(root))))
        try:
            if os.path.commonpath([r_real, real]) == r_real:
                inside = True
                break
        except ValueError:
            continue
    if not inside:
        return False, "路径超出白名单目录范围"

    parts = set(real.split(os.sep))
    if parts & _FORBIDDEN_DIRS:
        return False, "拒绝访问系统凭证目录"
    base = os.path.basename(real)
    if base.lower() in _FORBIDDEN_NAMES:
        return False, f"拒绝访问敏感配置文件：{base}"
    _, ext = os.path.splitext(base.lower())
    if ext in _FORBIDDEN_EXTS:
        return False, f"拒绝访问密钥类文件：{ext}"
    return True, real


def find_files(cfg, keyword: str, *, limit: int = 10) -> list[dict]:
    """在白名单目录下按文件名关键字搜索（最多向下 4 层，跳过隐藏与敏感目录）。"""
    q = str(keyword or "").strip().lower()
    if not q:
        return []
    roots = allowed_roots(cfg)
    hits = []
    max_hits = max(1, min(int(limit or 10), 25))
    for root in roots:
        root_depth = root.count(os.sep)
        for cur, dirs, files in os.walk(root):
            depth = cur.count(os.sep) - root_depth
            dirs[:] = [
                d for d in dirs
                if not d.startswith(".")
                and d not in _FORBIDDEN_DIRS
                and d not in ("node_modules", ".venv", "__pycache__", ".git")
            ]
            if depth >= 4:
                dirs[:] = []
            for name in files:
                if name.startswith("."):
                    continue
                if q not in name.lower():
                    continue
                full = os.path.join(cur, name)
                ok, real = is_safe_path(full, roots)
                if not ok:
                    continue
                try:
                    st = os.stat(real)
                except OSError:
                    continue
                hits.append({
                    "name": name,
                    "path": real,
                    "size": int(st.st_size),
                    "mtime": float(st.st_mtime),
                })
                if len(hits) >= max_hits:
                    break
            if len(hits) >= max_hits:
                break
        if len(hits) >= max_hits:
            break
    hits.sort(key=lambda x: x["mtime"], reverse=True)
    return hits


def system_status(cfg) -> dict:
    """只读收集 Mac 磁盘、负载与工作区状态。"""
    state_dir = str((cfg or {}).get("state_dir") or ".")
    disk_path = state_dir if os.path.exists(state_dir) else "/"
    usage = shutil.disk_usage(disk_path)
    load = None
    if hasattr(os, "getloadavg"):
        try:
            load = [round(x, 2) for x in os.getloadavg()]
        except OSError:
            load = None
    return {
        "ok": True,
        "loadavg": load,
        "disk_free_gb": round(usage.free / (1024 ** 3), 2),
        "disk_total_gb": round(usage.total / (1024 ** 3), 2),
        "remote_ops_enabled": bool((cfg or {}).get("remote_ops_enabled", False)),
        "roots_count": len(allowed_roots(cfg)),
    }


def tail_bot_log(cfg, *, lines: int = 20) -> str:
    """读取脱敏后的 bot.log 末尾若干行。"""
    state_dir = str((cfg or {}).get("state_dir") or ".")
    candidates = [
        os.path.join(state_dir, "state", "bot.log"),
        os.path.join(state_dir, "bot.log"),
    ]
    log_file = next((p for p in candidates if os.path.isfile(p)), "")
    if not log_file:
        return "未找到 bot.log"
    n = max(1, min(int(lines or 20), 60))
    try:
        with open(log_file, encoding="utf-8", errors="ignore") as fh:
            tail = fh.readlines()[-n:]
    except OSError as exc:
        return f"读取日志失败：{exc}"
    return scrub_text("".join(tail).strip())


def git_summary(repo_dir: str) -> dict:
    """只读查看仓库当前分支、最近 3 条提交与脏文件数。"""
    if not repo_dir or not os.path.isdir(repo_dir):
        return {"ok": False, "error": "仓库目录不存在"}
    try:
        branch = subprocess.check_output(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=repo_dir, text=True, timeout=5, stderr=subprocess.DEVNULL,
        ).strip()
        log_out = subprocess.check_output(
            ["git", "log", "-3", "--oneline"],
            cwd=repo_dir, text=True, timeout=5, stderr=subprocess.DEVNULL,
        ).strip().splitlines()
        st_out = subprocess.check_output(
            ["git", "status", "-s"],
            cwd=repo_dir, text=True, timeout=5, stderr=subprocess.DEVNULL,
        ).strip().splitlines()
        return {"ok": True, "branch": branch, "commits": log_out, "dirty_count": len(st_out)}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


class ApprovalBook:
    """高危远程动作二次确认工单簿（<state_dir>/remote_approvals.json）。"""

    def __init__(self, path: str, clock=None):
        self.path = str(path)
        self._clock = clock or time.time
        self._lock = threading.RLock()

    def _load(self) -> dict:
        try:
            with open(self.path, encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict) and isinstance(data.get("items"), list):
                return data
        except (OSError, ValueError):
            pass
        return {"seq": 0, "items": []}

    def _save(self, data: dict) -> None:
        parent = os.path.dirname(self.path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    def _prune(self, data: dict, now: float) -> bool:
        changed = False
        for item in data.get("items") or []:
            if item.get("status") == "pending" and float(item.get("expires_at") or 0) < now:
                item["status"] = "expired"
                changed = True
        return changed

    def request(
        self,
        *,
        action: str,
        summary: str,
        params: dict,
        requester: str,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
    ) -> dict:
        now = float(self._clock())
        with self._lock:
            data = self._load()
            self._prune(data, now)
            seq = int(data.get("seq") or 0) + 1
            data["seq"] = seq
            ticket = {
                "id": f"R{seq}",
                "action": str(action or ""),
                "summary": str(summary or "")[:200],
                "params": dict(params or {}),
                "requester": str(requester or ""),
                "status": "pending",
                "created_at": now,
                "expires_at": now + max(30, int(ttl_seconds or DEFAULT_TTL_SECONDS)),
                "decided_at": 0.0,
                "result": "",
            }
            items = list(data.get("items") or [])
            items.append(ticket)
            if len(items) > MAX_APPROVALS:
                items = items[-MAX_APPROVALS:]
            data["items"] = items
            self._save(data)
            return dict(ticket)

    def list(self, *, status: str = "pending", limit: int = 20) -> list[dict]:
        now = float(self._clock())
        want = str(status or "pending").strip().lower()
        with self._lock:
            data = self._load()
            if self._prune(data, now):
                self._save(data)
            items = data.get("items") or []
            if want and want != "all":
                items = [x for x in items if str(x.get("status") or "").lower() == want]
            return [dict(x) for x in items[-max(1, int(limit or 20)):]][::-1]

    def confirm(self, ticket_id: str, *, actor: str, executor=None) -> dict:
        key = str(ticket_id or "").strip().upper()
        now = float(self._clock())
        with self._lock:
            data = self._load()
            self._prune(data, now)
            ticket = next((x for x in (data.get("items") or []) if str(x.get("id") or "").upper() == key), None)
            if ticket is None:
                return {"ok": False, "error": f"没有找到远程确认单 {key}"}
            if ticket.get("status") != "pending":
                return {"ok": False, "error": f"确认单 {key} 状态为 {ticket.get('status')}，无法执行"}
            req = str(ticket.get("requester") or "")
            if req and str(actor or "") and req != str(actor):
                return {"ok": False, "error": "仅发起该操作的管理员本人可以确认"}

            exec_result = {"ok": True, "detail": "confirmed"}
            if executor is not None:
                exec_result = executor(ticket)
                if not isinstance(exec_result, dict) or not exec_result.get("ok"):
                    return {
                        "ok": False,
                        "error": str((exec_result or {}).get("error") or "执行失败"),
                        "ticket": dict(ticket),
                    }

            ticket["status"] = "executed"
            ticket["decided_at"] = now
            ticket["result"] = str(exec_result.get("detail") or "ok")[:240]
            self._save(data)
            return {"ok": True, "ticket": dict(ticket), "result": exec_result}

    def cancel(self, ticket_id: str) -> dict:
        key = str(ticket_id or "").strip().upper()
        now = float(self._clock())
        with self._lock:
            data = self._load()
            self._prune(data, now)
            for item in data.get("items") or []:
                if str(item.get("id") or "").upper() == key:
                    if item.get("status") != "pending":
                        return {"ok": False, "error": f"确认单 {key} 已处于 {item.get('status')}"}
                    item["status"] = "cancelled"
                    item["decided_at"] = now
                    self._save(data)
                    return {"ok": True, "ticket": dict(item)}
            return {"ok": False, "error": f"没有找到远程确认单 {key}"}


def format_confirm_prompt(ticket: dict) -> str:
    tid = ticket.get("id") or "R?"
    return (
        f"[远程确认 #{tid}] 即将执行：{ticket.get('summary')}\n"
        f"请 5 分钟内回复「确认 {tid}」放行，或回复「取消 {tid}」中止。"
    )


_CMD_SYS = re.compile(r"^(?:mac ?状态|本机状态|电脑状态|磁盘状态)[?？]?$", re.I)
_CMD_LOG = re.compile(r"^(?:看日志|最新日志|bot ?日志)(?:\s+(\d+))?[?？]?$", re.I)
_CMD_FIND = re.compile(r"^(?:找文件|搜文件|查文件)\s+(.{1,60})$")
_CMD_SEND_FILE = re.compile(r"^(?:发文件给我|把文件发我|发送本机文件)\s+(.{1,120})$")
_CMD_CONFIRM = re.compile(r"^(?:确认|批准|放行)\s*(R\d+)$", re.I)
_CMD_CANCEL = re.compile(r"^(?:取消|拒绝|中止)\s*(R\d+)$", re.I)


def parse_admin_command(text: str) -> dict | None:
    body = str(text or "").strip()
    if not body or len(body) > 160:
        return None
    if _CMD_SYS.match(body):
        return {"action": "sys_status"}
    m = _CMD_LOG.match(body)
    if m:
        return {"action": "tail_log", "lines": int(m.group(1) or 15)}
    m = _CMD_FIND.match(body)
    if m:
        return {"action": "find_files", "keyword": m.group(1).strip()}
    m = _CMD_SEND_FILE.match(body)
    if m:
        return {"action": "request_send_file", "query": m.group(1).strip()}
    m = _CMD_CONFIRM.match(body)
    if m:
        return {"action": "confirm", "id": m.group(1).upper()}
    m = _CMD_CANCEL.match(body)
    if m:
        return {"action": "cancel", "id": m.group(1).upper()}
    return None
