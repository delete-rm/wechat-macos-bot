"""分条发送的端到端行为：@ 只挂第一条、失败只补发剩余、语音不拆。"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bot
from botlib.transport import SendOutcome


class FakeTransport:
    def __init__(self, fail_at=None, reply_outcome=None):
        self.sent = []
        self.fail_at = fail_at
        self.reply_outcome = reply_outcome
        self.replies = []

    def send(self, target, text, at_list=None, at_wxid="", confirm_seconds=0.0):
        self.sent.append({"target": target, "text": text, "at": list(at_list or [])})
        if self.fail_at is not None and len(self.sent) == self.fail_at:
            return SendOutcome(False, "network-error", "boom")
        return SendOutcome(True, "accepted", "")

    def send_reply(self, target, text, quote=None, confirm_seconds=0.0):
        self.replies.append({
            "target": target, "text": text, "quote": quote or {},
        })
        if self.reply_outcome is not None:
            return self.reply_outcome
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
            "quote_reply": True,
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

    def test_quote_reply_uses_original_message(self):
        bot.TRANSPORT = FakeTransport()
        bot.CFG["bubble_split"] = False
        head = {
            "message_id": "123456789",
            "user_id": "wxid_a",
            "sender_name": "阿明",
            "time": 1764000000,
            "text": "周五发版吗",
            "group_id": "1@chatroom",
            "msgsource": "<msgsource><alnode><fr>1</fr></alnode></msgsource>",
        }
        outcome, count = bot._send_text_bubbles(
            "group:1@chatroom", "对，周五发。", None, quote=head
        )
        self.assertTrue(outcome.ok)
        self.assertEqual(count, 1)
        self.assertEqual(len(bot.TRANSPORT.replies), 1)
        quote = bot.TRANSPORT.replies[0]["quote"]
        self.assertEqual(quote["message_id"], "123456789")
        self.assertIn("周五发版吗", quote["text"])

    def test_quote_disabled_falls_back_to_plain(self):
        bot.TRANSPORT = FakeTransport()
        bot.CFG["bubble_split"] = False
        bot.CFG["quote_reply"] = False
        head = {"message_id": "1", "user_id": "wxid_a", "text": "在吗", "time": 1}
        outcome, count = bot._send_text_bubbles("user:wxid_a", "在。", None, quote=head)
        self.assertTrue(outcome.ok)
        self.assertEqual(len(bot.TRANSPORT.sent), 1)
        self.assertEqual(len(bot.TRANSPORT.replies), 0)

    def test_quote_without_message_id_degrades(self):
        """没有 message_id 时不能硬塞 reply 段，要退回普通文本。"""
        from botlib.transport import OneBotTransport

        sent = []

        class Recorder(OneBotTransport):
            def send_segments(self, target, segments, confirm_text="", confirm_seconds=0.0):
                sent.append(segments)
                return SendOutcome(True, "accepted", "")

        transport = Recorder("http://127.0.0.1:1", "t")
        transport.send_reply("user:wxid_a", "在。", quote={"user_id": "wxid_a"})
        self.assertEqual(sent[0][0]["type"], "text")

        transport.send_reply(
            "user:wxid_a", "在。",
            quote={"message_id": "42", "user_id": "wxid_a", "text": "在吗",
                   "time": 1764000000},
        )
        reply_segment = sent[1][0]
        self.assertEqual(reply_segment["type"], "reply")
        self.assertEqual(reply_segment["data"]["reply_message"]["message_id"], "42")
        # 秒 → 毫秒，onebot 侧按毫秒再除回秒。
        self.assertEqual(reply_segment["data"]["reply_message"]["time"], 1764000000000)

    def test_quote_rejected_falls_back_to_plain_text(self):
        """上游不认 reply 段时，正文必须改用普通文本发出，不能整条丢掉。"""
        bot.TRANSPORT = FakeTransport(
            reply_outcome=SendOutcome(False, "bad-request", "unsupported segment")
        )
        bot.CFG["bubble_split"] = False
        head = {"message_id": "42", "user_id": "wxid_a", "text": "在吗", "time": 1}
        outcome, count = bot._send_text_bubbles("user:wxid_a", "在。", None, quote=head)
        self.assertTrue(outcome.ok)
        self.assertEqual(count, 1)
        self.assertEqual(len(bot.TRANSPORT.replies), 1)
        self.assertEqual(len(bot.TRANSPORT.sent), 1)
        self.assertEqual(bot.TRANSPORT.sent[0]["text"], "在。")

    def test_quote_unconfirmed_does_not_resend(self):
        """回声未确认可能已经送达，再发普通文本就是重复。"""
        bot.TRANSPORT = FakeTransport(
            reply_outcome=SendOutcome(False, "unconfirmed", "no echo", assumed=True)
        )
        bot.CFG["bubble_split"] = False
        head = {"message_id": "42", "user_id": "wxid_a", "text": "在吗", "time": 1}
        outcome, _ = bot._send_text_bubbles("user:wxid_a", "在。", None, quote=head)
        self.assertFalse(outcome.ok)
        self.assertEqual(len(bot.TRANSPORT.sent), 0)

    def test_first_bubble_quote_rejected_falls_back(self):
        """分条时第一条引用失败，也要落到普通文本，且后续气泡照常发。"""
        bot.TRANSPORT = FakeTransport(
            reply_outcome=SendOutcome(False, "bad-request", "unsupported segment")
        )
        head = {"message_id": "42", "user_id": "wxid_a", "text": "在吗", "time": 1}
        text = "明天下午三点开会。地点还是老地方，别迟到。"
        outcome, count = bot._send_text_bubbles(
            "group:1@chatroom", text, ["wxid_a"], quote=head
        )
        self.assertTrue(outcome.ok)
        self.assertEqual(count, 2)
        self.assertEqual(len(bot.TRANSPORT.replies), 1)
        self.assertEqual(len(bot.TRANSPORT.sent), 2)
        self.assertEqual(bot.TRANSPORT.sent[0]["at"], ["wxid_a"])


if __name__ == "__main__":
    unittest.main()
