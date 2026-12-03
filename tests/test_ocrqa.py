"""图片内容问答：问法识别、字段挑选、相关行排序。"""

import unittest

from botlib import ocrqa
from botlib import vision


class AskTests(unittest.TestCase):
    def test_question_forms(self):
        for text in (
            "这张截图里金额多少",
            "单号发我一下",
            "报错写的什么",
            "刚才那张图里地址是啥",
        ):
            self.assertTrue(ocrqa.wants_ocr(text), text)

    def test_normal_chat_is_ignored(self):
        for text in ("今天天气不错", "这张图好看", "把上次那张图再发一下"):
            self.assertFalse(ocrqa.wants_ocr(text), text)

    def test_long_text_is_ignored(self):
        self.assertFalse(ocrqa.wants_ocr("这张截图里金额多少" * 10))


class LineTests(unittest.TestCase):
    def setUp(self):
        self.ocr = "\n".join([
            "订单详情",
            "商品：机械键盘",
            "金额：¥399.00",
            "订单号：SF1234567890",
            "收货地址：杭州市西湖区",
        ])

    def test_money_question_picks_amount(self):
        lines = ocrqa.best_lines(self.ocr, "这张截图里金额多少")
        self.assertTrue(any("399" in line for line in lines))

    def test_order_question_picks_tracking(self):
        lines = ocrqa.best_lines(self.ocr, "单号发我一下")
        self.assertTrue(any("SF1234" in line for line in lines))

    def test_address_question(self):
        lines = ocrqa.best_lines(self.ocr, "地址是啥")
        self.assertTrue(any("西湖区" in line for line in lines))

    def test_unknown_question_returns_number_lines(self):
        lines = ocrqa.best_lines(self.ocr, "图里写的什么")
        self.assertTrue(any("399" in line for line in lines))

    def test_render_includes_check_hint(self):
        text = ocrqa.render(["金额：¥399.00"], "金额多少")
        self.assertIn("399", text)
        self.assertIn("核对", text)

    def test_empty_render(self):
        self.assertEqual(ocrqa.render([]), "")


class OcrCooldownTests(unittest.TestCase):
    def tearDown(self):
        vision._OCR_FAILED_COUNT = 0
        vision._OCR_COOLDOWN_UNTIL = 0.0

    def test_cooldown_skips_run(self):
        import time
        vision._OCR_COOLDOWN_UNTIL = time.time() + 60
        lines, error = vision.ocr("/nonexistent.png")
        self.assertEqual(lines, [])
        self.assertIn("暂时停用", error)


if __name__ == "__main__":
    unittest.main()
