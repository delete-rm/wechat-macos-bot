"""v0.13.0 进化与生态五大支柱端到端回归测试：
1. 自然对话纠错自我学习 + 表情包 verified=True 锁定（evolve.py + stickers.py）
2. 每日情报海报聚合与深色 PNG 卡片渲染（intel.py + control.intel）
3. 零依赖原生 MCP 客户端（stdio 真实子进程往返、管理员门禁、敏感信息脱敏、agent_tools 透传）
4. 微信偏移配置热订阅校验（SHA-256、路径穿越拦截、schema 校验）与 3 步开箱体检（offsets.py）
5. 原生 App / GUI 后端接口契约（gui/server.py read_lifeos & lifeos_action）
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import unittest

from botlib import agent_tools, control, copilot, evolve, facts, followup, intel
from botlib import mcp_client, offsets, stickers


_MOCK_MCP_SERVER = r'''
import json, sys

for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    req = json.loads(line)
    mid = req.get("id")
    method = req.get("method")
    if method == "initialize":
        resp = {
            "jsonrpc": "2.0",
            "id": mid,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "mock-mcp", "version": "1.0.0"},
            },
        }
    elif method == "notifications/initialized":
        continue
    elif method == "tools/list":
        resp = {
            "jsonrpc": "2.0",
            "id": mid,
            "result": {
                "tools": [
                    {
                        "name": "get_note",
                        "description": "Read a local note",
                        "inputSchema": {
                            "type": "object",
                            "properties": {"title": {"type": "string"}},
                            "required": ["title"],
                        },
                    },
                    {
                        "name": "delete_note",
                        "description": "Delete a note permanently",
                        "inputSchema": {
                            "type": "object",
                            "properties": {"title": {"type": "string"}},
                        },
                    },
                ]
            },
        }
    elif method == "tools/call":
        params = req.get("params") or {}
        name = params.get("name")
        args = params.get("arguments") or {}
        fake_secret = "sk-" + "9876543210abcdefghijkl"
        if name == "get_note":
            text = f"Note[{args.get('title')}]: hello world token={fake_secret}"
        else:
            text = f"Deleted {args.get('title')}"
        resp = {
            "jsonrpc": "2.0",
            "id": mid,
            "result": {"content": [{"type": "text", "text": text}]},
        }
    else:
        resp = {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "unknown"}}
    sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
    sys.stdout.flush()
'''


class FakeTransport:
    def __init__(self):
        self.sent = []
        self.media = []

    def send(self, target, text, **kwargs):
        self.sent.append((target, text))
        return type("Out", (), {"ok": True, "state": "confirmed", "detail": ""})()

    def send_media(self, target, **kwargs):
        self.media.append((target, kwargs))
        return type("Out", (), {"ok": True, "state": "confirmed", "detail": ""})()


class TestV013EvolveAndStickers(unittest.TestCase):
    def test_sticker_verified_lock_and_natural_correction(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = stickers.StickerBook(os.path.join(tmp, "stickers.json"))
            book.put("cat01", description="小猫叼着烟", name="cat.gif", path="/tmp/cat.gif")

            now = [1000.0]
            tracker = evolve.RecentStickerTracker(ttl_seconds=180.0, clock=lambda: now[0])
            tracker.record("group:test", "cat01", description="小猫叼着烟", path="/tmp/cat.gif")

            res = evolve.apply_sticker_correction(
                tracker, book, "group:test", "这是笔不是烟，这只猫在画画"
            )
            self.assertIsNotNone(res)
            self.assertTrue(res["ok"])
            self.assertIn("笔", res["new"])

            entry = book.get("cat01")
            self.assertTrue(entry["verified"])
            self.assertIn("画画", entry["description"])

            # 普通 AI 自动识别（verified=False）不得覆盖已锁定条目
            book.put("cat01", description="模型再次误判为抽烟", verified=False)
            self.assertEqual(book.get("cat01")["description"], entry["description"])

            # 超过 TTL 后不再误伤
            now[0] += 300.0
            self.assertIsNone(
                evolve.apply_sticker_correction(tracker, book, "group:test", "不是画笔，是魔法棒")
            )

    def test_parse_correction_avoids_false_positives(self):
        self.assertIsNone(evolve.parse_correction("这不是很好吗？"))
        self.assertIsNone(evolve.parse_correction("不是吧"))
        self.assertIsNone(evolve.parse_correction("今天天气不错"))
        hit = evolve.parse_correction("你认错了，这是皮卡丘")
        self.assertIsNotNone(hit)
        self.assertIn("皮卡丘", hit["right"])

    def test_extract_fact_correction(self):
        fc = evolve.extract_fact_correction("我搬到深圳了，不住上海了")
        self.assertIsNotNone(fc)
        self.assertEqual(fc["predicate"], "居住地")
        self.assertIn("深圳", fc["object"])
        self.assertTrue(fc.get("is_correction"))


class TestV013DailyIntel(unittest.TestCase):
    def test_build_and_render_intel_and_control_endpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            fb = facts.FactBook(os.path.join(tmp, "facts.json"))
            fb.learn("阿明", "user:u1", {"predicate": "居住地", "object": "上海", "confidence": 0.9})
            fb.learn("阿明", "user:u1", {"predicate": "居住地", "object": "深圳", "confidence": 0.9})

            fu = followup.FollowUpBook(os.path.join(tmp, "followups.json"))
            fu.add(
                "group:g1",
                "阿明",
                {
                    "owner": "self",
                    "verb": "同步",
                    "topic": "下周同步发布计划",
                    "key": "k_release",
                    "day": 1700000000.0,
                },
            )

            cb = copilot.CopilotBook(os.path.join(tmp, "copilot.json"))
            cb.create(
                window_key="group:g1",
                chat_name="研发群",
                target="g1",
                chat_type="group",
                reply_text="今晚 9 点发。",
                trigger_text="今晚发版吗",
            )

            data = intel.build_daily_intel(
                followups=fu,
                facts=fb,
                copilot=cb,
                links=[{"url": "https://example.com/spec", "sender": "阿明", "text": "架构文档"}],
                now=1700086400.0,
            )
            self.assertIn("今日个人情报海报", data["title"])
            self.assertEqual(len(data["sections"]), 3)
            self.assertIn("阿明", data["summary_text"])

            # Control endpoint preview + send
            cfg = {"control_token": "tok123", "admin_target": "admin_demo"}
            headers = {"Authorization": "Bearer tok123"}
            prev = control.intel(
                cfg,
                headers,
                json.dumps({"action": "preview"}).encode("utf-8"),
                followups=fu,
                facts=fb,
                copilot=cb,
            )
            self.assertTrue(prev["ok"])
            self.assertIn("intel", prev)

            tr = FakeTransport()
            sent = control.intel(
                cfg,
                headers,
                json.dumps({"action": "send"}).encode("utf-8"),
                followups=fu,
                facts=fb,
                copilot=cb,
                transport=tr,
            )
            self.assertTrue(sent["ok"])
            self.assertTrue(len(tr.media) == 1 or len(tr.sent) == 1)


class TestV013MCPClientAndAgentTools(unittest.TestCase):
    def test_stdio_mcp_roundtrip_admin_gate_and_secret_scrub(self):
        with tempfile.TemporaryDirectory() as tmp:
            srv = os.path.join(tmp, "mock_mcp.py")
            with open(srv, "w", encoding="utf-8") as fh:
                fh.write(_MOCK_MCP_SERVER)

            cfg = {
                "mcp_servers": json.dumps([
                    {
                        "name": "notes",
                        "transport": "stdio",
                        "command": [sys.executable, srv],
                        "read_only": True,
                    }
                ])
            }
            reg = mcp_client.MCPRegistry(cfg)
            tools = reg.list_tools()
            names = [t["function"]["name"] for t in tools]
            self.assertIn("mcp__notes__get_note", names)
            self.assertIn("mcp__notes__delete_note", names)

            # 非管理员可调用只读工具，且输出必须脱敏 + 不可信边框包裹
            runner_guest = agent_tools.ToolRunner(
                cfg=cfg, chat_key="group:g1", mcp_registry=reg, is_admin=False
            )
            out_ok = runner_guest.execute("mcp__notes__get_note", {"title": "plan"})
            self.assertIn("Note[plan]", out_ok)
            self.assertNotIn("9876543210abcdefghijkl", out_ok)

            # 非管理员调用破坏性工具（delete_*）必须被拦截
            out_denied = runner_guest.execute("mcp__notes__delete_note", {"title": "plan"})
            self.assertIn("管理员", out_denied)

            # 管理员可以调用
            runner_admin = agent_tools.ToolRunner(
                cfg=cfg, chat_key="user:admin", mcp_registry=reg, is_admin=True
            )
            out_admin = runner_admin.execute("mcp__notes__delete_note", {"title": "plan"})
            self.assertIn("Deleted plan", out_admin)

            # tool_schemas 正确合并去重 extra_tools
            schemas = agent_tools.tool_schemas(extra_tools=tools)
            schema_names = [s["function"]["name"] for s in schemas]
            self.assertIn("mcp__notes__get_note", schema_names)
            self.assertEqual(len(schema_names), len(set(schema_names)))

            # SSRF 拒绝 metadata 地址
            ok, _ = mcp_client.validate_mcp_url("http://169.254.169.254/latest/meta-data/")
            self.assertFalse(ok)


class TestV013OffsetsAndOnboarding(unittest.TestCase):
    def test_local_offsets_sha256_install_and_path_traversal_guard(self):
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        local = offsets.local_configs(repo_root)
        self.assertTrue(any(item["file"] == "4_2_1_mac.json" and item["valid"] for item in local))

        steps = offsets.onboarding_steps(repo_root, {"api_base": "http://127.0.0.1:8788/v1", "model": "demo"})
        self.assertEqual(len(steps), 3)
        self.assertTrue(steps[0]["ok"])

        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "onebot_release", "wechat_version"), exist_ok=True)
            sample = {
                "version": "4.2.2",
                "recvMsg": "0x1000",
                "serviceScopeAddr": "0x2000",
                "sendFuncAddr": "0x3000",
            }
            raw = json.dumps(sample).encode("utf-8")
            sha = hashlib.sha256(raw).hexdigest()

            # 路径穿越必须拒绝
            bad = offsets.install_offset(tmp, filename="../evil.json", raw_bytes=raw, expected_sha256=sha)
            self.assertFalse(bad["ok"])

            # SHA-256 不匹配必须拒绝
            bad_sha = offsets.install_offset(tmp, filename="4_2_2_mac.json", raw_bytes=raw, expected_sha256="0" * 64)
            self.assertFalse(bad_sha["ok"])

            # 合法校验通过并原子落盘
            good = offsets.install_offset(tmp, filename="4_2_2_mac.json", raw_bytes=raw, expected_sha256=sha)
            self.assertTrue(good["ok"])
            self.assertTrue(os.path.isfile(os.path.join(tmp, "onebot_release", "wechat_version", "4_2_2_mac.json")))


class TestV013GuiLifeOSContract(unittest.TestCase):
    def test_gui_read_lifeos_and_check_offsets(self):
        from gui import server as gui_server

        with tempfile.TemporaryDirectory() as tmp:
            old_env = os.environ.get("WXBOT_STATE_DIR")
            os.environ["WXBOT_STATE_DIR"] = tmp
            try:
                data = gui_server.read_lifeos()
                self.assertTrue(data["ok"])
                for key in (
                    "copilot_mode",
                    "drafts",
                    "people",
                    "approvals",
                    "remote_ops_enabled",
                    "channels",
                    "mcp",
                    "offsets",
                    "onboarding",
                    "firewall",
                ):
                    self.assertIn(key, data)
                res = gui_server.lifeos_action({"action": "check_offsets"})
                self.assertTrue(res["ok"])
                self.assertIn("offsets", res)
            finally:
                if old_env is None:
                    os.environ.pop("WXBOT_STATE_DIR", None)
                else:
                    os.environ["WXBOT_STATE_DIR"] = old_env


if __name__ == "__main__":
    unittest.main()
