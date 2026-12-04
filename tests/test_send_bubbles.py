"""分条发送的端到端行为：@ 只挂第一条、失败只补发剩余、语音不拆。"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bot
from botlib.transport import SendOutcome


class FakeTransport:
    def __init__(self, fail_at=None):
        self.sent = []
        self.fail_at = fail_at

    def send(self, target, text, at_list=None, at_wxid="", confirm_seconds=0.0):
        self.sent.append({"target": target, "text": text, "at": list(at_list or [])})
        if self.fail_at is not None and len(self.sent) == self.fail_at:
            return SendOutcome(False, "network-error", "boom")
        return SendOutcome(True, "accepted", "")


class SendBubbleTests(unittest.TestCase):
    def setUp(self):
        self.old_transport = bot.TRANSPORT
        self.old_cfg = dict(bot.CFG)
        self.old_sleep = bot.pacing_mod.sleep_between
        bot.pacing_mod.sleep_between = lambda seconds: None
        bot.CFG.update({
            "bubble_split": True,
            "bubble_max": 3,
            "bubble_chars": 60,
            "typing_cps": 5.0,
            "typing_max_delay": 2.5,
            "echo_confirm_seconds": 2.0,
        })
        self.pushed = []
        self.old_push = bot.OUTBOX.push
        bot.OUTBOX.push = lambda target, text, **kw: self.pushed.append(text) or True

    def tearDown(self):
        bot.TRANSPORT = self.old_transport
        bot.CFG.clear()
        bot.CFG.update(self.old_cfg)
        bot.pacing_mod.sleep_between = self.old_sleep
        bot.OUTBOX.push = self.old_push

    def test_multi_bubble_sends_at_only_first(self):
        bot.TRANSPORT = FakeTransport()
        text = "明天下午三点开会。地点还是老地方，别迟到。"
        outcome, count = bot._send_text_bubbles("group:1@chatroom", text, ["wxid_a"])
        self.assertTrue(outcome.ok)
        self.assertEqual(count, 2)
        self.assertEqual(len(bot.TRANSPORT.sent), 2)
        self.assertEqual(bot.TRANSPORT.sent[0]["at"], ["wxid_a"])
        self.assertEqual(bot.TRANSPORT.sent[1]["at"], [])
        self.assertEqual("".join(x["text"] for x in bot.TRANSPORT.sent), text)

    def test_short_reply_single_send(self):
        bot.TRANSPORT = FakeTransport()
        outcome, count = bot._send_text_bubbles("user:wxid_a", "在的，刚看到。", None)
        self.assertTrue(outcome.ok)
        self.assertEqual(count, 1)
        self.assertEqual(len(bot.TRANSPORT.sent), 1)

    def test_failure_mid_way_queues_only_rest(self):
        bot.TRANSPORT = FakeTransport(fail_at=2)
        text = "第一句话说完了。第二句话也说完。第三句收尾。"
        outcome, count = bot._send_text_bubbles("group:1@chatroom", text, None)
        self.assertFalse(outcome.ok)
        self.assertEqual(len(bot.TRANSPORT.sent), 2)
        self.assertEqual(len(self.pushed), 1)
        # 已经发出去的第一条不能出现在补发内容里
        self.assertNotIn("第一句话", self.pushed[0])
        self.assertIn("第三句", self.pushed[0])

    def test_split_disabled_sends_whole(self):
        bot.CFG["bubble_split"] = False
        bot.TRANSPORT = FakeTransport()
        text = "明天下午三点开会。地点还是老地方，别迟到。"
        outcome, count = bot._send_text_bubbles("group:1@chatroom", text, None)
        self.assertTrue(outcome.ok)
        self.assertEqual(count, 1)
        self.assertEqual(bot.TRANSPORT.sent[0]["text"], text)


if __name__ == "__main__":
    unittest.main()
