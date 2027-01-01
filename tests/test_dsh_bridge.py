"""dsh-onebot-control 2.0 后端桥接与控制接口单测。

覆盖：
- botlib/dsh_bridge.py：VIP / 关键词 / 文件触发匹配、按会话冷却去重、原子写入共享队列
- botlib/control.py：/control/draft、/control/takeover、/control/triggers
- bot._capabilities_status()：只暴露运行能力绿灯，不泄露密钥或真实 wxid
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from botlib import commands as commands_mod
from botlib import control as control_mod
from botlib import dsh_bridge as bridge_mod
from botlib import transcript as transcript_mod


class DshBridgeTriggerTests(unittest.TestCase):
    def setUp(self):
        bridge_mod.reset_cooldowns()

    def tearDown(self):
        bridge_mod.reset_cooldowns()

    def test_disabled_by_default(self):
        cfg = {"dsh_trigger_enabled": False, "dsh_trigger_keywords": ["报错"]}
        msg = {"chat_type": "private", "user_id": "wxid_demo1", "text": "线上报错了"}
        ok, reason = bridge_mod.matches_trigger(cfg, msg)
        self.assertFalse(ok)
        self.assertEqual(reason, "")

    def test_vip_keyword_and_file_triggers_with_cooldown(self):
        with tempfile.TemporaryDirectory() as state_dir:
            cfg = {
                "dsh_trigger_enabled": True,
                "dsh_trigger_vips": ["重要客户"],
                "dsh_trigger_keywords": ["紧急", "报错"],
                "dsh_trigger_on_file": True,
                "dsh_trigger_cooldown_seconds": 120,
                "dsh_trigger_auto_draft": True,
            }
            msg_vip = {
                "chat_type": "private",
                "user_id": "wxid_demo_vip",
                "sender_name": "重要客户小张",
                "text": "下午有空碰一下方案吗",
            }
            row1 = bridge_mod.evaluate_and_enqueue(cfg, state_dir, msg_vip, now=1000.0)
            self.assertIsNotNone(row1)
            self.assertEqual(row1["state"], "queued")
            self.assertEqual(row1["owner"], {"kind": "trigger", "sessionId": "wechat-trigger"})
            self.assertIn("VIP", row1["trigger"]["reason"])
            self.assertIn("wechat_draft_as_me", row1["instructions"])

            # 冷却期内同会话不再重复入队
            row_dup = bridge_mod.evaluate_and_enqueue(cfg, state_dir, msg_vip, now=1050.0)
            self.assertIsNone(row_dup)

            # 冷却过后允许再次触发
            row2 = bridge_mod.evaluate_and_enqueue(cfg, state_dir, msg_vip, now=1200.0)
            self.assertIsNotNone(row2)

            # 文件触发（不同会话互不阻塞）
            msg_file = {
                "chat_type": "group",
                "group_id": "123456@chatroom",
                "group_name": "项目协作群",
                "user_id": "wxid_demo_member",
                "sender_name": "成员甲",
                "text": "[文件] 合同终稿.pdf",
                "files": [{"path": "/tmp/a.pdf"}],
            }
            row_file = bridge_mod.evaluate_and_enqueue(cfg, state_dir, msg_file, now=1060.0)
            self.assertIsNotNone(row_file)
            self.assertEqual(row_file["trigger"]["chatKey"], "group:123456@chatroom")
            self.assertEqual(row_file["trigger"]["reason"], "收到文件/文档")

            # 校验落盘 tasks.json 与 dsh-onebot-control/tasks.js 格式兼容
            queue_file = os.path.join(state_dir, ".wechatbot-tasks", "tasks.json")
            with open(queue_file, encoding="utf-8") as fh:
                saved = json.load(fh)
            self.assertEqual(saved["version"], 1)
            self.assertEqual(len(saved["items"]), 3)

            st = bridge_mod.trigger_status(cfg, state_dir)
            self.assertTrue(st["enabled"])
            self.assertEqual(st["count"], 3)


class Control20EndpointsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = {
            "state_dir": self.tmp.name,
            "control_token": "tok_" + "x" * 24,
            "api_base": "http://127.0.0.1:8788/v1",
            "model": "demo",
            "dsh_trigger_enabled": True,
            "dsh_trigger_keywords": ["线上故障"],
        }
        self.headers = {"Authorization": "Bearer " + self.cfg["control_token"]}

    def test_control_takeover_lifecycle(self):
        book = commands_mod.MuteBook(os.path.join(self.tmp.name, "mute.json"))
        r0 = control_mod.takeover(self.cfg, self.headers, b'{"action":"list"}', mute_book=book)
        self.assertTrue(r0["ok"])
        self.assertEqual(r0["count"], 0)

        r1 = control_mod.takeover(
            self.cfg,
            self.headers,
            json.dumps({"action": "take", "chat": "group:998877@chatroom", "minutes": 45}).encode(),
            mute_book=book,
        )
        self.assertTrue(r1["ok"])
        self.assertEqual(r1["count"], 1)
        self.assertEqual(r1["active"][0]["chat"], "group:998877@chatroom")

        r2 = control_mod.takeover(
            self.cfg,
            self.headers,
            json.dumps({"action": "release", "chat": "998877@chatroom"}).encode(),
            mute_book=book,
        )
        self.assertEqual(r2["count"], 0)

        control_mod.takeover(
            self.cfg,
            self.headers,
            json.dumps({"action": "take", "chat": "user:wxid_demo1", "minutes": 20}).encode(),
            mute_book=book,
        )
        r3 = control_mod.takeover(self.cfg, self.headers, b'{"action":"release_all"}', mute_book=book)
        self.assertEqual(r3["count"], 0)

    def test_control_draft_generates_candidates_from_transcript(self):
        transcript_mod.append(
            self.tmp.name,
            "user:wxid_demo_friend",
            {
                "role": "user",
                "chat_type": "private",
                "chat_name": "测试好友",
                "sender": "测试好友",
                "text": "周末要不要一起去打球？",
                "ts": 1798800000,
            },
            allow_test=True,
        )

        def _fake_llm(*, cfg, messages, timeout=35):
            return json.dumps({
                "drafts": [
                    {"label": "最像本人", "text": "行啊 周六下午几点", "why": "短句直接"},
                    {"label": "轻松自然", "text": "可以呀 叫上老李一起", "why": "带点热情"},
                    {"label": "委婉婉拒", "text": "这周末可能要加班 下周约", "why": "留余地"},
                ]
            }, ensure_ascii=False)

        res = control_mod.draft(
            self.cfg,
            self.headers,
            json.dumps({"chat": "user:wxid_demo_friend", "tone": "self"}).encode(),
            llm_complete=_fake_llm,
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["chat"], "user:wxid_demo_friend")
        self.assertEqual(len(res["drafts"]), 3)
        self.assertIn("周六下午", res["drafts"][0]["text"])

    def test_control_triggers_status_and_test_enqueue(self):
        st = control_mod.triggers(self.cfg, self.headers, b'{"action":"status"}')
        self.assertTrue(st["ok"])
        self.assertTrue(st["enabled"])
        self.assertEqual(st["keywords"], ["线上故障"])

        res = control_mod.triggers(
            self.cfg,
            self.headers,
            json.dumps({"action": "test", "title": "联调自检"}).encode(),
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["task"]["state"], "queued")

    def test_capabilities_status_contains_expected_flags_no_secrets(self):
        import bot as bot_mod

        caps = bot_mod._capabilities_status()
        for key in (
            "native_send",
            "voice_pilk",
            "voice_ffmpeg",
            "persona_trained",
            "copilot_pending",
            "takeover_active",
            "dsh_trigger_enabled",
        ):
            self.assertIn(key, caps)
        self.assertNotIn("persona_turns", caps)
        raw = json.dumps(caps, ensure_ascii=False)
        self.assertNotIn("control_token", raw)
        self.assertNotIn("api_key", raw)
        self.assertNotIn("source_name", raw)


if __name__ == "__main__":
    unittest.main()
