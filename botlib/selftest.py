"""能力自检：用一份临时档案把每个群内能力跑一遍，确认真的能出结果。

为什么需要它：

  这些能力大多是「命中特定问法才触发」。用户升级后如果只是看一眼界面，
  根本不知道知识库有没有生效、OCR 有没有装上、投票统计会不会数错。
  等到真在群里试，失败了又只能看日志。

这里用临时目录造一段固定的聊天，逐个调用真实模块，输出：

  {ok, items: [{name, ok, detail, sample}], passed, failed}

不碰用户的真实档案，不联网，不发消息；OCR 只检查二进制是否存在。
"""

from __future__ import annotations

import os
import shutil
import tempfile
import time

from . import (
    brain as brain_mod,
    decisions,
    doctor,
    export,
    facts,
    faq,
    graph,
    guide,
    handoff as handoff_mod,
    inbox,
    insight,
    journal,
    kb,
    links,
    minutes,
    notice,
    ontrack,
    onthisday,
    polls,
    radar,
    replay,
    remind,
    slang,
    threads,
    ics,
    agenda,
    arbitrate,
    glance,
    pollbook,
    quiz,
    roster,
    bulletin,
    repush,
    silent,
    noticewatch,
)

NOW = 1_800_000_000
CHAT = "group:selftest@chatroom"


def _seed(store):
    rows = [
        ("老板", "这个方案今天下班前能给我吗", -3 * 3600),
        ("小夏", "可以，我下午改，先对一下需求", -3 * 3600 + 120),
        ("阿明", "我住在杭州，周末来玩", -2.5 * 3600),
        ("阿明", "@小夏 明天几点开会", -2 * 3600),
        ("小夏", "九点，会议室 B", -2 * 3600 + 60),
        ("老板", "周六团建去的扣1", -90 * 60),
        ("小夏", "1", -89 * 60),
        ("阿明", "+1", -88 * 60),
        ("老王", "2", -87 * 60),
        ("老板", "投票： A. 吃火锅 B. 吃烤肉", -60 * 60),
        ("小夏", "A", -59 * 60),
        ("阿明", "选B", -58 * 60),
        ("老板", "那就定周五发版", -50 * 60),
        ("小夏", "好", -49 * 60),
        ("阿明", "怎么报名？", -40 * 60),
        ("老王", "找群主拉你进报名表", -39 * 60),
        ("小夏", "怎么报名？", -30 * 60),
        ("阿明", "找群主拉你进报名表", -29 * 60),
        ("老王", "怎么报名？", -20 * 60),
        ("小夏", "找群主拉你进报名表", -19 * 60),
        ("阿明", "https://example.com/doc?utm_source=群", -10 * 60),
        ("小夏", "https://example.com/doc?utm_medium=x", -9 * 60),
    ]
    for index, (sender, text, offset) in enumerate(rows):
        store.index(CHAT, {
            "chat_name": "自检群",
            "role": "user",
            "sender": sender,
            "text": text,
            "ts": NOW + offset,
            "message_id": f"selftest-{index}",
        })


def _check(items, name, func):
    try:
        ok, detail, sample = func()
    except Exception as error:
        items.append({
            "name": name,
            "ok": False,
            "detail": f"{type(error).__name__}: {str(error)[:120]}",
            "sample": "",
        })
        return
    items.append({
        "name": name,
        "ok": bool(ok),
        "detail": detail,
        "sample": sample[:160],
    })


def run(state_dir=None):
    temp = None
    if state_dir is None:
        temp = tempfile.mkdtemp(prefix="wxbot-selftest-")
        state_dir = temp
    store = brain_mod.Brain(state_dir)
    items = []
    try:
        _seed(store)

        def facts_check():
            book = facts.FactBook(os.path.join(state_dir, "facts.json"))
            book.learn("阿明", CHAT, {
                "predicate": "居住地", "object": "杭州", "confidence": 1.0,
            }, source="我住在杭州")
            data = book.list(subject="阿明")
            return (
                bool(data),
                f"事实卡 {len(data)} 条",
                (data[0]["predicate"] + "：" + data[0]["object"]) if data else "",
            )

        def radar_check():
            points, reasons = radar.score("这个方案今天下班前能给我吗")
            return points >= 4, f"打分 {points}", "、".join(reasons)

        def inbox_check():
            isolated = "group:selftest-inbox@chatroom"
            store.index(isolated, {
                "chat_name": "自检群",
                "role": "user",
                "sender": "阿明",
                "text": "这个明天能弄好吗",
                "ts": NOW - 600,
                "message_id": "selftest-inbox-1",
            })
            data = inbox.pending(store, now=NOW + 60, max_age_hours=8)
            match = [item for item in data if item["chat_key"] == isolated]
            return bool(match), f"待回 {len(match)} 条", (match[0]["text"] if match else "")

        def decisions_check():
            data = decisions.collect(store, chat_key=CHAT, days=2, now=NOW + 60)
            return bool(data), f"结论 {len(data)} 条", (data[0]["text"] if data else "")

        def conflict_check():
            data = decisions.conflicts(store, chat_key=CHAT, days=2, now=NOW + 60)
            return True, "反转检测可用", f"本次 {len(data)} 处"

        def polls_check():
            data = polls.collect(store, chat_key=CHAT, days=2, now=NOW + 120)
            total = sum(row["total"] for row in data)
            return bool(data), f"投票 {len(data)} 个、共 {total} 票", (
                polls.render(data[0])[:120] if data else ""
            )

        def faq_check():
            data = faq.collect(store, chat_key=CHAT, days=2, min_asks=3, now=NOW + 120)
            ready = [row for row in data if row["ready"]]
            return bool(ready), f"可自动答 {len(ready)} 个", (
                ready[0]["question"] + " → " + ready[0]["answer"] if ready else ""
            )

        def kb_check():
            book = kb.KnowledgeBase(os.path.join(state_dir, "kb.json"))
            book.learn("发版", "每周五下午四点发版", chat_key=CHAT)
            hit = book.find("什么时候发版？", chat_key=CHAT)
            return bool(hit), "知识库命中", (hit["body"] if hit else "")

        def minutes_check():
            data = minutes.build(store, chat_key=CHAT, hours=6, now=NOW + 60)
            return data["stats"]["messages"] > 0, (
                f"{data['stats']['messages']} 条 / {data['stats']['people']} 人"
            ), minutes.render(data)[:120]

        def replay_check():
            data = replay.build(store, chat_key=CHAT, hours=6, now=NOW + 60)
            return data["stats"]["messages"] > 0, (
                f"回放 {data['stats']['messages']} 条，挑出 {data['stats']['picked']} 条"
            ), replay.render(data)[:120]

        def threads_check():
            data = threads.build(store, chat_key=CHAT, hours=6, now=NOW + 60)
            return True, f"话题 {len(data)} 个", (data[0].get("title", "") if data else "")

        def links_check():
            data = links.collect(store, days=2, chat_key=CHAT, now=NOW + 60)
            ok = bool(data) and all("utm_" not in row["url"] for row in data)
            return ok, f"链接 {len(data)} 个（已去跟踪参数）", (data[0]["url"] if data else "")

        def graph_check():
            data = graph.build(store, chat_key=CHAT, days=2, now=NOW + 60)
            return True, f"关系 {len(data.get('links') or [])} 条", ""

        def insight_check():
            words = insight.hotspots(store, days=2, now=NOW + 60, chat_key=CHAT)
            return True, f"热词 {len(words)} 个", (
                "、".join(row["word"] for row in words[:5]) if words else ""
            )

        def journal_check():
            path = journal.write(state_dir, "2026-01-01", "自检归档")
            text = journal.read(state_dir, "2026-01-01")
            return bool(path and text), "归档可写可读", text.strip()[:60]

        def export_check():
            items = store.events_since(
                NOW - 2 * 86400, chat_key=CHAT, limit=200, max_chars=500
            )
            text = export.to_markdown(items, redact=True)
            ok = bool(items) and "自检群" not in text and "成员A" in text
            return ok, f"脱敏导出 {len(items)} 条", text[:80]

        def doctor_check():
            result = doctor.check({
                "bot_wxid": "wxid_selftest",
                "api_base": "http://127.0.0.1:8788/v1",
                "model": "test-model",
                "quiet_hours": "23-8",
                "journal_keep_days": 365,
            })
            return result["score"] >= 80, f"体检 {result['score']} 分", ""

        _check(items, "结构化事实", facts_check)
        _check(items, "重要消息打分", radar_check)
        _check(items, "未回复识别", inbox_check)
        _check(items, "决策账本", decisions_check)
        _check(items, "结论反转", conflict_check)
        _check(items, "投票统计", polls_check)
        _check(items, "重复问题", faq_check)
        _check(items, "群知识库", kb_check)
        _check(items, "群聊纪要", minutes_check)
        _check(items, "错过回放", replay_check)
        _check(items, "话题脉络", threads_check)
        _check(items, "链接仓库", links_check)
        _check(items, "群内关系", graph_check)
        _check(items, "热词洞察", insight_check)
        _check(items, "每日归档", journal_check)
        _check(items, "脱敏导出", export_check)
        _check(items, "配置体检", doctor_check)

        def usage_check():
            import tempfile as _tempfile

            from . import usage

            with _tempfile.TemporaryDirectory() as tmp:
                book = usage.UsageBook(os.path.join(tmp, "usage.db"))
                cfg = {"usage_input_price": 2.0, "usage_output_price": 4.0}
                cost = book.record(
                    cfg, {"prompt_tokens": 1000, "completion_tokens": 500}, "selftest"
                )
                summary = book.summary(since=0)
                ok = (
                    abs(cost - 0.004) < 1e-9
                    and summary["calls"] >= 1
                    and abs(usage.today_cost(book) - cost) < 1e-9
                )
            return ok, "记账与预算可算", f"本次 {cost:.4f}"

        _check(items, "用量账本", usage_check)

        def ocr_check():
            from . import vision

            binary = shutil.which("tesseract")
            if vision.sys.platform == "darwin" and shutil.which("swiftc"):
                return True, "macOS Vision OCR 可用", ""
            if binary:
                return True, "tesseract 可用", binary
            return False, "没有可用的 OCR（不影响图片理解）", ""

        _check(items, "图片文字 OCR", ocr_check)

        def handoff_check():
            isolated = "group:selftest-handoff@chatroom"
            store.index(isolated, {
                "chat_name": "自检群",
                "role": "user",
                "sender": "小夏",
                "text": "这个报名表在哪拿？",
                "ts": NOW - 300,
                "message_id": "selftest-handoff-1",
            })
            book = handoff_mod.HandoffBook(os.path.join(state_dir, "handoff.json"))
            text, picked = handoff_mod.collect(
                store, book, isolated, now=NOW + 60
            )
            again, more = handoff_mod.collect(
                store, book, isolated, now=NOW + 60
            )
            ok = bool(picked) and not more and "报名表" in text
            return ok, "接手 1 条且不重复", text.splitlines()[-1] if text else ""

        _check(items, "接手未回问题", handoff_check)

        def weeklypush_check():
            from . import weeklypush

            sunday = time.mktime((2026, 12, 6, 18, 5, 0, 0, 0, -1))
            on_time = weeklypush.due(sunday, "周日", "18:00")[0]
            path = os.path.join(state_dir, "weekly_push.json")
            state = weeklypush.WeeklyState(path)
            state.mark("group:selftest@chatroom", sunday)
            ok = on_time and state.sent_today("group:selftest@chatroom", sunday)
            return ok, "周日 18:00 到点判定与去重可用", ""

        _check(items, "定时群周报", weeklypush_check)

        def onthisday_check():
            data = onthisday.collect(
                store, chat_key=CHAT, now=NOW, years=1
            )
            # 自检档案都是「最近」的，这里只验证不报错、结构正确。
            return True, "往年今天可查询", f"本次 {len(data)} 年"

        _check(items, "往年今天", onthisday_check)

        def guide_check():
            book = kb.KnowledgeBase(os.path.join(state_dir, "kb_guide.json"))
            book.learn("群规", "禁止广告", chat_key=CHAT)
            result = guide.build(store, book, chat_key=CHAT, now=NOW + 60)
            ok = "群规" in result["text"] and "禁止广告" in result["text"]
            return ok, "指南可生成", result["text"].splitlines()[1] if result["text"] else ""

        _check(items, "新人指南", guide_check)

        def slang_check():
            book = slang.SlangBook(os.path.join(state_dir, "slang.json"))
            book.learn("DSH", "DeepSeek Harness", chat_key=CHAT, by="阿明")
            hit = book.find("DSH", chat_key=CHAT)
            ok = bool(hit) and book.find("DSH", chat_key="group:elsewhere@chatroom") is None
            return ok, "黑话可学可查且按群隔离", (hit["body"] if hit else "")

        _check(items, "群内黑话", slang_check)

        def remind_check():
            result = remind.parse("提醒我明天下午三点开会", now=NOW)
            ok = bool(result) and result["task"] == "开会"
            return ok, "微信内提醒可解析", (result["when"] if result else "")

        _check(items, "微信内设提醒", remind_check)

        def ics_check():
            text, count = ics.build([{
                "id": "selftest", "day": NOW + 86400, "topic": "发版",
            }], [{"id": "s", "due": NOW + 7200, "text": "开会"}], now=NOW)
            ok = count == 2 and "BEGIN:VCALENDAR" in text
            return ok, f"日历导出 {count} 条", ""

        _check(items, "日历导出", ics_check)

        def notice_check():
            book = notice.NoticeBook(os.path.join(state_dir, "notice.json"))
            chat = "group:selftest-notice@chatroom"
            book.add(chat, "公告：周六团建\n九点集合\n带身份证\n不要迟到", ts=NOW)
            book.add(chat, "公告：周六团建\n十点集合\n带身份证\n不要迟到", ts=NOW + 60)
            diff = book.diff(chat)
            ok = bool(diff) and "十点集合" in diff["added"]
            return ok, "公告版本可对比", ("；".join(diff["added"]) if diff else "")

        _check(items, "群公告版本", notice_check)

        def ontrack_check():
            chat = "group:selftest-track@chatroom"
            store.index(chat, {
                "chat_name": "自检群", "role": "user", "sender": "老板",
                "text": "那就定 2026年2月1日 发版", "ts": NOW - 5 * 86400,
                "message_id": "selftest-track-1",
            })
            rows = ontrack.check(store, chat_key=chat, now=NOW, days=365)
            ok = bool(rows) and rows[0]["status"] in ("未见后续", "未到")
            return ok, "约定可核查", (rows[0]["text"] if rows else "")

        _check(items, "约定兑现核查", ontrack_check)

        def pollbook_check():
            book = pollbook.PollBook(os.path.join(state_dir, "pollbook.json"))
            chat = "group:selftest-poll@chatroom"
            poll = book.start(chat, "周六去哪", [
                {"label": "1", "text": "爬山"},
                {"label": "2", "text": "唱歌"},
            ], creator="小明")
            book.vote(chat, "小王", "1")
            book.vote(chat, "小李", "1")
            book.vote(chat, "小王", "2")
            active = book.active(chat)
            text = pollbook.render_result(active)
            ok = bool(poll) and active["votes"]["小王"] == "2" and "平票" in text
            return ok, "改票覆盖 + 平票判定可用", text.splitlines()[0]

        _check(items, "群内投票", pollbook_check)

        def roster_check():
            book = roster.RosterBook(os.path.join(state_dir, "roster.json"))
            chat = "group:selftest-roster@chatroom"
            book.start(chat, "周六爬山")
            book.join(chat, "wxid_a", "小明 +1")
            book.join(chat, "wxid_b", "小红")
            text = roster.render_list(book.active(chat))
            ok = "2 人报名，共 3 人" in text
            return ok, "接龙 +1 计入总人数", text.splitlines()[0]

        _check(items, "群内接龙", roster_check)

        def arbitrate_check():
            chat = "group:selftest-argue@chatroom"
            store.index(chat, {
                "chat_name": "自检群", "role": "user", "sender": "小王",
                "text": "周五上线太赶了，测试来不及", "ts": NOW - 600,
                "message_id": "selftest-argue-1",
            })
            store.index(chat, {
                "chat_name": "自检群", "role": "user", "sender": "小李",
                "text": "可以先上核心功能，周末再补", "ts": NOW - 540,
                "message_id": "selftest-argue-2",
            })
            data, _rows = arbitrate.gather(
                store, chat, [("小王", "小王"), ("小李", "小李")]
            )
            text = arbitrate.render("小王", "小李", data["小王"], data["小李"])
            ok = "不判对错" in text and "周五上线" in text
            return ok, "双方原话可摊开", text.splitlines()[0]

        _check(items, "评评理", arbitrate_check)

        def agenda_check():
            result = agenda.build(store, CHAT, now=NOW + 60, days=7)
            ok = "周会准备" in result["text"] or result["text"] == ""
            return ok, f"议程 {sum(result['counts'].values())} 项", ""

        _check(items, "周会准备", agenda_check)

        def glance_check():
            book = kb.KnowledgeBase(os.path.join(state_dir, "kb_glance.json"))
            book.learn("报名", "找群主拿报名表", chat_key=CHAT)
            text = glance.build(kb=book, chat_key=CHAT)
            ok = "群知识库" in text and "报名表" in text
            return ok, "背景速览可生成", text.splitlines()[0]

        _check(items, "背景速览", glance_check)

        def quiz_check():
            questions = quiz.build([
                ("报名", "找群主拿报名表"),
                ("发版", "每周五下午四点"),
                ("广告", "禁止发广告"),
            ], seed=1)
            right = {
                item["no"]: next(c["key"] for c in item["choices"] if c["right"])
                for item in questions
            }
            score, total, wrong = quiz.grade(questions, right)
            ok = bool(questions) and score == total and not wrong
            return ok, f"{total} 道题可判分", quiz.render(questions).splitlines()[0]

        _check(items, "群规小测", quiz_check)

        def bulletin_check():
            book = kb.KnowledgeBase(os.path.join(state_dir, "kb_bulletin.json"))
            book.learn("报名", "找群主拿报名表", chat_key=CHAT)
            # kb.learn 用的是真实时间，这里不能拿固定的 NOW 当基准，
            # 否则「最近 7 天」会把刚写入的条目过滤掉。
            data = bulletin.build(kb=book, chat_key=CHAT, now=time.time())
            ok = "报名" in data["text"] and data["counts"]["rules"] == 1
            head = data["text"].splitlines()[0] if data["text"] else ""
            return ok, "公告草稿可生成", head

        _check(items, "公告草稿", bulletin_check)

        def repush_check():
            chats = repush.targets("a@chatroom, group:b@chatroom")
            ts = time.mktime((2026, 12, 4, 10, 1, 0, 0, 0, -1))
            ok = (
                len(chats) == 2
                and repush.due_now(ts, "10:00", 60)
                and not repush.due_now(ts + 7200, "10:00", 60)
            )
            return ok, "到点与宽限期判定可用", "、".join(chats)

        _check(items, "定时重发群规", repush_check)

        def silent_check():
            chat = "group:selftest-silent@chatroom"
            store.index(chat, {
                "chat_name": "自检群", "role": "user", "sender": "老成员",
                "text": "很久没来了", "ts": NOW - 20 * 86400,
                "message_id": "selftest-silent-1",
            })
            store.index(chat, {
                "chat_name": "自检群", "role": "user", "sender": "活跃成员",
                "text": "今天在聊", "ts": NOW - 300,
                "message_id": "selftest-silent-2",
            })
            data = silent.build(store, chat, days=30, now=NOW)
            ok = bool(data["rows"]) and data["rows"][0]["name"] == "老成员"
            return ok, "沉默成员可排序", data["rows"][0]["name"] if data["rows"] else ""

        _check(items, "沉默成员盘点", silent_check)

        def noticewatch_check():
            text = noticewatch.format_change("自检群", {
                "added": ["十点集合"], "removed": ["九点集合"],
            })
            ok = "+ 十点集合" in text and "- 九点集合" in text
            return ok, "公告变更可读", text.splitlines()[0]

        _check(items, "公告变更提醒", noticewatch_check)
    finally:
        if temp:
            shutil.rmtree(temp, ignore_errors=True)
        else:
            try:
                store.clear()
            except Exception:
                pass
    passed = sum(1 for item in items if item["ok"])
    return {
        "ok": passed == len(items),
        "items": items,
        "passed": passed,
        "failed": len(items) - passed,
        "checked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def main():
    result = run()
    for item in result["items"]:
        mark = "OK  " if item["ok"] else "FAIL"
        print(f"[{mark}] {item['name']}: {item['detail']}")
        if item["sample"]:
            print(f"        {item['sample']}")
    print(f"\n{result['passed']}/{len(result['items'])} 通过")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
