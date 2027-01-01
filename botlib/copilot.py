"""影子副驾（Shadow Copilot）：从「盲目自动代回」升维成「起草 → 审批 → 发送」。

很多场景（重要客户群、熟人群、主号高频会话）用户不敢让 AI 全自动发言，
但又希望 AI 承担 90% 的翻记录、查资料和拟草稿成本。

工作流：
  1. 当某个会话命中 copilot_mode（all / groups / list）时，bot 正常完成
     语义记忆检索、工具调用与草稿生成，但不直接发到目标会话；
  2. 将草稿与多语气备选（默认 / 更简短 / 更礼貌）写入 <state_dir>/copilot_drafts.json；
  3. 可选通过 admin_target 给管理员发一条悄悄话预览；
  4. 管理员在微信回复「发送 D1」「发送 D1 2」「忽略 D1」，或在原生 App / Web 控制台
     通过 POST /control/copilot 一键批准、微调发送或驳回。
"""

from __future__ import annotations

import json
import os
import re
import threading
import time

MAX_DRAFTS = 200
DEFAULT_TTL_SECONDS = 24 * 3600


def parse_chat_set(raw) -> set[str]:
    if not raw:
        return set()
    if isinstance(raw, (list, tuple, set)):
        items = raw
    else:
        items = re.split(r"[,，;\s]+", str(raw))
    return {str(x).strip() for x in items if str(x).strip()}


def should_intercept(cfg, *, window_key="", target="", chat_type="private") -> bool:
    """判断本轮回复是否应进入影子副驾草稿箱，而非直接发出。"""
    mode = str((cfg or {}).get("copilot_mode") or "off").strip().lower()
    if mode in ("", "off", "false", "0", "none"):
        return False
    # 管理员自己的私聊控制会话绝不能被影子副驾拦住，否则审批指令自己卡死。
    admin = str((cfg or {}).get("admin_target") or "").strip()
    admin_bare = admin.split(":", 1)[1].strip() if admin.startswith(("user:", "group:")) else admin
    target_bare = str(target or "").strip()
    if chat_type == "private" and admin_bare and target_bare == admin_bare:
        return False
    if mode == "all":
        return True
    if mode == "groups":
        return chat_type == "group"
    if mode == "private":
        return chat_type == "private"
    if mode == "list":
        allowed = parse_chat_set((cfg or {}).get("copilot_chats"))
        return bool(allowed and (window_key in allowed or target_bare in allowed))
    return False


def build_variants(reply_text: str) -> list[dict]:
    """零额外延迟生成 3 个实用语气草稿：标准 / 更简短 / 更礼貌。"""
    base = str(reply_text or "").strip()
    if not base:
        return []
    variants = [{"tone": "标准", "text": base}]

    # 精简版：取第一句或前 60 字，适合群里快速回应
    sentences = [s.strip() for s in re.split(r"(?<=[。！？!?])\s*|\n+", base) if s.strip()]
    concise = sentences[0] if sentences else base
    if len(concise) > 72:
        concise = concise[:70].rstrip("，,、；;") + "。"
    if concise and concise != base:
        variants.append({"tone": "简短", "text": concise})

    # 礼貌/缓冲版：适合客户或不太熟的群
    polite = base
    if not re.match(r"^(好的|收到|明白|辛苦|感谢|不好意思)", polite):
        polite = f"收到，{polite}"
    if not polite.endswith(("～", "！", "!", "。", "？", "?", "🙏")):
        polite += "～"
    if polite != base and all(v["text"] != polite for v in variants):
        variants.append({"tone": "礼貌", "text": polite})

    return variants


class CopilotBook:
    """持久化草稿箱，线程安全，原子落盘。"""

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

    def _prune_expired(self, data: dict, now: float) -> bool:
        changed = False
        for item in data.get("items") or []:
            if item.get("status") == "pending" and float(item.get("expires_at") or 0) < now:
                item["status"] = "expired"
                changed = True
        return changed

    def create(
        self,
        *,
        window_key: str,
        target: str,
        chat_type: str,
        chat_name: str,
        reply_text: str,
        trigger_text: str = "",
        at_list: list[str] | None = None,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
    ) -> dict:
        now = float(self._clock())
        with self._lock:
            data = self._load()
            self._prune_expired(data, now)
            seq = int(data.get("seq") or 0) + 1
            data["seq"] = seq
            draft_id = f"D{seq}"
            variants = build_variants(reply_text)
            entry = {
                "id": draft_id,
                "status": "pending",
                "window_key": str(window_key or ""),
                "target": str(target or ""),
                "chat_type": str(chat_type or "private"),
                "chat_name": str(chat_name or target or ""),
                "trigger_text": str(trigger_text or "")[:180],
                "at_list": list(at_list or []),
                "variants": variants,
                "chosen_text": "",
                "created_at": now,
                "expires_at": now + max(60, int(ttl_seconds or DEFAULT_TTL_SECONDS)),
                "decided_at": 0.0,
            }
            items = list(data.get("items") or [])
            items.append(entry)
            if len(items) > MAX_DRAFTS:
                items = items[-MAX_DRAFTS:]
            data["items"] = items
            self._save(data)
            return entry

    def get(self, draft_id: str) -> dict | None:
        key = str(draft_id or "").strip().upper()
        if not key:
            return None
        now = float(self._clock())
        with self._lock:
            data = self._load()
            if self._prune_expired(data, now):
                self._save(data)
            for item in data.get("items") or []:
                if str(item.get("id") or "").upper() == key:
                    return dict(item)
        return None

    def list(self, *, status: str = "pending", limit: int = 30) -> list[dict]:
        now = float(self._clock())
        want = str(status or "pending").strip().lower()
        with self._lock:
            data = self._load()
            if self._prune_expired(data, now):
                self._save(data)
            items = data.get("items") or []
            if want and want != "all":
                items = [x for x in items if str(x.get("status") or "").lower() == want]
            return [dict(x) for x in items[-max(1, int(limit or 30)):]][::-1]

    def approve(
        self,
        draft_id: str,
        *,
        variant_index: int = 0,
        custom_text: str = "",
        send_fn=None,
    ) -> dict:
        """批准草稿并调用 send_fn(target, text, at_list=..., chat_type=...) 发送。"""
        key = str(draft_id or "").strip().upper()
        now = float(self._clock())
        with self._lock:
            data = self._load()
            self._prune_expired(data, now)
            target_item = None
            for item in data.get("items") or []:
                if str(item.get("id") or "").upper() == key:
                    target_item = item
                    break
            if target_item is None:
                return {"ok": False, "error": f"没有找到草稿 {key}"}
            if target_item.get("status") != "pending":
                return {"ok": False, "error": f"草稿 {key} 当前状态为 {target_item.get('status')}，无法重复发送"}

            variants = target_item.get("variants") or []
            text = str(custom_text or "").strip()
            if not text:
                idx = max(0, min(int(variant_index or 0), len(variants) - 1)) if variants else 0
                text = str((variants[idx] if variants else {}).get("text") or "").strip()
            if not text:
                return {"ok": False, "error": "草稿内容为空"}

            outcome_dict = {"ok": True, "state": "dry-run", "detail": ""}
            if send_fn is not None:
                outcome = send_fn(
                    target_item["target"],
                    text,
                    at_list=target_item.get("at_list") or [],
                    chat_type=target_item.get("chat_type") or "private",
                )
                if hasattr(outcome, "as_dict"):
                    outcome_dict = outcome.as_dict()
                elif isinstance(outcome, dict):
                    outcome_dict = outcome
                if not outcome_dict.get("ok"):
                    return {
                        "ok": False,
                        "error": f"发送失败：{outcome_dict.get('detail') or outcome_dict.get('state')}",
                        "outcome": outcome_dict,
                    }

            target_item["status"] = "approved"
            target_item["chosen_text"] = text
            target_item["decided_at"] = now
            self._save(data)
            return {"ok": True, "draft": dict(target_item), "outcome": outcome_dict}

    def reject(self, draft_id: str) -> dict:
        key = str(draft_id or "").strip().upper()
        now = float(self._clock())
        with self._lock:
            data = self._load()
            self._prune_expired(data, now)
            for item in data.get("items") or []:
                if str(item.get("id") or "").upper() == key:
                    if item.get("status") != "pending":
                        return {"ok": False, "error": f"草稿 {key} 已处理（{item.get('status')}）"}
                    item["status"] = "rejected"
                    item["decided_at"] = now
                    self._save(data)
                    return {"ok": True, "draft": dict(item)}
            return {"ok": False, "error": f"没有找到草稿 {key}"}


def format_admin_preview(draft: dict) -> str:
    """给管理员的影子副驾悄悄话预览。"""
    did = draft.get("id") or "D?"
    chat = draft.get("chat_name") or draft.get("target") or "未知会话"
    trigger = str(draft.get("trigger_text") or "").strip()
    lines = [f"[影子副驾 #{did}] {chat}"]
    if trigger:
        lines.append(f"来信：{trigger[:80]}")
    for idx, v in enumerate(draft.get("variants") or [], start=1):
        lines.append(f"{idx}) [{v.get('tone', '备选')}] {str(v.get('text') or '')[:120]}")
    lines.append(f"回复「发送 {did}」/「发送 {did} 2」/「忽略 {did}」")
    return "\n".join(lines)


_CMD_APPROVE = re.compile(
    r"^(?:发送|发|批准|通过)\s*(D\d+)(?:\s+(\d+)|\s+(?:改成|改为|修改为)\s*(.+))?$",
    re.I,
)
_CMD_REJECT = re.compile(r"^(?:忽略|取消|驳回|跳过|删掉)\s*(D\d+)$", re.I)
_CMD_LIST = re.compile(r"^(?:草稿|待审批|待发送草稿|影子副驾)[?？]?$")


def parse_admin_command(text: str) -> dict | None:
    """解析管理员微信内的影子副驾审批指令。"""
    body = str(text or "").strip()
    if not body or len(body) > 300:
        return None
    if _CMD_LIST.match(body):
        return {"action": "list"}
    m = _CMD_REJECT.match(body)
    if m:
        return {"action": "reject", "id": m.group(1).upper()}
    m = _CMD_APPROVE.match(body)
    if m:
        did = m.group(1).upper()
        idx_str = m.group(2)
        custom = (m.group(3) or "").strip()
        variant_index = max(0, int(idx_str) - 1) if idx_str else 0
        return {
            "action": "approve",
            "id": did,
            "variant_index": variant_index,
            "custom_text": custom,
        }
    return None
