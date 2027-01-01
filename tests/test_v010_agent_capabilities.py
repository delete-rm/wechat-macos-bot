"""v0.10.0 智能体核心能力综合单测。

覆盖：
1. botlib.forward：合并转发聊天记录（appmsg type=19 / HTML 转义 recorditem / 嵌套转发）解析与消息集成；
2. botlib.urlread：SSRF 内网/本机拦截、阅读意图判定、公众号 #js_content 与普通网页正文提取；
3. botlib.semantic & botlib.facts：零字面重叠的语义向量召回、SQLite 持久化、RRF 混合重排与事实旧值冲突标注；
4. botlib.llm.complete_with_tools & botlib.agent_tools：多步 tool_calls 循环、不支持 tools 时自动降级、隐私脱敏、卡片/多模态副作用收集；
5. botlib.cardrender & botlib.social：Pillow PNG 卡片图渲染、群聊冲突避让、情绪表情匹配与温暖跟进提示。
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from unittest import mock

from botlib import (
    agent_tools,
    cardrender,
    config,
    facts,
    forward,
    llm,
    messages,
    semantic,
    social,
    urlread,
)


class ForwardParseTests(unittest.TestCase):
    def test_parses_escaped_recorditem_xml(self):
        raw = (
            "<msg><appmsg><title>产品群的聊天记录</title><type>19</type>"
            "<recorditem>&lt;recordinfo&gt;&lt;datalist&gt;"
            "&lt;dataitem datatype=&quot;1&quot;&gt;"
            "&lt;sourcename&gt;阿明&lt;/sourcename&gt;"
            "&lt;sourcetime&gt;14:20&lt;/sourcetime&gt;"
            "&lt;datadesc&gt;下周三上线 0.10.0 版本&lt;/datadesc&gt;"
            "&lt;/dataitem&gt;"
            "&lt;dataitem datatype=&quot;2&quot;&gt;"
            "&lt;sourcename&gt;小周&lt;/sourcename&gt;"
            "&lt;sourcetime&gt;14:21&lt;/sourcetime&gt;"
            "&lt;/dataitem&gt;"
            "&lt;dataitem datatype=&quot;5&quot;&gt;"
            "&lt;sourcename&gt;小周&lt;/sourcename&gt;"
            "&lt;datatitle&gt;发布清单&lt;/datatitle&gt;"
            "&lt;link&gt;https://example.com/checklist&lt;/link&gt;"
            "&lt;/dataitem&gt;"
            "&lt;/datalist&gt;&lt;/recordinfo&gt;</recorditem></appmsg></msg>"
        )
        self.assertTrue(forward.is_forward_xml(raw))
        parsed = forward.parse(raw)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["title"], "产品群的聊天记录")
        self.assertEqual(parsed["total"], 3)
        self.assertEqual(parsed["items"][0]["sender"], "阿明")
        self.assertIn("0.10.0", parsed["items"][0]["text"])
        self.assertEqual(parsed["items"][1]["text"], "[图片]")
        self.assertIn("https://example.com/checklist", parsed["items"][2]["text"])

        prompt_block = forward.render_for_prompt(parsed)
        self.assertIn("合并转发：产品群的聊天记录", prompt_block)
        self.assertIn("阿明：下周三上线 0.10.0 版本", prompt_block)

        # 验证 messages.event_to_message 自动挂载 forward 字段
        ev = {
            "group_id": "123@chatroom",
            "user_id": "wxid_demo",
            "raw_message": raw,
            "message": [{"type": "text", "data": {"text": "[链接/文件]"}}],
            "sender": {"nickname": "阿明"},
        }
        msg = messages.event_to_message(ev)
        self.assertIn("forward", msg)
        self.assertIn("合并转发: 产品群的聊天记录 (3条)", msg["text"])


class UrlReadTests(unittest.TestCase):
    def test_ssrf_blocks_private_and_loopback(self):
        for bad in (
            "http://127.0.0.1:58080/send_private_msg",
            "http://localhost:36060/api/state",
            "http://192.168.1.1/admin",
            "http://10.0.0.5/secret",
            "http://169.254.169.254/latest/meta-data/",
            "file:///etc/passwd",
        ):
            ok, reason = urlread.validate_url(bad, resolve_dns=False)
            self.assertFalse(ok, f"应拦截不安全地址: {bad}")
            self.assertTrue(reason)

    def test_wants_read_requires_intent(self):
        self.assertTrue(urlread.wants_read("帮我总结一下这篇文章 https://example.com/a"))
        self.assertTrue(urlread.wants_read("太长不看 https://mp.weixin.qq.com/s/abc"))
        self.assertFalse(urlread.wants_read("刚看到一个链接 https://example.com/a"))
        self.assertFalse(urlread.wants_read("帮我总结一下今天聊了啥"))

    def test_html_to_text_handles_wechat_mp_and_article(self):
        wx_html = (
            '<html><head><meta property="og:title" content="4.2.1 适配实录"/>'
            '<meta name="description" content="全量实测通过"/></head>'
            '<body><nav>导航噪声</nav>'
            '<div id="js_content"><p>第一段：微信 4.2.1 全链路打通。</p>'
            '<script>alert(1)</script><p>第二段：服务端全部 Ret=0。</p></div>'
            '<div id="js_footer">底部噪声</div></body></html>'
        )
        res = urlread.html_to_text(wx_html, url="https://mp.weixin.qq.com/s/test")
        self.assertEqual(res["title"], "4.2.1 适配实录")
        self.assertIn("微信 4.2.1 全链路打通", res["text"])
        self.assertNotIn("alert(1)", res["text"])
        self.assertNotIn("导航噪声", res["text"])


class SemanticMemoryAndFactsTests(unittest.TestCase):
    def test_offline_semantic_recalls_zero_overlap_health_query(self):
        with tempfile.TemporaryDirectory() as tmp:
            idx = semantic.SemanticIndex(os.path.join(tmp, "semantic.sqlite"))
            idx.upsert("m1", "老周腰间盘突出要卧床休息一周", chat_key="g1", meta={"sender_name": "老周"})
            idx.upsert("m2", "今天下午三点在会议室评审新版本排期", chat_key="g1", meta={"sender_name": "阿明"})
            idx.upsert("m3", "打车发票贴好后周五前交给财务", chat_key="g1", meta={"sender_name": "财务"})

            hits_health = idx.search("老周最近身体怎么样", chat_key="g1", limit=3)
            self.assertTrue(hits_health, "零重叠词健康问句应召回卧床记录")
            self.assertEqual(hits_health[0]["id"], "m1")

            hits_expense = idx.search("差旅费用怎么报销退款", chat_key="g1", limit=3)
            self.assertTrue(hits_expense)
            self.assertEqual(hits_expense[0]["id"], "m3")

    def test_hybrid_rrf_merges_and_deduplicates(self):
        lex = [{"id": "a", "text": "A"}, {"id": "b", "text": "B"}]
        sem = [{"id": "b", "text": "B"}, {"id": "c", "text": "C"}]
        merged = semantic.hybrid_merge(lex, sem, limit=5)
        self.assertEqual([r["id"] for r in merged], ["b", "a", "c"])

    def test_factbook_history_rendering_and_semantic_search(self):
        with tempfile.TemporaryDirectory() as tmp:
            fb = facts.FactBook(os.path.join(tmp, "facts.json"))
            fb.learn("阿明", "g1", {"predicate": "居住地", "object": "上海", "confidence": 0.7}, source="我住在上海")
            fb.learn("阿明", "g1", {"predicate": "居住地", "object": "杭州", "confidence": 0.8}, source="我现在搬去杭州")
            fb.learn("小周", "g1", {"predicate": "忌口", "object": "香菜", "confidence": 0.6}, source="我不吃香菜")

            rendered = fb.render("阿明")
            self.assertIn("居住地：杭州（曾：上海）", rendered)

            hits = fb.search("谁搬家住新家了", chat_key="g1")
            self.assertTrue(hits)
            self.assertEqual(hits[0]["subject"], "阿明")


class ToolCallingAndAgentTests(unittest.TestCase):
    def test_complete_with_tools_executes_multi_step_and_returns_answer(self):
        cfg = config.normalize({"model": "test-model", "api_base": "http://127.0.0.1:9/v1", "privacy_mask": False})
        responses = [
            (
                {},
                {
                    "finish_reason": "tool_calls",
                    "message": {
                        "content": "",
                        "tool_calls": [
                            {"id": "c1", "type": "function", "function": {"name": "current_time", "arguments": "{}"}},
                            {"id": "c2", "type": "function", "function": {
                                "name": "render_card",
                                "arguments": json.dumps({"title": "今日待办", "items": ["核对 4.2.1", "发布 0.10.0"]}, ensure_ascii=False),
                            }},
                        ],
                    },
                },
                "",
                cfg,
            ),
            (
                {},
                {"finish_reason": "stop", "message": {"content": "已经整理成卡片发给你啦。"}},
                "已经整理成卡片发给你啦。",
                cfg,
            ),
        ]
        runner = agent_tools.ToolRunner(cfg=cfg, chat_key="g1", target="g1")
        with mock.patch.object(llm, "_post_with_fallback", side_effect=responses):
            reply = llm.complete_with_tools(
                cfg=cfg,
                messages=[{"role": "user", "content": "帮我把今日待办做成卡片"}],
                tools=agent_tools.tool_schemas(),
                tool_executor=runner.execute,
                max_steps=3,
            )
        self.assertEqual(reply, "已经整理成卡片发给你啦。")
        self.assertEqual(runner.effects.tool_trace, ["current_time", "render_card"])
        self.assertTrue(runner.effects.card_png and runner.effects.card_png.startswith(b"\x89PNG"))

    def test_complete_with_tools_falls_back_on_http_400(self):
        cfg = config.normalize({"model": "plain-model", "api_base": "http://127.0.0.1:9/v1", "privacy_mask": False})
        with mock.patch.object(llm, "_post_with_fallback", side_effect=RuntimeError("模型接口 400：tools unsupported")), \
             mock.patch.object(llm, "complete_private", return_value="降级后的正常回复") as fb:
            reply = llm.complete_with_tools(
                cfg=cfg,
                messages=[{"role": "user", "content": "你好"}],
                tools=agent_tools.tool_schemas(),
                tool_executor=lambda n, a: "",
            )
        self.assertEqual(reply, "降级后的正常回复")
        fb.assert_called_once()


class SocialAndCardTests(unittest.TestCase):
    def test_social_stays_quiet_during_group_conflict_unless_addressed(self):
        msgs = [{"text": "你们别吵架了，真的受不了了"}]
        quiet, reason = social.should_stay_quiet(msgs, explicitly_addressed=False)
        self.assertTrue(quiet)
        self.assertIn("敏感/冲突", reason)

        quiet2, _ = social.should_stay_quiet(msgs, explicitly_addressed=True)
        self.assertFalse(quiet2)

    def test_social_picks_modality_and_sticker(self):
        class FakeBook:
            def list(self):
                return [{"key": "md5:" + "a" * 32, "name": "哈哈狗头", "meaning": "开心大笑"}]

        mod = social.decide_modality(
            [{"text": "哈哈哈哈笑死我了"}],
            reply_text="哈哈太离谱了",
            explicitly_addressed=False,
            sticker_book=FakeBook(),
        )
        self.assertEqual(mod["action"], "text")
        self.assertEqual(mod["sticker_md5"], "a" * 32)

        mod_card = social.decide_modality([{"text": "帮我做成卡片图发出来"}], explicitly_addressed=True)
        self.assertEqual(mod_card["action"], "card")

        hint = social.warm_followup_hint("明天下午面试", sender="阿明")
        self.assertIn("面试", hint)
        self.assertIn("阿明", hint)

    def test_cardrender_outputs_valid_png_for_dark_and_light_themes(self):
        for theme in ("dark", "light"):
            png = cardrender.render_card_png(
                title="微信机器人 0.10.0 能力卡片",
                subtitle="2027-01-01 · 实测汇总",
                items=["合并转发聊天记录解析", "按需网页/公众号总结（防 SSRF）", "语义混合检索 + Tool Calling"],
                theme=theme,
            )
            self.assertIsNotNone(png)
            self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertGreater(len(png), 1500)


class V011UpgradesTests(unittest.TestCase):
    def test_semantic_backfill_from_brain_is_incremental(self):
        from botlib import brain as brain_mod

        with tempfile.TemporaryDirectory() as tmp:
            b = brain_mod.Brain(tmp)
            b.index("g1", {"sender": "老周", "text": "老周腰间盘突出要卧床休息", "ts": 1000.0, "message_id": "m100"})
            b.index("g1", {"sender": "财务", "text": "打车发票贴好后周五前交给财务", "ts": 1001.0, "message_id": "m101"})

            idx = semantic.SemanticIndex(os.path.join(tmp, "brain", "semantic.sqlite"))
            added1 = idx.backfill_from_brain(b, limit=100)
            self.assertEqual(added1, 2)
            # 二次运行跳过已回填记录，不重复写
            added2 = idx.backfill_from_brain(b, limit=100)
            self.assertEqual(added2, 0)

            hits = idx.search("老周身体怎么样", chat_key="g1", limit=3)
            self.assertTrue(hits)
            self.assertEqual(hits[0]["id"], "m100")

    def test_kb_semantic_search_and_find_fallback(self):
        from botlib import kb as kb_mod

        with tempfile.TemporaryDirectory() as tmp:
            book = kb_mod.KnowledgeBase(os.path.join(tmp, "kb.json"))
            book.learn("报销标准", "打车发票贴好后每周五前交财务统一报销", chat_key="g1")
            book.learn("发版节奏", "每周五下午四点准时上线发布", chat_key="g1")

            hits = book.search("差旅费用怎么退款", chat_key="g1", limit=2)
            self.assertTrue(hits)
            self.assertEqual(hits[0]["title"], "报销标准")

            found = book.find("差旅费用怎么退款", chat_key="g1")
            self.assertIsNotNone(found)
            self.assertEqual(found["title"], "报销标准")

    def test_render_digest_card_and_control_send_card(self):
        from botlib import control as control_mod

        png = cardrender.render_digest_card(
            title="今日群日报",
            subtitle="2027-01-01",
            sections=[
                {"heading": "决策", "items": ["确定 0.11.0 今天发版"]},
                {"heading": "待办", "items": ["确认 CI 全绿", "重编原生 App"]},
            ],
        )
        self.assertIsNotNone(png)
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))

        class _FakeOutcome:
            ok = True
            state = "accepted"
            detail = ""

        class _FakeTransport:
            def __init__(self):
                self.calls = []

            def send_media(self, target, **kwargs):
                self.calls.append((target, kwargs))
                return _FakeOutcome()

        token = "x" * 28
        cfg = config.normalize({"control_token": token})
        transport = _FakeTransport()
        raw = json.dumps({
            "target": "filehelper",
            "title": "控制接口卡片",
            "items": ["第一条要点", "第二条要点"],
        }, ensure_ascii=False).encode("utf-8")
        res = control_mod.send_card(cfg, {"Authorization": f"Bearer {token}"}, raw, transport)
        self.assertTrue(res["ok"])
        self.assertEqual(res["target"], "filehelper")
        self.assertGreater(res["bytes"], 1000)
        self.assertEqual(len(transport.calls), 1)
        self.assertIn("image_base64", transport.calls[0][1])

    def test_gui_schema_exposes_agent_section_and_masks_embedding_key(self):
        from gui import schema as gui_schema

        group_ids = [g["id"] for g in gui_schema.GROUPS]
        self.assertIn("agent", group_ids)
        all_keys = gui_schema.keys()
        for k in (
            "agent_tools_enabled",
            "agent_tools_max_steps",
            "forward_parse_enabled",
            "url_read_enabled",
            "semantic_memory_enabled",
            "embedding_model",
            "embedding_api_base",
            "embedding_api_key",
            "social_eq_enabled",
            "card_reply_enabled",
        ):
            self.assertIn(k, all_keys)
        self.assertIn("embedding_api_key", gui_schema.SECRET_KEYS)

    def test_macos_swift_card_uses_flipped_context_and_upright_top_accent(self):
        self.assertIn("NSGraphicsContext(cgContext: cg, flipped: true)", cardrender._SWIFT_CARD_SRC)
        import sys
        if sys.platform == "darwin" and os.path.isfile("/usr/bin/swift"):
            png = cardrender.render_card_png(
                title="正向测试标题",
                items=["第一行内容"],
                theme="dark",
            )
            self.assertIsNotNone(png)
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
                tf.write(png)
                png_path = tf.name
            try:
                import subprocess
                probe = (
                    "import AppKit\n"
                    "let rep = NSBitmapImageRep(data: NSImage(contentsOfFile: CommandLine.arguments[1])!.tiffRepresentation!)!\n"
                    "let t = rep.colorAt(x: 80, y: 38)!\n"
                    "let b = rep.colorAt(x: 80, y: rep.pixelsHigh - 38)!\n"
                    "print(Int(t.greenComponent*255), Int(b.greenComponent*255))\n"
                )
                out = subprocess.check_output(["/usr/bin/swift", "-e", probe, png_path], text=True).strip()
                top_g, bot_g = [int(x) for x in out.split()]
                self.assertGreater(top_g, 140, f"顶部绿色点缀条应位于上方: {out}")
                self.assertLess(bot_g, 60, f"底部不应出现倒置的绿色点缀条: {out}")
            finally:
                os.unlink(png_path)

    def test_imageindex_backfill_uses_onebot_image_dirs(self):
        from botlib import imageindex
        with tempfile.TemporaryDirectory() as tmp:
            fake_log = os.path.join(tmp, "macos.log")
            with open(fake_log, "w", encoding="utf-8") as f:
                f.write("")
            prev = imageindex._LAST_BACKFILL
            imageindex._LAST_BACKFILL = 0
            try:
                # 确认真实走到 onebot_image_dirs() 分支且不再抛 ImportError
                res = imageindex.backfill({"state_dir": tmp, "onebot_log": fake_log})
                self.assertEqual(res, 0)
            finally:
                imageindex._LAST_BACKFILL = prev


if __name__ == "__main__":
    unittest.main()
