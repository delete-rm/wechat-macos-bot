"""纪要触发词：明确要总结才命中，普通聊天和「总结一下我的感受」不误伤。"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_STATE = tempfile.mkdtemp(prefix="wxbot-minutes-rules-")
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


class MinutesQueryTests(unittest.TestCase):
    def test_query_forms(self):
        for text in (
            "记一下刚才聊的",
            "总结下最近两小时的讨论",
            "来份会议纪要",
            "整理3小时",
        ):
            self.assertTrue(bot._MINUTES_QUERY.search(text), text)

    def test_normal_chat_not_matched(self):
        for text in ("总结一下我的感受", "这个方案总结得很好", "记一下我电话"):
            self.assertFalse(bot._MINUTES_QUERY.search(text), text)

    def test_empty_store_renders_friendly(self):
        messages = [{"role": "user", "text": "记一下刚才聊的"}]
        result = bot._maybe_minutes("group:test@chatroom", messages)
        self.assertIn("最近 3 小时", result)


if __name__ == "__main__":
    unittest.main()
