"""微信事件 → DSH 后台任务自动唤醒桥（Event-Driven Trigger Router）。

当微信里收到命中规则的重要事件（VIP 发消息、命中关键词、或发来文件）时，
按共享协议原子写入 `<state_dir>/.wechatbot-tasks/tasks.json`，由
`dsh-onebot-control` 的 `TaskService` 自动认领并在独立 DSH 会话中执行
深度研读、查记忆图谱、拟本人语感回复草稿，并汇报给管理员。

安全边界：
- 默认关闭（`dsh_trigger_enabled=False`），需显式开启并配规则才生效；
- 内置按会话冷却（默认 180 秒）与队列上限保护，防止刷屏打爆 DSH；
- 明确要求被唤醒的 DSH 会话只分析、拟草稿、通知管理员，不得未经批准向第三方擅自发消息。
"""

from __future__ import annotations

import json
import os
import secrets
import threading
import time

MAX_TASKS = 500
LOCK_STALE_SECONDS = 15.0
LOCK_WAIT_SECONDS = 4.0

_COOLDOWN_LOCK = threading.Lock()
_LAST_FIRED: dict[str, float] = {}


def _clean_list(value) -> list[str]:
    if isinstance(value, str):
        parts = [p.strip() for p in value.replace("，", ",").split(",")]
        return [p for p in parts if p]
    if isinstance(value, list):
        return [str(x).strip() for x in value if str(x).strip()]
    return []


def task_root(state_dir: str) -> str:
    return os.path.join(os.path.abspath(state_dir or "."), ".wechatbot-tasks")


def _acquire_lock(lock_path: str) -> bool:
    os.makedirs(os.path.dirname(lock_path), mode=0o700, exist_ok=True)
    deadline = time.time() + LOCK_WAIT_SECONDS
    while True:
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            try:
                os.write(
                    fd,
                    json.dumps({"pid": os.getpid(), "at": int(time.time() * 1000)}).encode("utf-8"),
                )
            finally:
                os.close(fd)
            return True
        except FileExistsError:
            try:
                age = time.time() - os.path.getmtime(lock_path)
                if age > LOCK_STALE_SECONDS:
                    os.unlink(lock_path)
                    continue
            except OSError:
                continue
            if time.time() >= deadline:
                return False
            time.sleep(0.04)


def _release_lock(lock_path: str) -> None:
    try:
        os.unlink(lock_path)
    except OSError:
        pass


def _new_id(existing: set[str]) -> str:
    for _ in range(20):
        cand = secrets.token_hex(4)
        if cand not in existing:
            return cand
    return secrets.token_hex(4)


def matches_trigger(cfg: dict, message: dict) -> tuple[bool, str]:
    """判断一条入站微信消息是否命中 DSH 自动唤醒规则，返回 (命中?, 原因)。"""
    if not cfg.get("dsh_trigger_enabled", False):
        return False, ""
    text = str(message.get("text") or "").strip()
    if not text:
        return False, ""

    chat_type = str(message.get("chat_type") or "private")
    group_id = str(message.get("group_id") or "").strip()
    user_id = str(message.get("user_id") or "").strip()
    chat_key = f"group:{group_id}" if chat_type == "group" and group_id else f"user:{user_id}"
    sender_name = str(message.get("sender_name") or message.get("nickname") or "").strip()
    group_name = str(message.get("group_name") or "").strip()

    # 1. VIP 匹配（支持 wxid、chat_key、群号、昵称或群名子串）
    vips = _clean_list(cfg.get("dsh_trigger_vips"))
    haystacks = [h.lower() for h in (user_id, group_id, chat_key, sender_name, group_name) if h]
    for vip in vips:
        needle = vip.lower()
        if any(needle in h for h in haystacks):
            return True, f"VIP 命中（{vip}）"

    # 2. 文件触发
    if cfg.get("dsh_trigger_on_file", True):
        has_file = bool(message.get("files")) or "[文件" in text or "[文档" in text
        if has_file:
            return True, "收到文件/文档"

    # 3. 关键词触发
    keywords = _clean_list(cfg.get("dsh_trigger_keywords"))
    lowered = text.lower()
    for kw in keywords:
        if kw.lower() in lowered:
            return True, f"关键词命中（{kw}）"

    return False, ""


def enqueue_trigger_task(
    state_dir: str,
    *,
    title: str,
    instructions: str,
    chat_key: str = "",
    sender: str = "",
    reason: str = "",
    notify_admin: bool = True,
) -> dict:
    """按与 dsh-onebot-control/tasks.js 完全兼容的 JSON 协议原子入队。"""
    root = task_root(state_dir)
    os.makedirs(root, mode=0o700, exist_ok=True)
    queue_path = os.path.join(root, "tasks.json")
    lock_path = os.path.join(root, "tasks.lock")
    if not _acquire_lock(lock_path):
        raise RuntimeError("任务队列锁超时，稍后重试")
    try:
        rows = []
        if os.path.isfile(queue_path):
            try:
                with open(queue_path, encoding="utf-8") as fh:
                    raw = json.load(fh)
                if isinstance(raw, dict) and isinstance(raw.get("items"), list):
                    rows = raw["items"]
                elif isinstance(raw, list):
                    rows = raw
            except (OSError, ValueError):
                rows = []
        existing = {str(r.get("id") or "") for r in rows if isinstance(r, dict)}
        now_ms = int(time.time() * 1000)
        clean_title = " ".join(str(title or "微信触发任务").splitlines()).strip()[:80] or "微信触发任务"
        clean_body = str(instructions or "").strip()[:24000]
        row = {
            "id": _new_id(existing),
            "title": clean_title,
            "instructions": clean_body,
            "state": "queued",
            "owner": {"kind": "trigger", "sessionId": "wechat-trigger"},
            "trigger": {
                "chatKey": str(chat_key or "")[:128],
                "sender": str(sender or "")[:80],
                "reason": str(reason or "")[:120],
                "notifyAdmin": bool(notify_admin),
            },
            "createdAt": now_ms,
            "updatedAt": now_ms,
            "startedAt": 0,
            "finishedAt": 0,
            "sessionId": "",
            "requestId": "",
            "afterSeq": -1,
            "result": "",
            "error": "",
            "logs": [],
            "artifacts": [],
            "cancelRequested": False,
            "notifiedAt": 0,
            "runnerPid": 0,
            "leaseUntil": 0,
        }
        rows.append(row)
        trimmed = rows[-MAX_TASKS:]
        tmp_path = f"{queue_path}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
        try:
            with open(tmp_path, "w", encoding="utf-8") as fh:
                json.dump({"version": 1, "items": trimmed}, fh, ensure_ascii=False, indent=1)
            os.chmod(tmp_path, 0o600)
            os.replace(tmp_path, queue_path)
        finally:
            if os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
        return row
    finally:
        _release_lock(lock_path)


def evaluate_and_enqueue(
    cfg: dict,
    state_dir: str,
    message: dict,
    *,
    now: float | None = None,
) -> dict | None:
    """检查入站消息；命中规则且不在冷却期内时入队唤醒 DSH。"""
    matched, reason = matches_trigger(cfg, message)
    if not matched:
        return None

    chat_type = str(message.get("chat_type") or "private")
    group_id = str(message.get("group_id") or "").strip()
    user_id = str(message.get("user_id") or "").strip()
    chat_key = f"group:{group_id}" if chat_type == "group" and group_id else f"user:{user_id}"
    sender = str(message.get("sender_name") or message.get("nickname") or user_id or "对方").strip()
    chat_name = str(message.get("group_name") or sender or chat_key).strip()
    text = str(message.get("text") or "").strip()

    try:
        cooldown = max(30, int(cfg.get("dsh_trigger_cooldown_seconds") or 180))
    except (TypeError, ValueError):
        cooldown = 180
    ts = float(now if now is not None else time.time())
    with _COOLDOWN_LOCK:
        last = _LAST_FIRED.get(chat_key, 0.0)
        if ts - last < cooldown:
            return None
        _LAST_FIRED[chat_key] = ts

    auto_draft = bool(cfg.get("dsh_trigger_auto_draft", True))
    title = f"微信触发：{chat_name[:28]}（{reason[:24]}）"[:80]
    steps = [
        f"触发原因：{reason}",
        f"会话：{chat_name}（chat_key={chat_key}）",
        f"发送人：{sender}",
        f"最新消息：{text[:400]}",
        "",
        "请按以下步骤处理：",
        f"1. 调用 wechat_read(chat={chat_key!r}, limit=20) 查看上下文，必要时调用 wechat_crm 查询发送人背景与未完承诺。",
        "2. 给出 2-4 句简明研判（对方核心诉求 + 是否紧急 + 建议动作）。",
    ]
    if auto_draft:
        steps.append(
            f"3. 调用 wechat_draft_as_me(chat={chat_key!r}, tone='self') 按主人本人语感拟出候选回复，放入结果摘要。"
        )
    steps.append(
        "4. 严禁未经主人确认直接调用 wechat_send 给第三方发消息；完成后用 wechat_notify_admin 向管理员汇报一句话结论。"
    )

    return enqueue_trigger_task(
        state_dir,
        title=title,
        instructions="\n".join(steps),
        chat_key=chat_key,
        sender=sender,
        reason=reason,
        notify_admin=True,
    )


def trigger_status(cfg: dict, state_dir: str) -> dict:
    """返回触发器配置摘要与最近触发队列计数（不含敏感内容）。"""
    root = task_root(state_dir)
    queue_path = os.path.join(root, "tasks.json")
    recent = []
    if os.path.isfile(queue_path):
        try:
            with open(queue_path, encoding="utf-8") as fh:
                raw = json.load(fh)
            items = raw.get("items") if isinstance(raw, dict) else raw
            if isinstance(items, list):
                for row in items:
                    if isinstance(row, dict) and (row.get("owner") or {}).get("kind") == "trigger":
                        recent.append({
                            "id": row.get("id") or "",
                            "title": row.get("title") or "",
                            "state": row.get("state") or "",
                            "createdAt": row.get("createdAt") or 0,
                        })
        except (OSError, ValueError):
            pass
    return {
        "enabled": bool(cfg.get("dsh_trigger_enabled", False)),
        "vips": _clean_list(cfg.get("dsh_trigger_vips")),
        "keywords": _clean_list(cfg.get("dsh_trigger_keywords")),
        "on_file": bool(cfg.get("dsh_trigger_on_file", True)),
        "cooldown_seconds": int(cfg.get("dsh_trigger_cooldown_seconds") or 180),
        "auto_draft": bool(cfg.get("dsh_trigger_auto_draft", True)),
        "recent": recent[-10:],
        "count": len(recent),
    }


def reset_cooldowns() -> None:
    """供测试清理冷却缓存。"""
    with _COOLDOWN_LOCK:
        _LAST_FIRED.clear()
