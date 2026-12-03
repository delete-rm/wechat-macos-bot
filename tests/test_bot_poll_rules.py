"""投票查询的触发词：只在明确问统计时命中，普通聊天不误伤。"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_STATE = tempfile.mkdtemp(prefix="wxbot-poll-rules-")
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


class PollQueryTests(unittest.TestCase):
    def test_query_forms(self):
        for text in (
            "投票结果呢",
            "报名统计一下",
            "多少人报名了",
            "谁扣1了",
        ):
            self.assertTrue(bot._POLL_QUERY.search(text), text)

    def test_normal_chat_not_matched(self):
        for text in ("今天投票了吗", "我要报名", "统计表在哪"):
            self.assertFalse(bot._POLL_QUERY.search(text), text)

    def test_no_poll_says_so(self):
        messages = [{"role": "user", "text": "投票结果呢"}]
        result = bot._maybe_poll_result("group:test@chatroom", messages)
        self.assertIn("没找到", result)


if __name__ == "__main__":
    unittest.main()
