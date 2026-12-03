"""wcferry ↔ OneBot 11 转换层单测：纯逻辑，不需要 Windows / wcferry。

运行：python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from botlib import contacts as contacts_mod
from botlib import messages as messages_mod
from botlib import recall as recall_mod
from botlib import wcferry_protocol as proto

QUOTE_XML = (
    '<msg><appmsg><title>被我修坏了</title><type>57</type>'
    "<refermsg><type>1</type><chatusr>wxid_sample2</chatusr>"
    "<displayname>阿明</displayname><content>好蠢的样子</content>"
    "</refermsg></appmsg></msg>"
)

RECALL_XML = (
    '<sysmsg type="revokemsg"><revokemsg>'
    '<content>"李四" 撤回了一条消息</content>'
    "<newmsgid>8899</newmsgid></revokemsg></sysmsg>"
)

EMOJI_XML = (
    '<msg><emoji md5="0123456789abcdef0123456789abcdef"'
    ' desc="捂脸" cdnurl="https://example.com/e.gif"/></msg>'
)


def msg(**overrides):
    base = {
        "type": 1,
        "id": "1",
        "ts": 1700000000,
        "xml": "",
        "sender": "wxid_a",
        "roomid": "",
        "content": "hi",
        "thumb": "",
        "extra": "",
        "is_group": False,
    }
    base.update(overrides)
    return base


class GroupPrefixTests(unittest.TestCase):
    def test_strips_sender_prefix(self):
        self.assertEqual(
            proto.strip_group_prefix("wxid_a:\n你好", "wxid_a"), "你好"
        )

    def test_keeps_text_when_prefix_is_someone_else(self):
        # 普通文本恰好以 "12:30" 开头时不能切，否则会吞掉正文。
        self.assertEqual(
            proto.strip_group_prefix("12:30 开会", "wxid_a"), "12:30 开会"
        )

    def test_plain_text_untouched(self):
        self.assertEqual(proto.strip_group_prefix("hi", "wxid_a"), "hi")


class AtListTests(unittest.TestCase):
    def test_reads_wxids(self):
        xml = "<msgs><atuserlist>wxid_a,wxid_b</atuserlist></msgs>"
        self.assertEqual(proto.parse_at_users(xml), ["wxid_a", "wxid_b"])

    def test_at_all_is_not_a_person(self):
        xml = "<atuserlist>notify@all</atuserlist>"
        self.assertEqual(proto.parse_at_users(xml), [])

    def test_cdata_wrapped_list(self):
        """真实 XML 常包一层 CDATA；不剥的话 @ 目标全是 `<![CDATA[...`。"""
        xml = "<msgs><atuserlist><![CDATA[wxid_a,wxid_b]]></atuserlist></msgs>"
        self.assertEqual(proto.parse_at_users(xml), ["wxid_a", "wxid_b"])

    def test_escaped_cdata_list(self):
        xml = "<atuserlist>&lt;![CDATA[wxid_x]]&gt;</atuserlist>"
        self.assertEqual(proto.parse_at_users(xml), ["wxid_x"])

    def test_missing_list(self):
        self.assertEqual(proto.parse_at_users("<msg/>"), [])


class InboundTests(unittest.TestCase):
    def test_group_text_has_ids_and_clean_body(self):
        event = proto.to_onebot_event(
            msg(roomid="123@chatroom", is_group=True, content="wxid_a:\n在吗"),
            self_wxid="wxid_self",
        )
        self.assertEqual(event["message_type"], "group")
        self.assertEqual(event["group_id"], "123@chatroom")
        self.assertEqual(event["user_id"], "wxid_a")
        self.assertEqual(event["self_id"], "wxid_self")
        self.assertEqual(event["message"][0]["data"]["text"], "在吗")
        self.assertEqual(event["time"], 1700000000000)

    def test_at_segment_comes_first(self):
        event = proto.to_onebot_event(
            msg(
                roomid="123@chatroom",
                is_group=True,
                content="wxid_a:\n@豆包 在吗",
                xml="<msg><atuserlist>wxid_self</atuserlist></msg>",
            ),
            self_wxid="wxid_self",
        )
        self.assertEqual(event["message"][0]["type"], "at")
        self.assertEqual(event["message"][0]["data"]["qq"], "wxid_self")
        self.assertEqual(event["message"][1]["data"]["text"], "@豆包 在吗")

    def test_pure_at_still_has_text(self):
        """只有 @ 没有正文时，bot 会因为 `if not text: return` 直接吞掉。"""
        event = proto.to_onebot_event(
            msg(
                roomid="123@chatroom",
                is_group=True,
                content="wxid_a:\n@豆包",
                xml="<msg><atuserlist>wxid_self</atuserlist></msg>",
            ),
            self_wxid="wxid_self",
        )
        built = messages_mod.event_to_message(event)
        self.assertTrue(built["text"])

    def test_quote_keeps_raw_xml_for_recovery(self):
        event = proto.to_onebot_event(msg(type=49, xml=QUOTE_XML, content=""))
        self.assertEqual(event["raw_message"], QUOTE_XML)
        built = messages_mod.event_to_message(event)
        self.assertIn("好蠢的样子", built["text"])
        self.assertIn("被我修坏了", built["text"])
        self.assertNotIn("链接", built["text"])

    def test_image_with_local_path_becomes_usable(self):
        event = proto.to_onebot_event(
            msg(type=3, media={"image": "C:/wx/a.jpg"}, extra="C:/wx/a.jpg")
        )
        built = messages_mod.event_to_message(event)
        self.assertTrue(built["images"])
        self.assertIn("[图片]", built["text"])

    def test_image_without_path_keeps_placeholder(self):
        event = proto.to_onebot_event(msg(type=3))
        built = messages_mod.event_to_message(event)
        self.assertIn("[图片]", built["text"])

    def test_sticker_md5_becomes_stable_key(self):
        event = proto.to_onebot_event(msg(type=47, xml=EMOJI_XML))
        built = messages_mod.event_to_message(event)
        self.assertEqual(len(built["stickers"]), 1)
        self.assertEqual(built["stickers"][0]["name"], "捂脸")
        self.assertEqual(
            built["stickers"][0]["key"],
            "md5:0123456789abcdef0123456789abcdef",
        )

    def test_recall_xml_is_parsed_not_swallowed(self):
        event = proto.to_onebot_event(msg(type=10002, xml=RECALL_XML, content=""))
        parsed = messages_mod.recall_from_event(event)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["revoker"], "李四")
        self.assertEqual(parsed["newmsgid"], "8899")

    def test_recall_parses_through_recall_module(self):
        self.assertTrue(recall_mod.is_recall(RECALL_XML))

    def test_ocr_stays_separate_from_text(self):
        """微信里没有「图片+文字」同一条消息，OCR 不能混进正文。"""
        event = proto.to_onebot_event(
            msg(type=3, media={"image": "C:/wx/a.jpg"}, ocr="发票金额 128 元")
        )
        self.assertEqual(event["wcferry_ocr"], "发票金额 128 元")
        built = messages_mod.event_to_message(event)
        self.assertNotIn("发票金额", built["text"])
        self.assertEqual(built["ocr_text"], "发票金额 128 元")

    def test_file_segment_carries_xml_and_path(self):
        xml = (
            '<msg><appmsg appid="" sdkver="0"><title>报告.pdf</title>'
            "<type>6</type><totallen>2048</totallen></appmsg></msg>"
        )
        event = proto.to_onebot_event(
            msg(type=49, xml=xml, media={"file": "C:/wx/r.pdf"})
        )
        built = messages_mod.event_to_message(event)
        self.assertEqual(built["media"][0]["kind"], "file")
        self.assertEqual(built["media"][0]["name"], "报告.pdf")
        self.assertEqual(built["media"][0]["path"], "C:/wx/r.pdf")

    def test_link_card_is_not_called_a_file(self):
        xml = (
            '<msg><appmsg><title>一篇文章</title><type>5</type>'
            "<url>https://example.com/a</url></appmsg></msg>"
        )
        event = proto.to_onebot_event(msg(type=49, xml=xml))
        built = messages_mod.event_to_message(event)
        self.assertIn("一篇文章", built["text"])
        self.assertNotIn("[文件", built["text"])


class SendPlanTests(unittest.TestCase):
    def test_text_only(self):
        ops = proto.send_plan([{"type": "text", "data": {"text": "hi"}}])
        self.assertEqual(ops, [{"op": "text", "text": "hi", "aters": []}])

    def test_at_is_hoisted_and_counted(self):
        ops = proto.send_plan([
            {"type": "at", "data": {"qq": "wxid_a"}},
            {"type": "at", "data": {"qq": "wxid_b"}},
            {"type": "text", "data": {"text": "看这个"}},
        ])
        self.assertEqual(ops[0]["text"], "看这个")
        self.assertEqual(ops[0]["aters"], ["wxid_a", "wxid_b"])

    def test_bare_base64_is_not_treated_as_path(self):
        """OneBotTransport 传的是裸 base64；当路径处理会得到一条巨长假路径。"""
        payload = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42m" * 8
        ops = proto.send_plan([{"type": "image", "data": {"file": payload}}])
        self.assertEqual(ops[0]["base64"], payload)
        self.assertNotIn("path", ops[0])

    def test_file_uri_becomes_path(self):
        ops = proto.send_plan([{"type": "image", "data": {"file": "file:///tmp/a.jpg"}}])
        self.assertEqual(ops[0]["path"], "/tmp/a.jpg")

    def test_windows_path_is_path(self):
        ops = proto.send_plan([{"type": "image", "data": {"file": "C:\\wx\\a.jpg"}}])
        self.assertEqual(ops[0]["path"], "C:\\wx\\a.jpg")

    def test_data_url_is_decoded(self):
        ops = proto.send_plan([
            {"type": "image", "data": {"file": "data:image/png;base64,AAAA"}}
        ])
        self.assertEqual(ops[0]["base64"], "AAAA")

    def test_emoji_trigger_is_not_sent_as_text(self):
        digest = "0123456789abcdef0123456789abcdef"
        ops = proto.send_plan([
            {"type": "text", "data": {"text": "#emoji:" + digest}}
        ])
        self.assertEqual(ops, [{"op": "emoji", "md5": digest}])

    def test_emoji_with_text_keeps_both(self):
        digest = "0123456789abcdef0123456789abcdef"
        ops = proto.send_plan([
            {"type": "text", "data": {"text": "给你"}},
            {"type": "text", "data": {"text": "#emoji:" + digest}},
        ])
        self.assertEqual(ops[0], {"op": "text", "text": "给你", "aters": []})
        self.assertEqual(ops[1], {"op": "emoji", "md5": digest})

    def test_empty_segments(self):
        self.assertEqual(proto.send_plan([]), [])
        self.assertEqual(proto.send_plan(None), [])

    def test_voice_is_marked_unsupported_not_silently_dropped(self):
        """wcferry 没有发语音的接口，必须显式标记而不是丢掉。

        丢掉会让 bot 记成"已发送"，而对方什么都没收到。
        """
        ops = proto.send_plan([
            {"type": "record", "data": {"file": "AAAA", "seconds": 2}}
        ])
        self.assertEqual(ops, [{"op": "voice", "unsupported": True}])

    def test_voice_segment_does_not_leak_into_text(self):
        ops = proto.send_plan([
            {"type": "text", "data": {"text": "听这个"}},
            {"type": "record", "data": {"file": "AAAA"}},
        ])
        self.assertEqual(ops[0], {"op": "text", "text": "听这个", "aters": []})
        self.assertEqual(ops[1]["op"], "voice")

    def test_video_segment_becomes_video_op(self):
        ops = proto.send_plan([
            {"type": "text", "data": {"text": "看这个"}},
            {"type": "video", "data": {"file": "AAAA"}},
        ])
        self.assertEqual(ops[1]["op"], "video")
        self.assertEqual(ops[1]["base64"], "AAAA")


class ContactsExportTests(unittest.TestCase):
    def test_export_matches_split_entries_format(self):
        contacts = [
            {"wxid": "wxid_self", "name": "我", "remark": ""},
            {"wxid": "wxid_a", "name": "小明", "remark": "阿明"},
            {"wxid": "123@chatroom", "name": "测试群", "remark": ""},
        ]
        rooms = {"123@chatroom": {"wxid_b": "群里的小红"}}
        data = proto.contacts_export(contacts, rooms, now_ms=1700000000000)
        self.assertTrue(data["ok"])
        self.assertEqual(data["at"], 1700000000000)
        names = contacts_mod.split_entries(data)
        self.assertEqual(names["wxid_a"], "阿明")
        self.assertEqual(names["wxid_b"], "群里的小红")
        self.assertEqual(names["123@chatroom"], "测试群")

    def test_export_skips_entries_without_wxid(self):
        data = proto.contacts_export([{"name": "没有 id"}], {})
        self.assertEqual(data["users"], {})
        self.assertEqual(data["groups"], {})


if __name__ == "__main__":
    unittest.main()
