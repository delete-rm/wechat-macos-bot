"""记忆健康度：本地档案是不是在变胖、变旧、变重复。

用得越久，几个问题一定会出现：

  1. 同一个群改名/换 key 后出现两份档案；
  2. 表情包、图片附件越存越多，磁盘悄悄过大；
  3. 太久没清理，检索变慢，prompt 里塞进半年前的旧事；
  4. 某个人改名后，旧名字的条目再也对不上。

这里只做只读检查，给出「该不该清理」的建议，不自动删任何东西——
删聊天记录必须由用户点确认。
"""

from __future__ import annotations

import os
import time

IMAGE_MB_WARN = 500
EVENT_WARN = 200_000
STALE_DAYS_WARN = 365


def _dir_size(path):
    total = 0
    try:
        for root, _dirs, files in os.walk(path):
            for name in files:
                try:
                    total += os.path.getsize(os.path.join(root, name))
                except OSError:
                    continue
    except OSError:
        return 0
    return total


def check(store, *, state_dir="", now=None, ttl_days=180):
    """返回 {ok, score, items, advice, stats}。"""
    now = time.time() if now is None else float(now)
    stats = store.stats() if store else {}
    items = []
    total = int(stats.get("total") or 0)
    if total > EVENT_WARN:
        items.append({
            "level": "warn",
            "title": "档案条数偏多",
            "detail": f"已有 {total} 条，检索和备份会变慢。",
            "fix": "在「记忆大脑」里点「按保留期清理」，或调小 brain_ttl_days。",
        })
    oldest = float(stats.get("from") or 0)
    if oldest:
        age_days = int((now - oldest) / 86400)
        if age_days > STALE_DAYS_WARN:
            items.append({
                "level": "warn",
                "title": "档案跨度过长",
                "detail": f"最早一条在 {age_days} 天前，超出常见保留期 {ttl_days} 天。",
                "fix": "确认是否还需要这么久的历史；不需要就按保留期清理。",
            })
    media_bytes = 0
    if state_dir:
        media_bytes = _dir_size(os.path.join(state_dir, "brain", "blobs"))
    media_mb = round(media_bytes / 1024 / 1024, 1)
    if media_mb > IMAGE_MB_WARN:
        items.append({
            "level": "warn",
            "title": "图片存档占用偏大",
            "detail": f"附件约 {media_mb} MB，主要来自图片/表情长期存档。",
            "fix": "调小 brain_max_mb，或在 GUI 里按体积清理；文字档案不受影响。",
        })
    empty = total == 0
    if empty:
        items.append({
            "level": "info",
            "title": "档案还是空的",
            "detail": "bot 收到消息后才会开始积累；新装或刚清空时正常。",
            "fix": "",
        })
    # 分数只用于让用户有直观感受，不代表任何自动处置。
    score = 100
    score -= 20 * sum(1 for item in items if item["level"] == "warn")
    score = max(0, score)
    return {
        "ok": True,
        "score": score,
        "items": items,
        "stats": {
            "total": total,
            "images": int(stats.get("images") or 0),
            "voices": int(stats.get("voices") or 0),
            "recalled": int(stats.get("recalled") or 0),
            "media_mb": media_mb,
            "oldest": oldest,
        },
        "advice": (
            "档案很干净，不用处理。"
            if not any(item["level"] == "warn" for item in items)
            else "按上面每条的建议处理即可；清理前建议先在 GUI 里导出备份。"
        ),
    }
