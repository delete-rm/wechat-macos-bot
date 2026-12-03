"""主动通知：撤回告警和每日摘要共用一条「悄悄告诉管理员」的通道。

两个刻意的约束：

1. 目标只来自配置（`admin_target` / `digest_targets`），浏览器和模型都不能
   指定。否则一次提示注入就能把聊天内容转发到外部账号。
2. 通知本身不进对话窗口、不触发回复，也不写回别人的会话。它只是给你看的
   一张便条，不该改变群里的聊天状态。

发送失败一律吞掉并返回 False：通知是锦上添花，不能因为网关没起来就让
撤回处理或摘要任务抛异常。
"""

from __future__ import annotations

import os
import re
import time

# 通知正文压成一行：微信里多行通知在小窗里会被折叠，关键信息反而看不到。
_SPACE = re.compile(r"\s+")


def one_line(text, limit=180):
    body = _SPACE.sub(" ", str(text or "")).strip()
    return body[:limit] + ("…" if len(body) > limit else "")


def target_of(raw):
    """把 'group:xxx' / 'user:xxx' / 'xxx' 归一成 (target, is_group)。"""
    value = str(raw or "").strip()
    if not value:
        return "", False
    if value.startswith("group:"):
        return value.split(":", 1)[1].strip(), True
    if value.startswith("user:"):
        return value.split(":", 1)[1].strip(), False
    return value, value.endswith("@chatroom")


def send(cfg, transport, target, text, log=None):
    """发一条纯文本通知。返回是否确认发出。"""
    to, is_group = target_of(target)
    body = str(text or "").strip()
    if not to or not body:
        return False
    try:
        outcome = transport.send(
            to,
            body,
            confirm_seconds=min(4.0, float(cfg.get("echo_confirm_seconds") or 0)),
        )
    except Exception as error:
        if log:
            log("[notify] 发送失败:", str(error)[:100])
        return False
    if not outcome.ok and log:
        log(f"[notify] 未送达（{outcome.state}）：{str(outcome.detail)[:80]}")
    return bool(outcome.ok)


def recall_alert(cfg, transport, *, revoker, chat_name, text, has_image=False, log=None):
    """有人撤回时，立刻私聊告诉你撤了什么。"""
    if not cfg.get("recall_alert"):
        return False
    target = str(cfg.get("recall_alert_target") or cfg.get("admin_target") or "").strip()
    if not target:
        return False
    stamp = time.strftime("%H:%M")
    line = f"[撤回] {stamp} {chat_name or '某个会话'} · {revoker or '某人'}：{one_line(text, 120)}"
    if has_image:
        line += "（原图已存，界面「记忆大脑」可看/重发）"
    return send(cfg, transport, target, line, log=log)


def watch_alert(cfg, transport, *, chat_name, sender, text, terms, log=None):
    """关键词订阅命中：悄悄告诉管理员，群里不留痕。

    目标只认 `watch_target` / `admin_target`，规则本身不能指定收件人。
    一条通知只压成一行：微信小窗里多行会被折叠，反而看不到重点。
    """
    if not cfg.get("watch_enabled"):
        return False
    target = str(cfg.get("watch_target") or cfg.get("admin_target") or "").strip()
    if not target:
        return False
    words = "、".join(str(term) for term in (terms or [])[:4])
    line = (
        f"[订阅] {time.strftime('%H:%M')} {chat_name or '某个会话'} · "
        f"{sender or '某人'}：{one_line(text, 120)}"
    )
    if words:
        line += f"（命中：{words}）"
    return send(cfg, transport, target, line, log=log)


def digest(cfg, transport, target, text, log=None, dry_run=False):
    """发送每日摘要。dry_run 只组装不发送，供界面预览。"""
    if dry_run:
        return {"ok": True, "dry_run": True, "target": target, "text": text}
    ok = send(cfg, transport, target, text, log=log)
    return {"ok": ok, "target": target, "text": text}


def target_list(raw):
    """解析逗号/换行分隔的多个目标；非法项单独返回，界面要能提示。"""
    if isinstance(raw, (list, tuple)):
        items = [str(item or "") for item in raw]
    else:
        items = str(raw or "").replace("\n", ",").split(",")
    good, bad = [], []
    for item in items:
        value = item.strip()
        if not value:
            continue
        to, is_group = target_of(value)
        if not to or " " in to:
            bad.append(value)
        elif (to, is_group) not in good:
            good.append((to, is_group))
    return good, bad
