"""「为什么没回」：日志解析、归类、修复建议。"""

import unittest

from botlib import why


LOG = "\n".join([
    "04:01:02 [in] 小夏 私聊: 在吗",
    "04:01:03 [skip] 冷却中（12s）",
    "04:01:10 [skip] 群不在白名单",
    "04:01:20 [skip] 夜间静默",
    "04:01:30 [mute] 静音中，剩 600s，跳过",
    "04:01:40 [ai] 失败: 模型接口 401",
    "04:01:50 [guard] 出站拦截：疑似复述系统提示",
])


class ParseTests(unittest.TestCase):
    def test_parses_skip_lines(self):
        rows = why.parse(LOG)
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows[0]["reason"], "冷却中（12s）")

    def test_outbound_guard_is_safety(self):
        rows = why.parse(LOG)
        guard = [row for row in rows if "复述系统提示" in row["reason"]]
        self.assertEqual(len(guard), 1)
        self.assertEqual(guard[0]["category"], "safety")

    def test_categories(self):
        rows = why.parse(LOG)
        by_reason = {row["reason"]: row["category"] for row in rows}
        self.assertEqual(by_reason["冷却中（12s）"], "rate")
        self.assertEqual(by_reason["群不在白名单"], "config")
        self.assertEqual(by_reason["夜间静默"], "quiet")
        self.assertEqual(by_reason["模型接口 401"], "runtime")

    def test_fix_hints(self):
        rows = why.parse(LOG)
        by_reason = {row["reason"]: row["fix"] for row in rows}
        self.assertIn("白名单", by_reason["群不在白名单"])
        self.assertIn("@", by_reason["夜间静默"])

    def test_ignores_normal_lines(self):
        rows = why.parse("04:02:00 [out] -> 群 [ok] 好的")
        self.assertEqual(rows, [])

    def test_limit_keeps_latest(self):
        rows = why.parse(LOG, limit=2)
        self.assertEqual(len(rows), 2)
        self.assertIn("复述系统提示", rows[-1]["reason"])


class SummaryTests(unittest.TestCase):
    def test_summarize_counts(self):
        rows = why.parse(LOG)
        summary = why.summarize(rows)
        total = sum(item["count"] for item in summary)
        self.assertEqual(total, 6)

    def test_render_mentions_fix(self):
        rows = why.parse(LOG)
        text = why.render(why.summarize(rows), len(rows))
        self.assertIn("最近跳过 6 次", text)
        self.assertIn("处理", text)

    def test_render_empty(self):
        self.assertIn("没有跳过记录", why.render([], 0))


if __name__ == "__main__":
    unittest.main()
