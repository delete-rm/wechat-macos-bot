"""群周报触发词：只在群里明确问周报时命中。"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_STATE = tempfile.mkdtemp(prefix="wxbot-weekly-rules-")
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


class WeeklyQueryTests(unittest.TestCase):
    def test_query_forms(self):
        for text in ("这周群里怎么样", "本周活跃度", "来份周报", "群周报"):
            self.assertTrue(bot._WEEKLY_QUERY.search(text), text)

    def test_normal_chat_not_matched(self):
        for text in ("周末去哪玩", "上周我看过了", "这个总结不错"):
            self.assertFalse(bot._WEEKLY_QUERY.search(text), text)

    def test_private_chat_is_ignored(self):
        messages = [{"role": "user", "text": "来份周报"}]
        self.assertEqual(bot._maybe_group_weekly("user:wxid_a", messages), "")


if __name__ == "__main__":
    unittest.main()
