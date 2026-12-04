import unittest

from botlib import config
from botlib import llm
from botlib import session


class CondenseTests(unittest.TestCase):
    def test_keeps_lines_with_dates_and_decisions(self):
        lines = [
            {"role": "user", "name": "阿明", "text": "哈哈"},
            {"role": "user", "name": "阿明", "text": "那就定周五发版"},
            {"role": "user", "name": "小王", "text": "好"},
            {"role": "assistant", "name": "我", "text": "行，记下了"},
            {"role": "user", "name": "小王", "text": "截图的金额是 12800 元"},
        ]
        text = session.condense(lines)
        self.assertIn("周五发版", text)
        self.assertIn("12800", text)
        self.assertIn("阿明", text)
        self.assertNotIn("哈哈", text)

    def test_empty_when_nothing_substantive(self):
        lines = [{"role": "user", "name": "a", "text": "哈哈"}]
        self.assertEqual(session.condense(lines), "")

    def test_truncates_to_budget(self):
        lines = [
            {"role": "user", "name": "a", "text": "结论 " + str(index) + " 明天发版"}
            for index in range(200)
        ]
        text = session.condense(lines, max_chars=200)
        self.assertLessEqual(len(text), 200)

    def test_placeholder_lines_are_skipped(self):
        lines = [{"role": "user", "name": "a", "text": "[图片] 明天发版"}]
        self.assertEqual(session.condense(lines), "")


class WindowTrimTests(unittest.TestCase):
    def test_overflow_is_remembered_and_condensed(self):
        window = session.Window("group:g", "group", group_id="g")
        window.add_incoming("阿明", "那就定周五发版", max_lines=2)
        window.add_incoming("小王", "收到", max_lines=2)
        window.add_incoming("小王", "另外 12800 元那笔要走审批", max_lines=2)
        self.assertEqual(window.earlier_line_count, 1)
        self.assertIn("周五发版", window.earlier_text())
        self.assertEqual(len(window.lines), 2)

    def test_earlier_text_is_empty_for_fresh_window(self):
        window = session.Window("user:u", "private")
        window.add_incoming("甲", "明天发版")
        self.assertEqual(window.earlier_text(), "")


class PromptInjectionTests(unittest.TestCase):
    def test_earlier_block_goes_into_messages(self):
        window = session.Window("group:g", "group", group_id="g")
        messages = llm.compose_messages(
            cfg=config.normalize({}),
            window=window,
            incoming_block="现在几点发版？",
            memory_text="",
            first_turn=True,
            earlier_text="阿明：那就定周五发版",
        )
        joined = "\n".join(
            str(item["content"]) for item in messages if isinstance(item["content"], str)
        )
        self.assertIn("更早的对话", joined)
        self.assertIn("周五发版", joined)

    def test_no_earlier_block_when_empty(self):
        window = session.Window("group:g", "group", group_id="g")
        messages = llm.compose_messages(
            cfg=config.normalize({}),
            window=window,
            incoming_block="在吗",
            memory_text="",
            first_turn=True,
        )
        joined = "\n".join(
            str(item["content"]) for item in messages if isinstance(item["content"], str)
        )
        self.assertNotIn("更早的对话", joined)


if __name__ == "__main__":
    unittest.main()
