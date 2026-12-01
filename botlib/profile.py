"""了解一个人：从聊天里学「他现在处于什么状况、在意什么」。

这一版刻意**不统计说话方式**。句子长短、emoji 多少、打不打句号、连不连发——
那些是模仿，不是学习。把它抄进提示词，模型只会学到他的腔调，
不会更懂他；而且统计一旦出错，模仿会变成滑稽的复制（"他爱用短句"被读成
"你要像他一样说话"）。

真正值得学的是内容层面的东西：

  关注点    反复出现的主题，以及最近在升温还是降温
  挂着的事  跨越多天仍在提、迟迟没有结果的事
  状态      哪个时段出现时情绪最低
  忌讳      明确说过不喜欢的东西
  身边的人  常提到的角色（猫、室友、组长）

和 MEMORY.md 的分工：
  MEMORY.md  这段时间聊了什么（窗口摘要，流水账）
  profile    关于这个人的长期了解（在意什么、挂着什么、什么时候需要人陪）

两者都是推测，都不能当事实讲。区别是 profile 更像"你懂他"，
所以输出块里必须写清楚：用来理解，不是用来表演。

存储：
  events.jsonl  每条消息一行（时间、话题标签、偏好命中、角色提及、前 80 字）
  profile.json  派生结论，按**人**分组，可直接手改

为什么按人而不是按会话：群里两个人聊的是各自的事。按会话聚合会把
"Neo 常提工作" 和 "阿明常提考试" 搅成一份，再分别喂给两个人——
等于跟阿明说她最近老加班。所以群消息按发送者 wxid 归到 `user:<wxid>`，
私聊本来就等于一个人，直接用会话 key。
"""

from __future__ import annotations

import json
import os
import re
import threading
import time

from .timeutil import to_seconds

# 话题词表：中文没有分词库，靠关键词做粗匹配。
# 只用来回答"他在关心什么"，判错一条不影响主流程，宁可粗一点。
TOPICS = {
    "考试": ("考", "证", "复习", "刷题", "期末", "期中", "复试", "面试", "答辩", "成绩", "分数", "挂科"),
    "工作": ("加班", "上班", "老板", "组长", "领导", "辞职", "离职", "跳槽", "实习", "项目", "客户", "甲方", "开会", "绩效", "同事"),
    "身体": ("生病", "感冒", "发烧", "头疼", "胃", "牙", "医院", "体检", "失眠", "睡不着", "姨妈", "疼"),
    "情绪": ("烦", "累", "难受", "崩溃", "焦虑", "压力", "想哭", "委屈", "抑郁", "emo"),
    "吃喝": ("吃", "饭", "奶茶", "咖啡", "火锅", "烧烤", "外卖", "饿", "减肥", "体重"),
    "宠物": ("猫", "狗", "宠物"),
    "感情": ("男朋友", "女朋友", "对象", "分手", "暗恋", "表白", "恋爱"),
    "游戏": ("游戏", "排位", "上分", "开黑"),
    "学业": ("作业", "论文", "小组", "社团", "值班", "课设", "选课", "图书馆"),
    "钱": ("工资", "花呗", "穷", "房租", "攒钱", "生活费"),
}

MOOD_WORDS = ("累", "烦", "难受", "崩溃", "焦虑", "压力", "想哭", "委屈", "失眠", "睡不着")

# 偏好命中：分成"不想要"和"想要"两类。
# 只保留标记后面那一小段，太长的不收——"我不喜欢这样"这种没有信息量。
NEG_MARKERS = ("我不喜欢", "我讨厌", "受不了", "最烦", "不想再", "别再", "讨厌")
POS_MARKERS = ("我喜欢", "爱吃", "最近在追", "最近迷上", "超爱")
EMPTY_TAIL = {"这样", "这个", "那个", "这种", "那种", "他", "她", "它", "别人", "了", "啊", "吧"}

# 常提到的角色。只收和生活有关、能帮助理解的，不收"老师""同学"这类太泛的。
ROLES = ("猫", "狗", "女朋友", "男朋友", "对象", "室友", "舍友", "老板", "组长", "导师", "我妈", "我爸", "家里")

_TAIL_SPLIT = re.compile(r"[。！？!?，,；;、\s]")
_TAIL_TRIM = "的了呢啊吧呀哦嘛哈"


def _period(hour):
    if 3 <= hour < 6:
        return "凌晨"
    if 6 <= hour < 12:
        return "上午"
    if 12 <= hour < 14:
        return "中午"
    if 14 <= hour < 19:
        return "下午"
    if 19 <= hour < 23:
        return "晚上"
    return "深夜"


def _topics_of(text):
    return [name for name, words in TOPICS.items() if any(w in text for w in words)]


def _day_of(ts):
    return time.strftime("%Y-%m-%d", time.localtime(ts))


def _tail_after(text, marker):
    index = text.find(marker)
    if index < 0:
        return ""
    tail = _TAIL_SPLIT.split(text[index + len(marker):], 1)[0]
    tail = tail.strip().strip(_TAIL_TRIM)
    if not 2 <= len(tail) <= 12 or tail in EMPTY_TAIL:
        return ""
    return tail


def _prefs_of(text):
    """从一句话里抽出「不想要 / 想要」的对象。抽不到就返回空。"""
    found = []
    for marker in NEG_MARKERS:
        tail = _tail_after(text, marker)
        if tail:
            found.append(("neg", tail))
            break
    for marker in POS_MARKERS:
        tail = _tail_after(text, marker)
        if tail:
            found.append(("pos", tail))
            break
    return found


def _roles_of(text):
    return [role for role in ROLES if role in text]


def person_key(chat_key, sender_id=""):
    """消息该记到谁头上。

    私聊：会话 key 就是这个人，直接复用（昵称改了也不会分裂）。
    群聊：按发送者 wxid 拆开。
    拿不到 wxid 时退回会话 key——宁可按群记，也别把记录丢了。
    """
    chat_key = str(chat_key or "")
    if chat_key.startswith("user:"):
        return chat_key
    sender_id = str(sender_id or "").strip()
    if sender_id.startswith("user:"):
        return sender_id
    if sender_id:
        return "user:" + sender_id
    return chat_key


class ProfileBook:
    """按会话 key 分组的学习器。线程安全：几个群同时来消息也不会写坏文件。"""

    def __init__(self, state_dir, min_samples=15, enabled=True):
        self.events_path = os.path.join(state_dir, "events.jsonl")
        self.profile_path = os.path.join(state_dir, "profile.json")
        self.min_samples = int(min_samples)
        self.enabled = bool(enabled)
        self._lock = threading.Lock()
        # 内存缓冲：来消息时只追加，攒够条数才落盘，免得每条消息都开关文件。
        self._pending = {}
        self._last_flush = 0.0

    # ---------------------------------------------------------------- 写

    def observe(self, chat_key, sender, text, when=None, sender_id=""):
        """记一条消息。失败绝不影响聊天主流程。"""
        if not self.enabled:
            return
        body = str(text or "").strip()
        # 太短的不记：一个"嗯"学不出任何东西，只会稀释统计。
        if len(body) < 2:
            return
        at = to_seconds(when)
        who = person_key(chat_key, sender_id)
        record = {
            "t": int(at),
            "k": chat_key,
            "p": who,
            "s": str(sender or "")[:24],
            "u": str(sender_id or "")[:40],
            "n": len("".join(body.split())),
            "tp": _topics_of(body),
            "m": 1 if any(w in body for w in MOOD_WORDS) else 0,
            "pf": _prefs_of(body),
            "rl": _roles_of(body),
            "x": body[:80],
        }
        with self._lock:
            self._pending.setdefault(who, []).append(record)
            total = sum(len(v) for v in self._pending.values())
            if total >= 20 or time.time() - self._last_flush > 60:
                self._flush_locked()

    def _flush_locked(self):
        if not self._pending:
            self._last_flush = time.time()
            return
        try:
            directory = os.path.dirname(self.events_path)
            if directory:
                os.makedirs(directory, exist_ok=True)
            with open(self.events_path, "a", encoding="utf-8") as handle:
                for rows in self._pending.values():
                    for row in rows:
                        handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            self._pending.clear()
            self._last_flush = time.time()
        except OSError:
            # 写不进去就把缓冲留着，下一轮重试；不清空。
            pass

    def flush(self):
        with self._lock:
            self._flush_locked()

    # ---------------------------------------------------------------- 读

    def _events(self, chat_key):
        rows = []
        self.flush()
        try:
            with open(self.events_path, encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue
                    # 新记录按人（p）归属；旧记录没有 p，退回按会话 key 匹配，
                    # 这样升级前的数据不会突然全部失效。
                    owner = row.get("p") or row.get("k")
                    if owner == chat_key:
                        rows.append(row)
        except OSError:
            return []
        rows.sort(key=lambda r: r["t"])
        return rows

    def _load(self):
        try:
            with open(self.profile_path, encoding="utf-8") as handle:
                raw = json.load(handle)
            return raw if isinstance(raw, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self, data):
        try:
            directory = os.path.dirname(self.profile_path)
            if directory:
                os.makedirs(directory, exist_ok=True)
            tmp = self.profile_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
            os.replace(tmp, self.profile_path)
        except OSError:
            pass

    # ---------------------------------------------------------------- 学

    def learn(self, chat_key):
        """重算某个会话的了解，返回 (statements, note)。"""
        rows = self._events(chat_key)
        n = len(rows)
        if n < self.min_samples:
            return [], f"只有 {n} 条消息，还不够了解一个人（至少要 {self.min_samples} 条）"

        now = time.time()
        recent = [r for r in rows if now - r["t"] <= 7 * 86400]
        base = [r for r in rows if 7 * 86400 < now - r["t"] <= 37 * 86400]

        out = []

        def add(key, text, conf):
            out.append({"key": key, "text": text, "conf": round(min(1.0, conf), 2)})

        # 1) 关注点：哪些事在升温、哪些在降温
        recent_topics = self._topic_stats(recent)
        base_topics = self._topic_stats(base)
        for topic, count in recent_topics.items():
            share_recent = count / max(1, len(recent))
            share_base = base_topics.get(topic, 0) / max(1, len(base))
            if count >= 3 and share_recent >= 0.2 and share_recent >= share_base * 1.6:
                # 用中性说法。写"在忙情绪的事"这种会露怯——不是每个话题都能"忙"。
                add("topic_up", f"最近常提{topic}（近 7 天 {count} 次），比之前多",
                    0.55 + share_recent)
        for topic, count in base_topics.items():
            if count < 4:
                continue
            share_base = count / max(1, len(base))
            share_recent = recent_topics.get(topic, 0) / max(1, len(recent))
            if share_base >= 0.2 and share_recent <= 0.05:
                add("topic_down", f"最近几乎不提{topic}了（之前常提），别主动翻回这件事",
                    0.6)

        # 2) 挂着的事：跨越多天一直在提，说明还没了结
        for topic, count in self._topic_stats(rows).items():
            times = [r["t"] for r in rows if topic in (r.get("tp") or [])]
            days = {_day_of(t) for t in times}
            if len(days) < 3:
                continue
            # 跨度要用首末两条消息的实际间隔算，不能拿 now 去比——
            # 那样永远得到 0，这条规则会静默失效。
            span = (max(times) - min(times)) / 86400
            last = max(times)
            if span < 10 or now - last > 7 * 86400:
                continue
            add("topic_hold",
                f"{topic}这件事断断续续提了 {int(span)} 天（{len(days)} 个不同日子），最近还在提，多半还没结果",
                0.5 + min(0.3, count / 40))

        # 3) 状态：哪个时段出现时情绪最低
        by_period = {}
        for row in rows:
            period = _period(time.localtime(row["t"]).tm_hour)
            slot = by_period.setdefault(period, [0, 0])
            slot[0] += 1
            slot[1] += 1 if row.get("m") else 0
        overall = sum(1 for r in rows if r.get("m")) / n
        for period, (total, mood) in by_period.items():
            if total < 5:
                continue
            rate = mood / total
            if rate >= 0.5 and rate >= overall + 0.15:
                add("state_period",
                    f"{period}出现时多半是累、烦的状态（{total} 次里 {mood} 次），这个点说话放轻",
                    0.55 + rate / 3)

        # 4) 忌讳与偏好：明确说过的东西
        prefs = {}
        for row in rows:
            for kind, tail in row.get("pf") or []:
                key = (kind, tail)
                prefs[key] = prefs.get(key, 0) + 1
        for (kind, tail), count in sorted(prefs.items(), key=lambda kv: -kv[1])[:4]:
            if count < 2:
                continue
            if kind == "neg":
                add("pref_neg", f"说过受不了「{tail}」（提过 {count} 次），别拿这个开玩笑", 0.7 + count / 20)
            else:
                add("pref_pos", f"喜欢「{tail}」（提过 {count} 次），聊到这个可以多接一句", 0.6 + count / 20)

        # 5) 身边的人
        roles = {}
        for row in rows:
            for role in row.get("rl") or []:
                roles[role] = roles.get(role, 0) + 1
        for role, count in sorted(roles.items(), key=lambda kv: -kv[1])[:2]:
            if count >= 3:
                add("role", f"常提到{role}（{count} 次）", 0.5 + min(0.3, count / 30))

        # 6) 最近的变化。变化比平均值更有用，排在最前。
        drift = self._drift(rows, recent, base, now)
        if drift:
            out.append(drift)

        out.sort(key=lambda s: -s["conf"])
        return out, ""

    def _topic_stats(self, rows):
        counts = {}
        for row in rows:
            for topic in row.get("tp") or []:
                counts[topic] = counts.get(topic, 0) + 1
        return counts

    def _drift(self, rows, recent, base, now):
        """最近 7 天 vs 之前 30 天。"""
        if len(recent) < 5 or len(base) < 20:
            return None

        r_daily = len(recent) / 7
        b_daily = len(base) / 30
        if r_daily >= b_daily * 2:
            return {"key": "drift_more", "conf": 0.7,
                    "text": f"最近找你的次数变多了（近 7 天 {len(recent)} 条，平时约 {b_daily:.1f}/天），可能有话想说"}
        if r_daily <= b_daily * 0.45:
            return {"key": "drift_less", "conf": 0.65,
                    "text": "最近来得比平时少；回来时正常招呼，别把「好久没见」说第二遍"}

        r_mood = sum(1 for r in recent if r.get("m")) / len(recent)
        b_mood = sum(1 for r in base if r.get("m")) / len(base)
        if r_mood >= b_mood + 0.2 and r_mood >= 0.4:
            return {"key": "drift_mood", "conf": 0.7,
                    "text": f"这周状态比平时低（提到累/烦的比例 {r_mood:.0%}，之前 {b_mood:.0%}），别急着逗他开心"}

        r_late = sum(1 for r in recent if time.localtime(r["t"]).tm_hour in (0, 1, 2, 3)) / len(recent)
        b_late = sum(1 for r in base if time.localtime(r["t"]).tm_hour in (0, 1, 2, 3)) / len(base)
        if r_late >= b_late + 0.2 and r_late >= 0.3:
            return {"key": "drift_late", "conf": 0.65,
                    "text": "这周熬夜变多，深夜出现得比平时频繁；晚上说话放轻"}
        return None

    # ---------------------------------------------------------------- 对外

    def refresh(self, chat_key, name=""):
        """重算并落盘，保留人工纠正与停用列表。"""
        statements, note = self.learn(chat_key)
        data = self._load()
        entry = data.get(chat_key) or {}
        feedback = entry.get("feedback") or []
        mute = set(entry.get("mute") or [])
        kept = [s for s in statements if s["key"] not in mute]
        for item in feedback:
            kept.append({"key": "feedback", "text": item, "conf": 1.0})
        data[chat_key] = {
            "statements": kept,
            "note": note,
            "feedback": feedback,
            "mute": sorted(mute),
            "name": str(name or entry.get("name") or "")[:32],
            "updated": int(time.time()),
        }
        self._save(data)
        return data[chat_key]

    def feedback(self, chat_key, text, mute=""):
        """人工纠正。优先级 1.0，重算时不会被统计结果盖掉。"""
        body = str(text or "").strip()
        if not body:
            return False
        data = self._load()
        entry = data.setdefault(chat_key, {"statements": []})
        items = entry.setdefault("feedback", [])
        if body not in items:
            items.append(body)
        if mute:
            muted = set(entry.get("mute") or [])
            muted.add(str(mute))
            entry["mute"] = sorted(muted)
            entry["statements"] = [s for s in entry.get("statements", [])
                                   if s.get("key") != str(mute)]
        entry["statements"] = [s for s in entry.get("statements", [])
                               if s.get("key") != "feedback"]
        for item in items:
            entry["statements"].append({"key": "feedback", "text": item, "conf": 1.0})
        self._save(data)
        return True

    def render(self, chat_key, limit=4):
        """生成要拼进提示词的块。样本不足时返回空串，让调用方什么都不加。"""
        return self.render_many([(chat_key, "")], limit=limit)

    def render_many(self, people, limit=4):
        """按人出块。people = [(person_key, 显示名)]。

        一条消息只有一个说话人时就是普通的一段。同一批里两个人都在说
        （群里你一句我一句）时，每句前面带名字，否则模型会把 A 的处境
        安到 B 头上——这正是之前按群聚合出的错。
        """
        if int(limit) <= 0:
            return ""
        entries = []
        for key, name in people or []:
            key = str(key or "").strip()
            if not key:
                continue
            data = self._load()
            entry = data.get(key)
            # 以前只在"没有条目"时才重算，结果是样本不足时生成了一条空结论，
            # 之后攒够消息也永远不再重算，直到窗口归档。现在按"有没有结论"判断。
            if not entry or (not entry.get("statements") and not entry.get("feedback")):
                entry = self.refresh(key, name=name)
            statements = (entry or {}).get("statements") or []
            if statements:
                entries.append((name or key, statements))
        if not entries:
            return ""
        multi = len(entries) > 1
        lines = []
        for name, statements in entries:
            picked = self._pick(statements, limit)
            prefix = f"{name}：" if multi and name else ""
            lines.extend(f"- {prefix}{s['text']}" for s in picked)
        he = "他们" if multi else "他"
        return (
            f"【你对{'这些人' if multi else '这个人'}的了解｜从聊天里慢慢积累的，"
            f"不是{he}现在说的】\n"
            + "\n".join(lines)
            + f"\n用它来理解{he}的处境，不是用来模仿{he}说话的方式。"
              f"别把了解演出来：不要主动复述你知道{he}什么，等{he}先提起。"
              f"{he}说的和这里不一样时，以{he}现在说的为准。"
        )

    @staticmethod
    def _pick(statements, limit):
        """同一类最多两条，避免整块都是"常聊工作"。变化类的排最前。"""
        drift = [s for s in statements if s["key"].startswith("drift")][:1]
        rest = [s for s in sorted(statements, key=lambda s: -s.get("conf", 0))
                if not s["key"].startswith("drift")]
        picked, per_family = list(drift), {}
        # 限额按"具体信号"算，不按大类算：
        #   topic_up 之间互相挤（"常提身体""常提情绪"同时出现没意义，留最强一条），
        #   但 topic_up 和 topic_down 是相反的信号，都得留——
        #   "什么在升温"和"什么消退了"是两条独立信息，不该互相挤掉。
        for item in rest:
            family = item["key"]
            if per_family.get(family, 0) >= 1:
                continue
            per_family[family] = per_family.get(family, 0) + 1
            picked.append(item)
            if len(picked) >= limit:
                break
        return picked[:limit]

    def purge(self, days=30, apply=False):
        """删除久远的原始记录，派生出的了解保留。"""
        self.flush()
        cut = time.time() - days * 86400
        try:
            with open(self.events_path, encoding="utf-8") as handle:
                lines = [line for line in handle if line.strip()]
        except OSError:
            return 0
        keep = []
        for line in lines:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("t", 0) >= cut:
                keep.append(json.dumps(row, ensure_ascii=False))
        removed = len(lines) - len(keep)
        if apply:
            try:
                tmp = self.events_path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as handle:
                    for line in keep:
                        handle.write(line + "\n")
                os.replace(tmp, self.events_path)
            except OSError:
                return 0
        return removed

    def stats(self):
        data = self._load()
        return {
            key: {
                "count": len(value.get("statements") or []),
                "updated": value.get("updated"),
                "note": value.get("note") or "",
                "name": value.get("name") or "",
            }
            for key, value in data.items()
        }


def describe(statements):
    """给 GUI 和日志用的一行摘要。"""
    if not statements:
        return "还没学到什么"
    return "；".join(s["text"] for s in statements[:2])
