"""回放触发词：明确问「错过什么」才命中。"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_STATE = tempfile.mkdtemp(prefix="wxbot-replay-rules-")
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


class ReplayQueryTests(unittest.TestCase):
    def test_query_forms(self):
        for text in (
            "我不在这会儿错过什么了",
            "刚才离开错过了啥",
            "补看一下消息",
            "错过3小时",
        ):
            self.assertTrue(bot._REPLAY_QUERY.search(text), text)

    def test_normal_chat_not_matched(self):
        for text in ("我没看到这条", "他离开了公司", "这个我不能错过"):
            self.assertFalse(bot._REPLAY_QUERY.search(text), text)

    def test_empty_store_answers(self):
        messages = [{"role": "user", "text": "我不在这会儿错过什么了"}]
        result = bot._maybe_replay("group:test@chatroom", messages)
        self.assertIn("没有特别需要", result)


if __name__ == "__main__":
    unittest.main()
