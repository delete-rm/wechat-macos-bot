"""拍一拍：解析、判定「拍的是不是 bot」、门禁与回应。"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bot
import botlib.gate as gate
import botlib.messages as messages
import botlib.pat as pat
from botlib.transport import SendOutcome


GROUP_PAT = (
    "<msg><appmsg appid='' sdkver='0'>"
    "<title>小明 拍了拍 豆包</title><type>62</type>"
    "<patinfo>"
    "<fromusername>wxid_a</fromusername>"
    "<pattedusername>wxid_bot</pattedusername>"
    "<chatusername>1@chatroom</chatusername>"
    "<patsuffix>的头</patsuffix>"
    "<template>${from} 拍了拍 ${to}${suffix}</template>"
    "</patinfo></appmsg></msg>"
)

# 4.1.12 及更早是 sysmsg/<pat>。
SYS_PAT = (
    "<sysmsg type='pat'><pat><fromusername>wxid_a</fromusername>"
    "<pattedusername>wxid_bot</pattedusername>"
    "<patsuffix>的脸</patsuffix></pat></sysmsg>"
)

OTHER_PAT = GROUP_PAT.replace("wxid_bot", "wxid_someone")


class ParseTests(unittest.TestCase):
    def test_group_pat(self):
        info = pat.parse(GROUP_PAT)
        self.assertEqual(info["from_wxid"], "wxid_a")
        self.assertEqual(info["target_wxid"], "wxid_bot")
        self.assertEqual(info["chat_wxid"], "1@chatroom")
        self.assertEqual(info["suffix"], "的头")
        self.assertIn("拍了拍", info["title"])

    def test_legacy_sysmsg_pat(self):
        info = pat.parse(SYS_PAT)
        self.assertTrue(pat.is_valid(info))
        self.assertEqual(info["target_wxid"], "wxid_bot")
        self.assertEqual(info["suffix"], "的脸")

    def test_plain_text_mentioning_pat_is_not_a_pat(self):
        self.assertIsNone(pat.parse("wxid_a: 我刚才拍了拍他，没反应"))

    def test_unrelated_xml_is_ignored(self):
        self.assertIsNone(pat.parse("<msg><appmsg><title>hi</title></appmsg></msg>"))

    def test_is_for_bot(self):
        self.assertTrue(pat.is_for_bot(pat.parse(GROUP_PAT), "wxid_bot"))
        self.assertFalse(pat.is_for_bot(pat.parse(OTHER_PAT), "wxid_bot"))
        # 没有目标 id 时宁可漏，不误触。
        self.assertFalse(pat.is_for_bot({"title": "有人拍了拍"}, "wxid_bot"))
        self.assertFalse(pat.is_for_bot(pat.parse(GROUP_PAT), ""))

    def test_reply_text_has_no_raw_suffix(self):
        info = pat.parse(GROUP_PAT)
        text = pat.reply_text(info, name_of=lambda wxid, fallback="": "小明", style="quiet")
        self.assertNotIn("的头", text)
        self.assertTrue(text)

    def test_reply_text_never_prints_wxid(self):
        """名字没学到时不能把 wxid_xxx 当称呼念出来。"""
        info = pat.parse(GROUP_PAT)
        text = pat.reply_text(
            info, name_of=lambda wxid, fallback="": "wxid_a", style="playful"
        )
        self.assertNotIn("wxid_", text)

    def test_reply_text_styles(self):
        info = pat.parse(GROUP_PAT)
        for style in ("playful", "gentle", "quiet"):
            self.assertTrue(pat.reply_text({"from_wxid": "wxid_a"}, style=style))


class EventTests(unittest.TestCase):
    def event(self, raw):
        return {
            "post_type": "message",
            "message_type": "group",
            "group_id": "1@chatroom",
            "user_id": "wxid_a",
            "self_id": "wxid_bot",
            "sender": {"user_id": "wxid_a", "nickname": ""},
            "time": 1764000000000,
            "message_id": "9001",
            "message": [{"type": "text", "data": {"text": "小明 拍了拍 豆包"}}],
            "raw_message": raw,
        }

    def test_pat_survives_system_filter(self):
        self.assertFalse(messages.is_system_message(self.event(GROUP_PAT)))

    def test_pat_survives_windows_system_type(self):
        """Windows 侧拍一拍可能是 type=10000，不能被系统消息过滤吞掉。"""
        event = self.event(GROUP_PAT)
        event["msg_type"] = 10000
        self.assertFalse(messages.is_system_message(event))

    def test_pat_is_tagged_on_message(self):
        message = messages.event_to_message(self.event(GROUP_PAT))
        self.assertEqual(message["pat"]["target_wxid"], "wxid_bot")
        self.assertIn("拍了拍", message["text"])
        self.assertNotIn("images", message)


class GateTests(unittest.TestCase):
    cfg = {
        "reply_private": True,
        "quiet_hours": "0-24",
        "group_whitelist": ["other@chatroom"],
        "reply_group_when_at": True,
    }

    def test_pat_bypasses_only_at_and_quiet_hours(self):
        """拍一拍与 @ 同级：绕过「只回 @」和夜间静默。"""
        cfg = dict(self.cfg, group_whitelist=[])
        decision = gate.decide(
            chat_type="group", text="拍了拍", group_id="g", is_pat=True, cfg=cfg
        )
        self.assertTrue(decision.reply)
        self.assertEqual(decision.trigger, "pat")

    def test_pat_keeps_group_whitelist(self):
        """白名单是硬边界，拍一拍也不能越。"""
        decision = gate.decide(
            chat_type="group", text="拍了拍", group_id="g", is_pat=True, cfg=self.cfg
        )
        self.assertFalse(decision.reply)
        self.assertEqual(decision.reason, "群不在白名单")

    def test_pat_keeps_private_disabled(self):
        cfg = dict(self.cfg, reply_private=False)
        decision = gate.decide(chat_type="private", text="拍了拍", is_pat=True, cfg=cfg)
        self.assertFalse(decision.reply)

    def test_without_pat_still_skipped(self):
        decision = gate.decide(
            chat_type="group", text="拍了拍", group_id="g", cfg=self.cfg
        )
        self.assertFalse(decision.reply)


class FakeTransport:
    def __init__(self):
        self.sent = []

    def send(self, target, text, at_list=None, at_wxid="", confirm_seconds=0.0):
        self.sent.append({"target": target, "text": text})
        return SendOutcome(True, "accepted", "")


class ReplyTests(unittest.TestCase):
    def setUp(self):
        self.old_cfg = dict(bot.CFG)
        self.old_transport = bot.TRANSPORT
        self.old_allow = bot.PAT_CHAT.allow
        self.old_cooldown = bot.PAT_CHAT.cooldown
        bot.CFG.update({"pat_reply": True, "pat_style": "playful"})
        bot.TRANSPORT = FakeTransport()
        bot.PAT_CHAT.last.clear()
        bot.PAT_CHAT.allow = lambda key: True

    def tearDown(self):
        bot.CFG.clear()
        bot.CFG.update(self.old_cfg)
        bot.TRANSPORT = self.old_transport
        bot.PAT_CHAT.allow = self.old_allow
        bot.PAT_CHAT.cooldown = self.old_cooldown
        bot.PAT_CHAT.last.clear()

    def msg(self, is_pat=True):
        return {
            "chat_type": "group",
            "group_id": "1@chatroom",
            "user_id": "wxid_a",
            "sender_name": "小明",
            "text": "小明 拍了拍 豆包",
            "is_pat": is_pat,
            "pat": pat.parse(GROUP_PAT),
        }

    def test_pat_reply_is_short_and_immediate(self):
        text = bot._maybe_pat_reply("group:1@chatroom", [self.msg()], "group", self.msg())
        self.assertTrue(text)
        self.assertLessEqual(len(text), 30)

    def test_pat_reply_off_returns_empty(self):
        bot.CFG["pat_reply"] = False
        self.assertEqual(
            bot._maybe_pat_reply("group:1@chatroom", [self.msg()], "group", self.msg()), ""
        )

    def test_non_pat_returns_empty(self):
        self.assertEqual(
            bot._maybe_pat_reply("group:1@chatroom", [self.msg(False)], "group", self.msg(False)),
            "",
        )

    def test_prompt_marks_pat(self):
        block = bot.incoming_block([self.msg()])
        self.assertIn("拍一拍", block)

    def test_pat_reply_respects_cooldown(self):
        """连拍不能刷屏：冷却期内第二次不回。"""
        bot.PAT_CHAT.allow = self.old_allow
        bot.PAT_CHAT.cooldown = 60
        first = bot._maybe_pat_reply("group:1@chatroom", [self.msg()], "group", self.msg())
        second = bot._maybe_pat_reply("group:1@chatroom", [self.msg()], "group", self.msg())
        self.assertTrue(first)
        self.assertEqual(second, "")


if __name__ == "__main__":
    unittest.main()
