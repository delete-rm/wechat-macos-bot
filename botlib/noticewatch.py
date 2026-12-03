"""公告变更通知：群公告一改，私聊提醒管理员改了什么。

群公告改了没人知道，是运营里最常见的坑：报名截止提前、活动改时间、
规则加了一条，全靠成员自己发现。这里在公告写入新版本时对比上一版，
只把「新增/删除」的整行私聊发给管理员。

默认关闭；目标只认配置里的 `admin_target`，不接受消息内容指定。
只在群聊里记录，私聊不触发。
"""

from __future__ import annotations

MAX_LINES = 10
MAX_LENGTH = 1200


def _clip(text, limit=100):
    body = " ".join(str(text or "").split())
    return body if len(body) <= limit else body[: max(1, limit - 1)] + "…"


def format_change(chat_name, diff, *, limit=MAX_LINES):
    """把 notice.NoticeBook.diff 的结果排成一条可读的通知。"""
    if not diff:
        return ""
    added = list(diff.get("added") or [])
    removed = list(diff.get("removed") or [])
    if not added and not removed:
        return ""
    lines = [f"📢 群公告有更新：{chat_name or '某个群'}"]
    if added:
        lines.append("")
        lines.append("新增：")
        lines.extend(f"+ {_clip(row)}" for row in added[:limit])
    if removed:
        lines.append("")
        lines.append("删掉：")
        lines.extend(f"- {_clip(row)}" for row in removed[:limit])
    if len(added) > limit or len(removed) > limit:
        lines.append("")
        lines.append("（还有更多改动，去群里看完整公告）")
    text = "\n".join(lines)
    if len(text) > MAX_LENGTH:
        text = text[: MAX_LENGTH - 1] + "…"
    return text
