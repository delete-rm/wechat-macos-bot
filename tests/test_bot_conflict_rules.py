"""结论反转触发词：只在明确问「改过没」时命中。"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_STATE = tempfile.mkdtemp(prefix="wxbot-conflict-rules-")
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


class ConflictQueryTests(unittest.TestCase):
    def test_query_forms(self):
        for text in (
            "我们之前是不是改过口",
            "这个结论变过吗",
            "方案有没有改过",
            "上次是不是改过发版时间",
        ):
            self.assertTrue(bot._CONFLICT_QUERY.search(text), text)

    def test_normal_chat_not_matched(self):
        for text in ("这个方案不错", "我改了代码", "结论就是这样"):
            self.assertFalse(bot._CONFLICT_QUERY.search(text), text)

    def test_empty_store_says_none(self):
        messages = [{"role": "user", "text": "这个结论变过吗"}]
        result = bot._maybe_conflict_check("group:test@chatroom", messages)
        self.assertIn("没有发现", result)


if __name__ == "__main__":
    unittest.main()
