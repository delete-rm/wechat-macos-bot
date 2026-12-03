"""bot 层的免 token 查询入口：决策账本和归档的触发词、权限边界。

这些函数读全局 CFG，所以测试里换成临时配置，跑完还原；不启动 bot，
不发网络请求。
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_STATE = tempfile.mkdtemp(prefix="wxbot-query-rules-")
_SAVED_ENV = {
    key: os.environ.get(key) for key in ("WXBOT_STATE_DIR", "WXBOT_LOG")
}
os.environ["WXBOT_STATE_DIR"] = _STATE
os.environ["WXBOT_LOG"] = os.path.join(_STATE, "bot.test.log")
try:
    import bot
finally:
    for _key, _value in _SAVED_ENV.items():
        if _value is None:
            os.environ.pop(_key, None)
        else:
            os.environ[_key] = _value


class DecisionQueryTests(unittest.TestCase):
    def test_question_forms_match(self):
        for text in (
            "上次到底定的什么",
            "报价那事定了吗",
            "最近有什么结论",
            "结论是什么",
        ):
            self.assertTrue(
                bot._DECISION_QUERY.search(text), text
            )

    def test_normal_chat_does_not_match(self):
        for text in (
            "今天天气不错",
            "晚上吃什么",
            "这个方案挺好的",
        ):
            self.assertFalse(bot._DECISION_QUERY.search(text), text)

    def test_keyword_is_extracted(self):
        match = bot._DECISION_QUERY.search("报价那事定了吗")
        keyword = next((part for part in match.groups() if part), "")
        self.assertIn("报价", keyword)

    def test_no_store_hit_explains_clearly(self):
        # 明确在问结论时，没有记录也要给一句人话，而不是把问题甩回模型。
        messages = [{"role": "user", "text": "上次到底定的什么"}]
        result = bot._maybe_decision_lookup("group:test@chatroom", messages)
        self.assertIn("还没有", result)


class ArchiveQueryTests(unittest.TestCase):
    def test_thread_query_only_in_group(self):
        messages = [{"role": "user", "text": "现在聊什么呢"}]
        self.assertEqual(bot._maybe_thread_summary("user:wxid_a", messages), "")

    def test_link_query_works_private(self):
        messages = [{"role": "user", "text": "上次那个链接"}]
        result = bot._maybe_link_lookup("user:wxid_a", messages)
        self.assertIn("链接", result)


if __name__ == "__main__":
    unittest.main()
