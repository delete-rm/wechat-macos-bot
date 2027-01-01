"""v0.14.0 Console 2.0 后端能力测试：
- 首屏 5 步实时新手教程状态与 4 套场景预设清单（GET /api/lifeos）
- 一键应用 4 套场景预设（apply_preset）
- 全局静音切换（toggle_mute）
- 可视化表情包纠错馆原地修改并锁定（POST /api/stickers action=correct）
"""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

from gui import server as gui_server


class TestV014Console2APIs(unittest.TestCase):
    def test_read_lifeos_includes_tutorial_presets_and_components(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_env = os.environ.get("WXBOT_STATE_DIR")
            os.environ["WXBOT_STATE_DIR"] = tmp
            try:
                data = gui_server.read_lifeos()
                self.assertTrue(data["ok"])
                tut = data.get("tutorial") or {}
                self.assertEqual(tut.get("total"), 5)
                self.assertEqual(len(tut.get("steps") or []), 5)
                step_ids = [s["id"] for s in tut["steps"]]
                self.assertEqual(step_ids, ["model", "patch", "services", "seed", "mode"])

                presets = data.get("presets") or []
                self.assertEqual(len(presets), 4)
                self.assertEqual([p["id"] for p in presets], ["quiet", "lifeos", "group", "fortress"])

                modes = data.get("modes") or []
                self.assertEqual(len(modes), 4)
                self.assertEqual(
                    [m["id"] for m in modes],
                    ["memory_recorder", "shadow_copilot", "group_assistant", "privacy_fortress"],
                )
                for m in modes:
                    self.assertIn("enabled", m)

                self.assertIn("components", data)
                self.assertIn("muted", data)
            finally:
                if old_env is None:
                    os.environ.pop("WXBOT_STATE_DIR", None)
                else:
                    os.environ["WXBOT_STATE_DIR"] = old_env

    def test_apply_preset_and_toggle_mute(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_env = os.environ.get("WXBOT_STATE_DIR")
            os.environ["WXBOT_STATE_DIR"] = tmp
            try:
                applied = {}

                def _fake_apply(patch):
                    applied.update(patch)
                    return dict(patch)

                with mock.patch.object(gui_server, "apply_config", side_effect=_fake_apply):
                    for pid in ("quiet", "lifeos", "group", "fortress"):
                        applied.clear()
                        res = gui_server.lifeos_action({"action": "apply_preset", "preset": pid})
                        self.assertTrue(res["ok"])
                        self.assertEqual(res["preset"], pid)
                        self.assertTrue(len(applied) >= 5)

                    bad = gui_server.lifeos_action({"action": "apply_preset", "preset": "unknown"})
                    self.assertFalse(bad["ok"])

                    for mid in ("memory_recorder", "shadow_copilot", "group_assistant", "privacy_fortress"):
                        applied.clear()
                        r_on = gui_server.lifeos_action({"action": "toggle_mode", "mode": mid, "enabled": True})
                        self.assertTrue(r_on["ok"])
                        self.assertTrue(r_on["enabled"])
                        self.assertGreater(len(applied), 0)
                        r_off = gui_server.lifeos_action({"action": "toggle_mode", "mode": mid, "enabled": False})
                        self.assertTrue(r_off["ok"])
                        self.assertFalse(r_off["enabled"])

                m1 = gui_server.lifeos_action({"action": "toggle_mute", "seconds": 1800})
                self.assertTrue(m1["ok"])
                self.assertTrue(m1["muted"])
                self.assertGreater(m1["remain"], 0)

                m2 = gui_server.lifeos_action({"action": "toggle_mute"})
                self.assertTrue(m2["ok"])
                self.assertFalse(m2["muted"])
            finally:
                if old_env is None:
                    os.environ.pop("WXBOT_STATE_DIR", None)
                else:
                    os.environ["WXBOT_STATE_DIR"] = old_env

    def test_correct_sticker_locks_verified_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_env = os.environ.get("WXBOT_STATE_DIR")
            os.environ["WXBOT_STATE_DIR"] = tmp
            try:
                out = gui_server.correct_sticker(
                    {"key": "cat_paint_01", "description": "白色小猫叼着画笔涂鸦"}
                )
                self.assertTrue(out["ok"])
                self.assertEqual(out["count"], 1)
                entry = out["entries"][0]
                self.assertEqual(entry["key"], "cat_paint_01")
                self.assertTrue(entry["verified"])
                self.assertIn("画笔", entry["description"])

                with self.assertRaises(ValueError):
                    gui_server.correct_sticker({"key": "", "description": ""})
            finally:
                if old_env is None:
                    os.environ.pop("WXBOT_STATE_DIR", None)
                else:
                    os.environ["WXBOT_STATE_DIR"] = old_env

    def test_human_takeover_and_quick_replies(self):
        from botlib import commands as commands_mod

        with tempfile.TemporaryDirectory() as tmp:
            old_env = os.environ.get("WXBOT_STATE_DIR")
            os.environ["WXBOT_STATE_DIR"] = tmp
            try:
                st = gui_server.read_takeover()
                self.assertTrue(st["ok"])
                self.assertGreaterEqual(len(st["quick_replies"]), 6)

                # 添加 + 删除快捷语
                added = gui_server.takeover_action({"action": "add_quick", "title": "测试快捷", "text": "正在处理，稍后回你"})
                self.assertTrue(added["ok"])
                qid = added["item"]["id"]
                self.assertTrue(any(x["id"] == qid for x in added["quick_replies"]))

                deleted = gui_server.takeover_action({"action": "delete_quick", "id": qid})
                self.assertTrue(deleted["ok"])
                self.assertFalse(any(x["id"] == qid for x in deleted["quick_replies"]))

                # 单会话接管 + 跨实例 MuteBook 实时感知 + 交还 AI
                book = commands_mod.MuteBook(os.path.join(tmp, "mute.json"))
                self.assertFalse(book.chat_muted("group:g_demo")[0])

                tk = gui_server.takeover_action({"action": "takeover", "chat_key": "group:g_demo", "seconds": 1800})
                self.assertTrue(tk["ok"])
                self.assertTrue(tk["takeover"])
                self.assertTrue(book.chat_muted("group:g_demo")[0])

                rel = gui_server.takeover_action({"action": "release", "chat_key": "group:g_demo"})
                self.assertTrue(rel["ok"])
                self.assertFalse(book.chat_muted("group:g_demo")[0])

                # 人工代发 + 自动接管
                with mock.patch.object(gui_server, "_post_bot_control", return_value={"ok": True, "state": "confirmed"}):
                    sent = gui_server.takeover_action(
                        {"action": "send", "chat_key": "group:g_demo", "text": "收到马上看", "auto_takeover": True}
                    )
                    self.assertTrue(sent["ok"])
                    self.assertTrue(sent["takeover"])
                    self.assertTrue(book.chat_muted("group:g_demo")[0])
            finally:
                if old_env is None:
                    os.environ.pop("WXBOT_STATE_DIR", None)
                else:
                    os.environ["WXBOT_STATE_DIR"] = old_env

    def test_recording_transport_logs_and_deduplicates(self):
        import bot as bot_mod
        from botlib import transcript as t_mod

        with tempfile.TemporaryDirectory() as tmp:
            old_state = bot_mod.CFG.get("state_dir")
            old_brain = bot_mod.CFG.get("brain_enabled")
            bot_mod.CFG["state_dir"] = tmp
            bot_mod.CFG["brain_enabled"] = False
            try:
                class _Stub:
                    def send(self, target, text, *a, **kw):
                        return type("Out", (), {"ok": True, "state": "confirmed", "detail": ""})()

                    def send_media(self, target, *a, **kw):
                        return type("Out", (), {"ok": True, "state": "confirmed", "detail": ""})()

                rec = bot_mod._RecordingTransport(_Stub())
                rec.send("demo_group@chatroom", "人工快捷回复测试")
                # 8 秒内重复调用应去重，不会写入两条重复记录
                rec.send("demo_group@chatroom", "人工快捷回复测试")
                rec.send_media("demo_group@chatroom", image_base64="AAAA")

                rows = t_mod.read(tmp, "group:demo_group@chatroom", 20)
                texts = [r.get("text") for r in rows]
                self.assertEqual(texts.count("人工快捷回复测试"), 1)
                self.assertIn("[图片]", texts)
            finally:
                bot_mod.CFG["state_dir"] = old_state
                bot_mod.CFG["brain_enabled"] = old_brain

    def test_human_draft_style_humanize_and_generate(self):
        from botlib import draft as draft_mod
        from botlib import transcript as t_mod

        # 1. 反 AI 味清洗：去掉客服套话、Markdown、引号、多余感叹号和句末句号
        cleaned = draft_mod.humanize_draft(
            "“好的！**没问题**，明天下午两点见！！请问还有什么可以帮您的吗？”",
            drop_period=True,
            tone="self",
        )
        self.assertNotIn("好的！", cleaned)
        self.assertNotIn("**", cleaned)
        self.assertNotIn("请问还有什么", cleaned)
        self.assertIn("明天下午两点见", cleaned)

        # 2. 本人语感提取 + 3 候选生成 + 避重 + release_all
        with tempfile.TemporaryDirectory() as tmp:
            t_mod.append(tmp, "user:friend_a", {"role": "user", "sender": "阿明", "text": "今晚有空吃饭吗", "ts": 1700000000, "source": t_mod.LIVE_SOURCE})
            t_mod.append(tmp, "user:friend_a", {"role": "bot", "sender": "我", "text": "行 晚点看下时间", "ts": 1700000010, "source": t_mod.LIVE_SOURCE})
            t_mod.append(tmp, "user:friend_a", {"role": "bot", "sender": "我", "text": "哈哈没事 等会回你", "ts": 1700000020, "source": t_mod.LIVE_SOURCE})
            t_mod.append(tmp, "user:friend_a", {"role": "user", "sender": "阿明", "text": "七点火锅行不行", "ts": 1700000030, "source": t_mod.LIVE_SOURCE})

            style = draft_mod.extract_owner_style(tmp, "user:friend_a")
            self.assertEqual(style["sample_count"], 2)
            self.assertTrue(style["drop_period"])
            self.assertTrue(style["uses_space_pause"])

            captured_msgs = []

            def _fake_complete(*, cfg, messages, timeout=35):
                captured_msgs.extend(messages)
                return (
                    '{"drafts": ['
                    '{"label": "最像本人", "text": "好的！今晚有点忙 改天约吧。", "why": "贴合本人短句"},'
                    '{"label": "超短速回", "text": "今晚撞期了 下次我请", "why": "干脆利落"},'
                    '{"label": "高情商版", "text": "今天临时加班赶不上 下周一定补上", "why": "给足台阶"}'
                    ']}'
                )

            res = draft_mod.generate_drafts(
                cfg={"api_base": "http://127.0.0.1:8788/v1", "model": "demo-llm"},
                state_dir=tmp,
                chat_key="user:friend_a",
                chat_name="阿明",
                tone="self",
                hint="婉拒今晚改天",
                avoid=["今天真没空"],
                llm_complete=_fake_complete,
            )
            self.assertTrue(res["ok"])
            self.assertEqual(len(res["drafts"]), 3)
            # 第 1 条应被去除了 "好的！" 和句尾 "。"
            self.assertEqual(res["drafts"][0]["text"], "今晚有点忙 改天约吧")
            self.assertIn("婉拒今晚改天", captured_msgs[1]["content"])
            self.assertIn("今天真没空", captured_msgs[1]["content"])
            self.assertIn("行 晚点看下时间", captured_msgs[0]["content"])

            # 3. release_all 与 gui_server.takeover_action("draft") 集成测试
            old_env = os.environ.get("WXBOT_STATE_DIR")
            os.environ["WXBOT_STATE_DIR"] = tmp
            try:
                with mock.patch.object(
                    gui_server,
                    "read_config",
                    return_value={"api_base": "http://127.0.0.1:8788/v1", "model": "demo-llm"},
                ), mock.patch.object(draft_mod.llm_mod, "complete", side_effect=_fake_complete):
                    api_draft = gui_server.takeover_action({
                        "action": "draft",
                        "chat_key": "user:friend_a",
                        "tone": "self",
                        "hint": "改天再聚",
                    })
                    self.assertTrue(api_draft["ok"])
                    self.assertEqual(len(api_draft["drafts"]), 3)

                gui_server.takeover_action({"action": "takeover", "chat_key": "user:friend_a", "seconds": 600})
                gui_server.takeover_action({"action": "takeover", "chat_key": "group:g1@chatroom", "seconds": 600})
                rel = gui_server.takeover_action({"action": "release_all"})
                self.assertTrue(rel["ok"])
                self.assertEqual(rel["released"], 2)
                state = gui_server.read_takeover()
                self.assertEqual(state["active_count"], 0)
            finally:
                if old_env is None:
                    os.environ.pop("WXBOT_STATE_DIR", None)
                else:
                    os.environ["WXBOT_STATE_DIR"] = old_env

    def test_draft_persona_train_retrieve_and_inject(self):
        import json
        from botlib import draft as draft_mod
        from botlib import draft_persona as persona_mod

        with tempfile.TemporaryDirectory() as tmp:
            ds_dir = os.path.join(tmp, "sample_ds")
            st_dir = os.path.join(tmp, "state")
            os.makedirs(ds_dir, exist_ok=True)
            distill_path = os.path.join(ds_dir, "me_distill.jsonl")
            rows = [
                {"id": "t1", "context": "[21:00] 好友A：我项目打包报错修不好了", "response": "清一下缓存重装依赖试试", "n_response": 1},
                {"id": "t2", "context": "[21:05] 好友B：今晚去不去吃火锅", "response": "太晚了 明天吧", "n_response": 1},
                {"id": "t3", "context": "[21:10] 好友C：这操作也太离谱了", "response": "太强了 稳的", "n_response": 1},
                {"id": "t4", "context": "[21:12] 好友E：你手机号多少", "response": "记一下 13812345678 验证码 889900", "n_response": 1},
                {"id": "t5", "context": "[21:15] 好友D：[表情包]", "response": "？", "n_response": 1},
            ]
            with open(distill_path, "w", encoding="utf-8") as f:
                for r in rows:
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")

            train_res = persona_mod.train_from_dataset(
                source_path=ds_dir,
                state_dir=st_dir,
                cfg={"api_base": "http://127.0.0.1:8788/v1", "model": "demo"},
                use_llm_distill=True,
                llm_complete=lambda **kw: "短句为主，少打句号，口语化直接答",
            )
            self.assertTrue(train_res["ok"])
            self.assertEqual(train_res["indexed_pairs"], 4)
            self.assertTrue(train_res["has_blueprint"])

            hits = persona_mod.retrieve_similar_turns(st_dir, "项目打包报错了修不好怎么办", limit=3)
            self.assertGreaterEqual(len(hits), 1)
            self.assertIn("清一下缓存重装依赖试试", hits[0]["response"])

            # 含手机号/验证码的敏感历史回合绝不能被召回
            sens_hits = persona_mod.retrieve_similar_turns(st_dir, "你手机号多少 验证码", limit=5)
            for h in sens_hits:
                self.assertNotIn("13812345678", h["response"])
                self.assertNotIn("889900", h["response"])

            seen_sys = []

            def _fake_llm(*, cfg, messages, timeout=35):
                seen_sys.append(messages[0]["content"])
                return '{"drafts": [{"label": "最像本人", "text": "清一下缓存重装依赖试试", "why": "贴近本人风格"}]}'

            out = draft_mod.generate_drafts(
                cfg={"api_base": "http://127.0.0.1:8788/v1", "model": "demo"},
                state_dir=st_dir,
                chat_key="group:g1@chatroom",
                recent_rows=[{"role": "user", "sender": "同事", "text": "我项目打包报错了怎么办"}],
                llm_complete=_fake_llm,
            )
            self.assertTrue(out["ok"])
            self.assertTrue(out["style"]["persona_trained"])
            self.assertGreaterEqual(out["style"]["retrieved_count"], 1)
            self.assertIn("本人专属语感蒸馏手册", seen_sys[0])
            self.assertIn("清一下缓存重装依赖试试", seen_sys[0])

            # 隐私防线：bot.py 对外自动回复只注入抽象风格规则，绝不注入历史原话
            import bot as bot_mod
            old_sd = bot_mod.CFG.get("state_dir")
            old_en = bot_mod.CFG.get("owner_persona_enabled", True)
            bot_mod.CFG["state_dir"] = st_dir
            bot_mod.CFG["owner_persona_enabled"] = True
            try:
                injected = bot_mod._append_owner_persona("基础群人设", "我项目打包报错修不好了", limit=4)
                self.assertIn("基础群人设", injected)
                self.assertIn("本人专属语感操作手册", injected)
                self.assertNotIn("清一下缓存重装依赖试试", injected)

                bot_mod.CFG["owner_persona_enabled"] = False
                self.assertEqual(bot_mod._append_owner_persona("基础群人设", "项目打包报错"), "基础群人设")
            finally:
                bot_mod.CFG["state_dir"] = old_sd
                bot_mod.CFG["owner_persona_enabled"] = old_en


if __name__ == "__main__":
    unittest.main()
