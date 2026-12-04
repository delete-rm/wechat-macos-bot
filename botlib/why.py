"""「为什么没回」：把 skip 原因翻成人话，并做归类统计。

bot 不回复有十几种原因：没开私聊、群不在白名单、只回 @、冷却、每分钟上限、
夜间静默、全局静音、刚说过话、模型失败……日志里是一行行 `[skip] ...`，
用户通常只会觉得「它坏了」。

这里只做纯文本解析，不读数据库：

  - 从日志里抽出最近的 skip 行；
  - 归类成「配置」「限流」「静默」「故障」四类；
  - 给出每类最多的原因和一条修复建议。
"""

from __future__ import annotations

import re
import time

SKIP = re.compile(
    r"^\d{2}:\d{2}:\d{2} \[skip\]\s*(.*)$|"
    r"^\d{2}:\d{2}:\d{2} \[mute\]\s*(.*)$|"
    r"^\d{2}:\d{2}:\d{2} \[ai\] 失败:\s*(.*)$|"
    r"^\d{2}:\d{2}:\d{2} \[guard\] (?:出站拦截|高危请求)[:：]\s*(.*)$"
)

CATEGORIES = (
    ("config", "配置关卡", re.compile(
        r"私聊未开启|群不在白名单|只回 @|主动接话已关闭|抽样未命中"
    )),
    ("rate", "限流", re.compile(r"冷却中|每分钟|刚说过话")),
    ("quiet", "静默", re.compile(r"夜间静默|静音中")),
    ("runtime", "运行故障", re.compile(
        r"失败|超时|error|exception|接口\s*\d{3}|\b\d{3}\b", re.I
    )),
    ("safety", "安全拦截", re.compile(r"复述系统提示|高危|拦截|泄露")),
)

FIXES = {
    "私聊未开启": "设置里打开「回复私聊」。",
    "群不在白名单": "把群 id 加进 group_whitelist，或清空白名单。",
    "只回 @": "当前是「只回 @」模式；要让它主动接话，关掉 reply_group_when_at。",
    "主动接话已关闭": "把 group_proactive_probability 调到大于 0。",
    "抽样未命中": "proactive 概率太低；想稳定接话就调到 1。",
    "冷却中": "冷却时间按群/人计算，属正常保护；被 @ 不受影响。",
    "每分钟": "达到每分钟发送上限，稍等即可。",
    "刚说过话": "2 秒内的连发消息会被压掉，避免抢话。",
    "夜间静默": "quiet_hours 生效中；被 @ 和私聊仍会回。",
    "静音中": "在 GUI「运行控制」或管理员私聊说「恢复」即可解除。",
    "复述系统提示": "模型试图复述设定，已被出站质检丢弃；这条不回复是预期行为。",
}


def _category(reason):
    for key, label, pattern in CATEGORIES:
        if pattern.search(reason):
            return key, label
    return "other", "其他"


def _fix(reason):
    for token, advice in FIXES.items():
        if token in reason:
            return advice
    return ""


def parse(log_text, limit=200):
    """从日志文本里抽 skip 记录，返回最近 limit 条（新的在后）。"""
    rows = []
    for line in str(log_text or "").splitlines():
        match = SKIP.search(line)
        if not match:
            continue
        reason = next((part for part in match.groups() if part), "").strip()
        if not reason:
            continue
        key, label = _category(reason)
        rows.append({
            "time": line[:8],
            "reason": reason[:120],
            "category": key,
            "label": label,
            "fix": _fix(reason),
        })
    return rows[-max(1, int(limit or 200)):]


def summarize(rows):
    """按类别计数，给出每类最常见的具体原因。"""
    groups = {}
    for row in rows or []:
        entry = groups.setdefault(row["category"], {
            "category": row["category"],
            "label": row["label"],
            "count": 0,
            "reasons": {},
            "fix": "",
        })
        entry["count"] += 1
        entry["reasons"][row["reason"]] = entry["reasons"].get(row["reason"], 0) + 1
        if not entry["fix"] and row.get("fix"):
            entry["fix"] = row["fix"]
    result = []
    for entry in groups.values():
        top = sorted(entry["reasons"].items(), key=lambda kv: kv[1], reverse=True)[:3]
        result.append({
            "category": entry["category"],
            "label": entry["label"],
            "count": entry["count"],
            "top": [{"reason": reason, "count": count} for reason, count in top],
            "fix": entry["fix"],
        })
    result.sort(key=lambda item: item["count"], reverse=True)
    return result


def render(summary, total):
    if not summary:
        return "最近没有跳过记录：要么没收到消息，要么每条都回了。"
    lines = [f"最近跳过 {total} 次，原因分布："]
    for item in summary[:4]:
        lines.append(f"- {item['label']}：{item['count']} 次")
        if item["top"]:
            lines.append("  最常见：" + item["top"][0]["reason"])
        if item["fix"]:
            lines.append("  处理：" + item["fix"])
    return "\n".join(lines)
