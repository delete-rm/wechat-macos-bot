"""重复问题库：问题识别、答案配对、门槛、拉黑与冷却。"""

import os
import tempfile
import unittest

from botlib import faq


NOW = 1_800_000_000


class FakeStore:
    def __init__(self, rows):
        self.rows = rows

    def events_since(self, since=0, **_kwargs):
        return [row for row in self.rows if float(row.get("ts") or 0) >= since]


def ask(who, text, offset):
    return {"sender": who, "text": text, "ts": NOW + offset, "role": "user"}


class QuestionTests(unittest.TestCase):
    def test_question_markers(self):
        for text in ("几点开会？", "怎么进群", "报价多少", "能帮我拉一下吗"):
            self.assertTrue(faq.is_question(text), text)

    def test_statements_are_not_questions(self):
        for text in ("今天开会", "好的", "收到", "哈哈哈哈"):
            self.assertFalse(faq.is_question(text), text)

    def test_normalize_ignores_punctuation(self):
        self.assertEqual(
            faq.normalize("几点开会？"), faq.normalize("几点开会呀")
        )


class CollectTests(unittest.TestCase):
    def test_repeated_question_becomes_ready(self):
        rows = []
        for index in range(3):
            offset = index * 3600
            rows.append(ask(f"u{index}", "几点开会？", offset))
            rows.append(ask(f"a{index}", "下午三点，会议室 B", offset + 60))
        items = faq.collect(FakeStore(rows), days=30, now=NOW + 20000)
        ready = [item for item in items if item["ready"]]
        self.assertEqual(len(ready), 1)
        self.assertIn("下午三点", ready[0]["answer"])

    def test_single_ask_is_not_ready(self):
        rows = [ask("小夏", "几点开会？", 0), ask("老板", "下午三点", 60)]
        items = faq.collect(FakeStore(rows), days=30, min_asks=3, now=NOW + 1000)
        self.assertFalse(items[0]["ready"])

    def test_question_without_answer_is_not_ready(self):
        rows = [ask(f"u{i}", "几点开会？", i * 100) for i in range(4)]
        items = faq.collect(FakeStore(rows), days=30, now=NOW + 1000)
        self.assertFalse(items[0]["ready"])

    def test_asker_cannot_answer_self(self):
        rows = [ask("小夏", "几点开会？", 0), ask("小夏", "下午三点", 30)]
        rows += [ask(f"u{i}", "几点开会？", i * 100 + 60) for i in range(1, 4)]
        items = faq.collect(FakeStore(rows), days=30, now=NOW + 1000)
        self.assertEqual(items[0]["answer"], "")

    def test_late_answer_ignored(self):
        rows = [ask("小夏", "几点开会？", 0), ask("老板", "下午三点", 3600)]
        rows += [ask(f"u{i}", "几点开会？", i * 100 + 60) for i in range(1, 4)]
        items = faq.collect(FakeStore(rows), days=30, now=NOW + 5000)
        self.assertEqual(items[0]["answer"], "")

    def test_personal_commitment_is_not_an_answer(self):
        # 「可以，我来改」是答应别人，不是这个问题的固定答案。
        rows = [ask("老板", "这个方案今天能改完吗", 0)]
        rows.append(ask("小夏", "可以，我来改", 60))
        for index in range(1, 4):
            rows.append(ask(f"u{index}", "这个方案今天能改完吗", index * 100))
        items = faq.collect(FakeStore(rows), days=30, now=NOW + 1000)
        self.assertEqual(items[0]["answer"], "")

    def test_acknowledgement_is_not_an_answer(self):
        rows = [ask("老板", "几点开会？", 0), ask("小夏", "好的", 30)]
        for index in range(1, 4):
            rows.append(ask(f"u{index}", "几点开会？", index * 100))
        items = faq.collect(FakeStore(rows), days=30, now=NOW + 1000)
        self.assertEqual(items[0]["answer"], "")

    def test_short_concrete_answer_is_kept(self):
        rows = [ask("老板", "几点开会？", 0), ask("小夏", "九点", 30)]
        for index in range(1, 4):
            rows.append(ask(f"u{index}", "几点开会？", index * 100))
        items = faq.collect(FakeStore(rows), days=30, now=NOW + 1000)
        self.assertEqual(items[0]["answer"], "九点")

    def test_find_returns_only_ready(self):
        rows = []
        for index in range(3):
            rows.append(ask(f"u{index}", "怎么进群？", index * 100))
            rows.append(ask(f"a{index}", "找群主拉你", index * 100 + 20))
        store = FakeStore(rows)
        hit = faq.find(store, "怎么进群", days=30, now=NOW + 1000)
        self.assertIsNotNone(hit)
        self.assertIn("群主", hit["answer"])

    def test_find_missing_returns_none(self):
        self.assertIsNone(faq.find(FakeStore([]), "怎么进群", days=30))


class StateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "faq_state.json")
        self.state = faq.FAQState(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_block_and_persist(self):
        self.state.block("abc")
        self.assertTrue(self.state.blocked("abc"))
        again = faq.FAQState(self.path)
        self.assertTrue(again.blocked("abc"))

    def test_unblock(self):
        self.state.block("abc")
        self.state.unblock("abc")
        self.assertFalse(self.state.blocked("abc"))

    def test_pin_overrides_answer(self):
        self.state.pin("abc", "官方报价在群公告")
        self.assertEqual(self.state.pinned("abc"), "官方报价在群公告")
        self.state.pin("abc", "")
        self.assertEqual(self.state.pinned("abc"), "")

    def test_answer_cooldown(self):
        self.state.mark_asked("abc", now=NOW)
        self.assertFalse(self.state.may_answer("abc", 12, now=NOW + 60))
        self.assertTrue(self.state.may_answer("abc", 12, now=NOW + 13 * 3600))

    def test_last_answered_expires(self):
        self.state.mark_asked("abc", now=NOW, chat_key="group:1")
        self.assertEqual(
            self.state.last_answered(now=NOW + 60, chat_key="group:1"), "abc"
        )
        self.assertEqual(
            self.state.last_answered(now=NOW + 3600, chat_key="group:1"), ""
        )

    def test_last_answered_is_per_chat(self):
        self.state.mark_asked("abc", now=NOW, chat_key="group:1")
        self.assertEqual(
            self.state.last_answered(now=NOW + 60, chat_key="group:2"), ""
        )

    def test_state_survives_broken_file(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("{坏掉的")
        state = faq.FAQState(self.path)
        self.assertEqual(state.view()["blocked"], [])


if __name__ == "__main__":
    unittest.main()
