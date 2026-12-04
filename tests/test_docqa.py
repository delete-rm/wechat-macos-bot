import unittest

from botlib import docqa


BODY = """采购合同
合同编号：HT-2026-0042
甲方：某某科技有限公司
乙方：示例供应链有限公司
金额：12800 元
负责人：张三
电话：13800000000
签署日期：2026-01-08
"""

SHEET = """[工作表 报价]
型号 | 单价 | 数量
A-100 | 399 | 12
B-200 | 1299 | 3
"""


class WantTests(unittest.TestCase):
    def test_field_question_triggers(self):
        self.assertTrue(docqa.wants_doc_answer("合同金额多少"))
        self.assertTrue(docqa.wants_doc_answer("这个表里单价几块"))
        self.assertTrue(docqa.wants_doc_answer("单号发我"))

    def test_summary_questions_go_to_model(self):
        for text in ("帮我总结一下这份合同", "提炼要点", "翻译成英文", "给个摘要"):
            self.assertFalse(docqa.wants_doc_answer(text), text)

    def test_casual_chat_does_not_trigger(self):
        for text in ("今天好累", "在吗", "哈哈哈"):
            self.assertFalse(docqa.wants_doc_answer(text), text)

    def test_too_long_does_not_trigger(self):
        self.assertFalse(docqa.wants_doc_answer("合同金额多少" * 20))


class AnswerTests(unittest.TestCase):
    def test_money_field(self):
        lines = docqa.best_lines(BODY, "合同金额多少")
        self.assertEqual(lines, ["金额：12800 元"])

    def test_order_field(self):
        lines = docqa.best_lines(BODY, "合同编号是什么")
        self.assertIn("HT-2026-0042", "".join(lines))

    def test_spreadsheet_row_by_model(self):
        lines = docqa.best_lines(SHEET, "A-100 单价多少")
        self.assertTrue(any("A-100" in line for line in lines))

    def test_falls_back_to_numbered_lines(self):
        body = "抬头\n随便一句\n总计 8800 元\n"
        lines = docqa.best_lines(body, "文件里写了什么")
        self.assertIn("总计 8800 元", lines)

    def test_render_mentions_source_and_field(self):
        text = docqa.render(["金额：12800 元"], name="合同.pdf", question="金额多少")
        self.assertIn("合同.pdf", text)
        self.assertIn("金额", text)
        self.assertIn("12800", text)
        self.assertIn("核对", text)

    def test_empty_render(self):
        self.assertEqual(docqa.render([]), "")

    def test_latest_doc_picks_last_with_text(self):
        messages = [
            {"media": [{"kind": "file", "name": "a.pdf", "doc_text": "甲"}]},
            {"media": [{"kind": "image"}]},
            {"media": [{"kind": "file", "name": "b.xlsx", "doc_text": "乙"}]},
        ]
        name, text = docqa.latest_doc(messages)
        self.assertEqual((name, text), ("b.xlsx", "乙"))

    def test_latest_doc_none_when_no_text(self):
        self.assertIsNone(docqa.latest_doc([{"media": [{"kind": "file", "name": "a.pdf"}]}]))


if __name__ == "__main__":
    unittest.main()
