"""v0.12.0 个人数字外脑（Life OS）全链路测试：影子副驾、私人记忆图谱、随身 Mac 远程指挥台与多通道适配层。"""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from botlib import cardrender, channel, config as cfg_mod, control, copilot, crm, facts, followup, remote_ops, semantic
from botlib.transport import SendOutcome
from gui import schema as gui_schema


class _DummyTransport:
    def __init__(self):
        self.sent = []
        self.media = []

    def send(self, target, text, **kwargs):
        self.sent.append((target, text, kwargs))
        return SendOutcome(True, "ok", "sent")

    def send_media(self, target, **kwargs):
        self.media.append((target, kwargs))
        return SendOutcome(True, "ok", "media-sent")


class ShadowCopilotTests(unittest.TestCase):
    def test_should_intercept_respects_mode_and_never_blocks_admin_private(self):
        cfg = {
            "copilot_mode": "all",
            "admin_target": "wxid_admin_sample",
        }
        self.assertFalse(
            copilot.should_intercept(cfg, window_key="user:wxid_admin_sample", target="wxid_admin_sample", chat_type="private")
        )
        self.assertTrue(
            copilot.should_intercept(cfg, window_key="group:123@chatroom", target="123@chatroom", chat_type="group")
        )

        cfg_list = {"copilot_mode": "list", "copilot_chats": "123@chatroom, wxid_vip"}
        self.assertTrue(copilot.should_intercept(cfg_list, target="123@chatroom", chat_type="group"))
        self.assertFalse(copilot.should_intercept(cfg_list, target="999@chatroom", chat_type="group"))

    def test_draft_lifecycle_approve_reject_and_control_endpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = [1000.0]
            book = copilot.CopilotBook(os.path.join(tmp, "copilot_drafts.json"), clock=lambda: now[0])
            d1 = book.create(
                window_key="group:100@chatroom",
                target="100@chatroom",
                chat_type="group",
                chat_name="研发群",
                reply_text="我们已经定位到根因了。明天上午 10 点前发补丁，顺便把回归测试补齐。",
                trigger_text="这个 bug 什么时候修好？",
                at_list=["wxid_member"],
            )
            self.assertEqual(d1["id"], "D1")
            self.assertGreaterEqual(len(d1["variants"]), 2)
            self.assertIn("[影子副驾 #D1]", copilot.format_admin_preview(d1))

            sent = []
            res = book.approve(
                "D1",
                variant_index=1,
                send_fn=lambda tgt, body, at_list=None, chat_type="private": (
                    sent.append((tgt, body, at_list)),
                    SendOutcome(True, "ok"),
                )[1],
            )
            self.assertTrue(res["ok"])
            self.assertEqual(sent[0][0], "100@chatroom")
            self.assertEqual(sent[0][1], d1["variants"][1]["text"])
            # 不可重复批准
            dup = book.approve("D1")
            self.assertFalse(dup["ok"])

            # 走 /control/copilot 鉴权与驳回
            d2 = book.create(
                window_key="user:wxid_friend",
                target="wxid_friend",
                chat_type="private",
                chat_name="阿明",
                reply_text="周末去爬山吗",
            )
            token = "t" * 32
            headers = {"Authorization": f"Bearer {token}"}
            cfg = {"control_token": token, "state_dir": tmp}
            listed = control.copilot(cfg, headers, b'{"action":"list"}', book)
            self.assertEqual(len(listed["items"]), 1)
            self.assertEqual(listed["items"][0]["id"], d2["id"])
            rejected = control.copilot(cfg, headers, json.dumps({"action": "reject", "id": d2["id"]}).encode(), book)
            self.assertTrue(rejected["ok"])
            self.assertEqual(book.list(status="pending"), [])

    def test_parse_admin_commands(self):
        self.assertEqual(copilot.parse_admin_command("草稿"), {"action": "list"})
        self.assertEqual(
            copilot.parse_admin_command("发送 D3 2"),
            {"action": "approve", "id": "D3", "variant_index": 1, "custom_text": ""},
        )
        self.assertEqual(
            copilot.parse_admin_command("发送 D3 改成 好的我马上看"),
            {"action": "approve", "id": "D3", "variant_index": 0, "custom_text": "好的我马上看"},
        )
        self.assertEqual(copilot.parse_admin_command("忽略 D3"), {"action": "reject", "id": "D3"})


class PersonalCRMTests(unittest.TestCase):
    def test_person_card_aggregates_facts_changes_promises_and_renders_png(self):
        with tempfile.TemporaryDirectory() as tmp:
            fb = facts.FactBook(os.path.join(tmp, "facts.json"))
            fb.learn("阿明", "user:aming", {"predicate": "居住地", "object": "上海"}, source="我住在上海")
            fb.learn("阿明", "user:aming", {"predicate": "居住地", "object": "杭州"}, source="我现在搬到杭州")
            fb.learn("阿明", "user:aming", {"predicate": "忌口", "object": "香菜"}, source="我不吃香菜")

            fup = followup.FollowUpBook(os.path.join(tmp, "followups.json"))
            fup.add(
                "user:aming",
                "阿明",
                {"owner": "other", "verb": "报价", "topic": "发最新报价单", "key": "k1", "day": 2000.0},
                chat_name="阿明",
            )
            fup.add(
                "user:aming",
                "阿明",
                {"owner": "me", "verb": "合同", "topic": "把合同发给阿明确认", "key": "k2", "day": 1800.0},
                chat_name="阿明",
            )

            sem = semantic.SemanticIndex(os.path.join(tmp, "semantic.sqlite"))
            sem.upsert("m1", "阿明说最近胃不太舒服少喝冰美式", chat_key="user:aming", ts=1500.0)

            card = crm.build_person_card("阿明", facts=fb, followups=fup, semantic=sem, now=1900.0)
            self.assertEqual(card["person"], "阿明")
            self.assertTrue(any("上海 → 杭州" in c for c in card["changes"]))
            self.assertEqual(len(card["they_promised"]), 1)
            self.assertEqual(len(card["i_promised"]), 1)
            self.assertIn("聊前小纸条", card["whisper"])
            self.assertIn("香菜", card["whisper"])

            people = crm.list_people(facts=fb, followups=fup)
            self.assertEqual(people[0]["person"], "阿明")
            self.assertEqual(people[0]["commitments_count"], 2)

            sections = crm.render_person_digest_sections(card)
            png = cardrender.render_digest_card(title="人物记忆卡片 · 阿明", sections=sections)
            if png is not None:
                self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))

            # /control/crm 鉴权测试
            token = "c" * 32
            headers = {"Authorization": f"Bearer {token}"}
            res = control.crm({"control_token": token}, headers, b'{"action":"card","person":"\xe9\x98\xbf\xe6\x98\x8e"}', facts=fb, followups=fup, semantic=sem)
            self.assertTrue(res["ok"])
            self.assertIn("阿明", res["text"])


class RemoteOpsTests(unittest.TestCase):
    def test_safe_path_blocks_traversal_and_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            safe_doc = os.path.join(tmp, "Q1_report.pdf")
            env_file = os.path.join(tmp, ".env")
            pem_file = os.path.join(tmp, "server.pem")
            ssh_dir = os.path.join(tmp, ".ssh")
            os.makedirs(ssh_dir, exist_ok=True)
            ssh_key = os.path.join(ssh_dir, "id_rsa")
            for p in (safe_doc, env_file, pem_file, ssh_key):
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write("demo")

            ok, real = remote_ops.is_safe_path(safe_doc, [tmp])
            self.assertTrue(ok)
            self.assertEqual(real, os.path.realpath(safe_doc))
            self.assertFalse(remote_ops.is_safe_path(env_file, [tmp])[0])
            self.assertFalse(remote_ops.is_safe_path(pem_file, [tmp])[0])
            self.assertFalse(remote_ops.is_safe_path(ssh_key, [tmp])[0])
            self.assertFalse(remote_ops.is_safe_path("/etc/passwd", [tmp])[0])

            hits = remote_ops.find_files({"remote_ops_roots": tmp}, "report")
            self.assertEqual([h["name"] for h in hits], ["Q1_report.pdf"])
            self.assertEqual(remote_ops.find_files({"remote_ops_roots": tmp}, "env"), [])

    def test_two_phase_approval_and_control_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = os.path.join(tmp, "budget_2027.txt")
            with open(doc, "w", encoding="utf-8") as fh:
                fh.write("Q1 budget approved")

            now = [5000.0]
            approvals = remote_ops.ApprovalBook(os.path.join(tmp, "remote_approvals.json"), clock=lambda: now[0])
            transport = _DummyTransport()
            token = "r" * 32
            headers = {"Authorization": f"Bearer {token}"}

            # 默认关闭必须返回 403
            with self.assertRaises(control.ControlError) as ctx:
                control.remote({"control_token": token, "remote_ops_enabled": False}, headers, b'{"action":"status"}')
            self.assertEqual(ctx.exception.status, 403)

            cfg = {
                "control_token": token,
                "remote_ops_enabled": True,
                "remote_ops_roots": tmp,
                "admin_target": "wxid_admin_sample",
                "state_dir": tmp,
            }
            req_res = control.remote(
                cfg,
                headers,
                json.dumps({"action": "request_send_file", "query": "budget_2027", "actor": "admin"}).encode(),
                approvals=approvals,
                transport=transport,
            )
            self.assertTrue(req_res["ok"])
            tid = req_res["ticket"]["id"]
            self.assertEqual(tid, "R1")
            self.assertEqual(len(transport.media), 0)  # 未确认前绝不发送

            # 其他人不能越权确认
            bad_actor = approvals.confirm(tid, actor="intruder")
            self.assertFalse(bad_actor["ok"])

            # 正确管理员确认后执行发送
            conf_res = control.remote(
                cfg,
                headers,
                json.dumps({"action": "confirm", "id": tid, "actor": "admin"}).encode(),
                approvals=approvals,
                transport=transport,
            )
            self.assertTrue(conf_res["ok"])
            self.assertEqual(len(transport.media), 1)
            self.assertEqual(transport.media[0][0], "wxid_admin_sample")

            # 日志脱敏（动态拼接避免源码命中发布门禁的密钥字面量扫描）
            fake_key = "sk-" + "1234567890" + "abcdef123456"
            log_dir = os.path.join(tmp, "state")
            os.makedirs(log_dir, exist_ok=True)
            with open(os.path.join(log_dir, "bot.log"), "w", encoding="utf-8") as fh:
                fh.write(f"api_key={fake_key}\nok line\n")
            scrubbed = remote_ops.tail_bot_log(cfg, lines=5)
            self.assertNotIn(fake_key, scrubbed)
            self.assertIn("[REDACTED]", scrubbed)


class ChannelHubAndSchemaTests(unittest.TestCase):
    def test_channel_hub_ingests_external_event_into_shared_local_brain(self):
        with tempfile.TemporaryDirectory() as tmp:
            fb = facts.FactBook(os.path.join(tmp, "facts.json"))
            sem = semantic.SemanticIndex(os.path.join(tmp, "semantic.sqlite"))
            transport = _DummyTransport()
            hub = channel.ChannelHub(semantic=sem, facts=fb)
            hub.register(channel.OneBotChannelAdapter(transport))

            # 从外部通道（如 iMessage）投递事件进入同一套本地记忆大脑
            token = "h" * 32
            headers = {"Authorization": f"Bearer {token}"}
            res = control.channels(
                {"control_token": token},
                headers,
                json.dumps({
                    "action": "ingest",
                    "channel": "imessage",
                    "event": {
                        "chat_id": "alice_imsg",
                        "sender_id": "alice_imsg",
                        "sender_name": "Alice",
                        "text": "我现在搬到深圳了",
                    },
                }).encode("utf-8"),
                hub=hub,
            )
            self.assertTrue(res["ok"])
            self.assertTrue(res["recorded"]["semantic"])
            self.assertTrue(res["recorded"]["fact"])
            self.assertEqual(res["event"]["window_key"], "imessage:user:alice_imsg")

            # CRM 立刻能查到跨通道写入的事实
            card = crm.build_person_card("Alice", facts=fb, semantic=sem)
            self.assertTrue(any(f["predicate"] == "居住地" and "深圳" in f["object"] for f in card["facts"]))

            st = control.channels({"control_token": token}, headers, b'{"action":"status"}', hub=hub)
            names = {c["channel"] for c in st["channels"]}
            self.assertIn("wechat", names)
            self.assertIn("imessage", names)

    def test_gui_schema_and_config_expose_lifeos_controls(self):
        group_ids = [g["id"] for g in gui_schema.GROUPS]
        self.assertIn("lifeos", group_ids)
        keys = gui_schema.keys()
        for k in (
            "copilot_mode",
            "copilot_chats",
            "copilot_notify_admin",
            "crm_whisper_enabled",
            "remote_ops_enabled",
            "remote_ops_roots",
        ):
            self.assertIn(k, keys)
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = os.path.join(tmp, "bot_config.json")
            with open(cfg_path, "w", encoding="utf-8") as fh:
                json.dump({"copilot_mode": "invalid_value", "remote_ops_enabled": True}, fh)
            loaded = cfg_mod.load(cfg_path)
            self.assertEqual(loaded["copilot_mode"], "off")
            self.assertTrue(loaded["remote_ops_enabled"])

    def test_bot_has_no_code_after_main_guard_and_no_undefined_globals(self):
        import ast
        import builtins

        bot_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "bot.py")
        with open(bot_path, encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), bot_path)

        # 1. if __name__ == "__main__" 必须是模块最后一条顶层语句，避免运行主入口时漏执行后置定义
        main_idx = None
        for idx, node in enumerate(tree.body):
            if (
                isinstance(node, ast.If)
                and isinstance(node.test, ast.Compare)
                and isinstance(node.test.left, ast.Name)
                and node.test.left.id == "__name__"
            ):
                main_idx = idx
        self.assertIsNotNone(main_idx)
        self.assertEqual(main_idx, len(tree.body) - 1, "if __name__ == '__main__' 之后不能再定义顶层常量或函数")

        # 2. 顶层函数内引用的全局符号必须都在模块顶层已定义（防止 media_mod 这类遗漏导入）
        top_defs = set(dir(builtins)) | {"__file__", "__name__", "__package__", "__spec__", "__doc__"}
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                top_defs.add(node.name)
            elif isinstance(node, ast.Import):
                for a in node.names:
                    top_defs.add(a.asname or a.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                for a in node.names:
                    top_defs.add(a.asname or a.name)
            elif isinstance(node, ast.Assign):
                for t in node.targets:
                    for n in ast.walk(t):
                        if isinstance(n, ast.Name):
                            top_defs.add(n.id)
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                top_defs.add(node.target.id)
            elif isinstance(node, ast.Try):
                for sub in node.body + node.handlers + node.orelse + node.finalbody:
                    for n in ast.walk(sub):
                        if isinstance(n, (ast.Import, ast.ImportFrom)):
                            for a in n.names:
                                top_defs.add(a.asname or a.name.split(".")[0])
                        elif isinstance(n, ast.Assign):
                            for t in n.targets:
                                if isinstance(t, ast.Name):
                                    top_defs.add(t.id)

        missing = []
        for node in tree.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            local_defs = {a.arg for a in node.args.posonlyargs + node.args.args + node.args.kwonlyargs}
            if node.args.vararg:
                local_defs.add(node.args.vararg.arg)
            if node.args.kwarg:
                local_defs.add(node.args.kwarg.arg)
            for sub in ast.walk(node):
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and sub is not node:
                    local_defs.add(sub.name)
                    if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        for a in sub.args.posonlyargs + sub.args.args + sub.args.kwonlyargs:
                            local_defs.add(a.arg)
                        if sub.args.vararg:
                            local_defs.add(sub.args.vararg.arg)
                        if sub.args.kwarg:
                            local_defs.add(sub.args.kwarg.arg)
                elif isinstance(sub, ast.Name) and isinstance(sub.ctx, (ast.Store, ast.Del)):
                    local_defs.add(sub.id)
                elif isinstance(sub, ast.ExceptHandler) and sub.name:
                    local_defs.add(sub.name)
                elif isinstance(sub, ast.Import):
                    for a in sub.names:
                        local_defs.add(a.asname or a.name.split(".")[0])
                elif isinstance(sub, ast.ImportFrom):
                    for a in sub.names:
                        local_defs.add(a.asname or a.name)
                elif isinstance(sub, ast.Lambda):
                    for a in sub.args.posonlyargs + sub.args.args + sub.args.kwonlyargs:
                        local_defs.add(a.arg)
            for sub in ast.walk(node):
                if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load):
                    if sub.id not in local_defs and sub.id not in top_defs:
                        missing.append((sub.lineno, node.name, sub.id))
        self.assertEqual(missing, [], f"bot.py 存在未定义全局符号: {missing}")

    def test_prepare_sticker_builds_white_bg_grid_for_animated_gif(self):
        from botlib import vision

        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "anim.gif")
            try:
                from PIL import Image
                frames = [Image.new("RGBA", (32, 32), (i * 60, 120, 200, 255)) for i in range(4)]
                frames[0].save(p, save_all=True, append_images=frames[1:], duration=100, loop=0)
            except ImportError:
                header = b"GIF89a\x02\x00\x02\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff"
                frame = b"\x21\xf9\x04\x04\x0a\x00\x00\x00\x2c\x00\x00\x00\x00\x02\x00\x02\x00\x00\x02\x02\x44\x01\x00"
                with open(p, "wb") as fh:
                    fh.write(header + frame * 4 + b"\x3b")
            data, mtype, meta = vision.prepare_sticker(p)
            self.assertIsNotNone(data)
            self.assertEqual(mtype, "image/jpeg")
            self.assertTrue(data.startswith(b"\xff\xd8\xff"))
            self.assertGreaterEqual(meta.get("frames", 1), 1)
            if meta.get("frames", 1) >= 2:
                self.assertTrue(meta.get("is_grid"))

            # 坏 GIF 文件不得触发 prepare <-> prepare_sticker 无限递归
            bad = os.path.join(tmp, "corrupt.gif")
            with open(bad, "wb") as fh:
                fh.write(b"GIF89aCORRUPT_NOT_AN_IMAGE")
            bdata, _btype = vision.prepare(bad)
            self.assertIsNone(bdata)


if __name__ == "__main__":
    unittest.main()
