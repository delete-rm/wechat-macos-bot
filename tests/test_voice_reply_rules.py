"""bot 层语音回复触发规则：镜像、命令词、随机、语速估计。

这些函数直接读全局 CFG，所以测试里临时替换 bot.CFG，结束后还原。
不启动 bot、不发网络请求。
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# import bot 会按 state_dir 建档案库。不指到临时目录的话，跑一次单测就会在
# 仓库里留下 brain/brain.db 和测试对话——发布前容易被误当成真实数据。
# 导完必须还原环境变量：这些是进程级的，留着会让后面读日志路径的用例失配。
_STATE = tempfile.mkdtemp(prefix="wxbot-voice-rules-")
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


def voice_message(text="", duration=6, transcript=""):
    return {
        "chat_type": "private",
        "user_id": "wxid_a",
        "group_id": "",
        "sender_name": "阿明",
        "text": text,
        "media": [{
            "kind": "record",
            "path": "/tmp/x.mp3",
            "duration": duration,
            "transcript": transcript,
        }],
    }


class VoiceReplyRuleTests(unittest.TestCase):
    def setUp(self):
        self._original = dict(bot.CFG)

    def tearDown(self):
        bot.CFG.clear()
        bot.CFG.update(self._original)

    def configure(self, **values):
        bot.CFG.update(values)

    def test_disabled_by_default(self):
        self.configure(voice_reply=False)
        self.assertFalse(bot._voice_reply_wanted("在", [voice_message()], False))

    def test_command_mode_requires_keyword(self):
        self.configure(voice_reply=True, voice_reply_mode="command",
                       voice_reply_mirror=False)
        self.assertFalse(bot._voice_reply_wanted("在", [voice_message("在吗")], False))
        self.assertTrue(bot._voice_reply_wanted("在", [{"text": "用语音说一句"}], False))

    def test_mirror_triggers_on_incoming_voice(self):
        self.configure(voice_reply=True, voice_reply_mode="command",
                       voice_reply_mirror=True)
        self.assertTrue(bot._voice_reply_wanted("在", [voice_message("在吗")], False))
        # 纯文字不该触发镜像。
        self.assertFalse(bot._voice_reply_wanted("在", [{"text": "在吗"}], False))

    def test_mirror_off_does_not_trigger(self):
        self.configure(voice_reply=True, voice_reply_mode="command",
                       voice_reply_mirror=False)
        self.assertFalse(bot._voice_reply_wanted("在", [voice_message("在吗")], False))

    def test_incoming_speaking_rate_uses_transcript(self):
        messages = [voice_message(transcript="今天下午三点开会别忘了带电脑")]
        rate = bot._incoming_speaking_rate(messages)
        self.assertIsNotNone(rate)
        self.assertGreater(rate, 0.5)

    def test_incoming_speaking_rate_none_without_transcript(self):
        self.assertIsNone(bot._incoming_speaking_rate([voice_message()]))
        self.assertIsNone(bot._incoming_speaking_rate([]))

    def test_incoming_has_voice(self):
        self.assertTrue(bot._incoming_has_voice([voice_message()]))
        self.assertFalse(bot._incoming_has_voice([{"text": "在吗", "media": []}]))
        self.assertFalse(bot._incoming_has_voice(
            [{"text": "看图", "media": [{"kind": "image", "path": "/tmp/a.jpg"}]}]
        ))


if __name__ == "__main__":
    unittest.main()
