"""微信 4.2.1（build 270627）适配回归测试。

覆盖：
1. 4_2_1_mac.json 结构、关键 R3 / v4_2_1 偏移格式；
2. onebot_release/onebot/script.js 对 4.2.1 与旧版 JSON 的模板渲染与语法检查；
3. gui/deploy.py 对 4.1.15 (270135) 与 4.2.1 (270627) 的双构建支持与拒绝未适配构建；
4. wxbot.sh 按 CFBundleVersion 自动选择 wechat_version 配置及候选 App 探测。
"""

import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from gui import deploy, probe


def _render_go_template(src, data):
    def repl_if(match):
        key, body = match.group(1), match.group(2)
        val = data.get(key, "")
        return body if str(val).strip() else ""

    out = re.sub(
        r"\{\{if \.([A-Za-z0-9_]+)\}\}(.*?)\{\{end\}\}",
        repl_if,
        src,
        flags=re.S,
    )

    def repl_var(match):
        key = match.group(1)
        return str(data[key]) if key in data else "<no value>"

    return re.sub(r"\{\{\.([A-Za-z0-9_]+)\}\}", repl_var, out)


class WeChat421ConfigTests(unittest.TestCase):
    def _load(self, name):
        path = os.path.join(ROOT, "onebot_release", "wechat_version", name)
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)

    def test_421_json_has_required_r3_and_receive_keys(self):
        cfg = self._load("4_2_1_mac.json")
        self.assertEqual(cfg.get("messageLayout"), "v4_2_1")
        self.assertEqual(cfg.get("req2bufLayout"), "v4_1_15")
        self.assertEqual(cfg.get("req2bufSendMode"), "r3")
        self.assertEqual(cfg.get("enableSend"), "true")
        required_hex = (
            "messageFinalizerAddr",
            "sendFuncAddr",
            "buf2RespAddr",
            "blrX8Addr",
            "autoBufferWriteFunc",
            "classAVtable",
            "globalServiceHolder",
            "newSendMsgTaskCtorAddr",
            "newSendMsgTaskVtable",
            "newSendMsgTaskSize",
            "r3ClosureVtable",
            "slot13Addr",
            "operatorNewAddr",
            "stringCtorAddr",
            "serviceScopeAddr",
            "protoParseAddr",
            "startDownloadMedia",
            "downloadImagAddr",
            "uploadImageAddr",
            "cndOnCompleteAddr",
            "uploadGetCallbackWrapperAddr",
            "uploadGetCallbackWrapperFuncAddr",
            "uploadOnCompleteAddr",
            "uploadOnCompleteFuncAddr",
            "downloadFileAddr",
            "downloadVideoAddr",
            "imgClosureVtable",
            "imgTaskCtorAddr",
            "imgTaskVtable",
            "imgTaskSize",
            "appMsgTaskCtorAddr",
            "appMsgTaskVtable",
            "appMsgTaskSize",
            "appMsgOpcode",
            "appAttachTaskCtorAddr",
            "appAttachTaskVtable",
            "appAttachTaskSize",
            "appAttachOpcode",
            "appAttachRespHookAddr",
            "emojiTaskCtorAddr",
            "emojiTaskVtable",
            "emojiTaskSize",
            "emojiOpcode",
            "voiceTaskCtorAddr",
            "voiceTaskVtable",
            "voiceTaskSize",
            "voiceClosureVtable",
            "voiceOpcode",
            "sendPatTaskCtorAddr",
            "sendPatTaskVtable",
            "sendPatTaskSize",
            "sendPatClosureVtable",
            "sendPatOpcode",
            "textRespHookAddr",
            "imgRespHookAddr",
            "appMsgRespHookAddr",
            "emojiRespHookAddr",
            "voiceRespHookAddr",
            "patRespHookAddr",
            "videoTaskCtorAddr",
            "videoTaskVtable",
            "videoTaskSize",
            "videoOpcode",
            "videoRespHookAddr",
        )
        self.assertEqual(cfg.get("r3VideoSend"), "true")
        self.assertEqual(cfg.get("videoUrl"), "/cgi-bin/micromsg-bin/uploadvideo")
        self.assertEqual(cfg.get("r3ImgSend"), "true")
        self.assertEqual(cfg.get("imgUrl"), "/cgi-bin/micromsg-bin/uploadmsgimg")
        self.assertEqual(cfg.get("r3AppMsgSend"), "true")
        self.assertEqual(cfg.get("appmsgUrl"), "/cgi-bin/micromsg-bin/sendappmsg")
        self.assertEqual(cfg.get("emojiUrl"), "/cgi-bin/micromsg-bin/sendemoji")
        self.assertEqual(cfg.get("r3VoiceSend"), "true")
        self.assertEqual(cfg.get("voiceUrl"), "/cgi-bin/micromsg-bin/uploadvoice")
        self.assertEqual(cfg.get("r3PatSend"), "true")
        self.assertEqual(cfg.get("sendPatUrl"), "/cgi-bin/micromsg-bin/sendpat")
        for key in required_hex:
            val = cfg.get(key, "")
            self.assertRegex(val, r"^0x[0-9a-fA-F]+$", f"{key} 应为十六进制偏移: {val!r}")

    def test_script_js_renders_cleanly_for_all_supported_configs(self):
        script_path = os.path.join(ROOT, "onebot_release", "onebot", "script.js")
        with open(script_path, encoding="utf-8") as fh:
            tmpl = fh.read()
        _fallback_node = os.path.expanduser("~/tools/nodejs/bin/node")
        node = shutil.which("node") or (
            _fallback_node if os.path.isfile(_fallback_node) else ""
        )
        for name in ("4_2_1_mac.json", "4_1_15_55_r3.json", "4_2_0_12_mac.json", "4_1_10_53_mac.json"):
            with self.subTest(config=name):
                cfg = self._load(name)
                rendered = _render_go_template(tmpl, cfg)
                self.assertEqual(re.findall(r"\{\{.*?\}\}", rendered), [])
                # 关键地址初始化里不得出现非法 <no value>
                self.assertNotIn("baseAddr.add(<no value>)", rendered)
                if name == "4_2_1_mac.json":
                    self.assertIn("function r3DetectSelfWxid()", rendered)
                    self.assertIn("function r3PatchAppMsgSender(", rendered)
                    self.assertIn("function r3PatchVoiceSender(", rendered)
                    self.assertIn("function r3PatchVideoSender(", rendered)
                    self.assertIn("function r3SendVideoMessage(", rendered)
                    self.assertIn("function r3StartRespProbes()", rendered)
                    self.assertIn("跳过 slot13 捕获 hook（零空转）", rendered)
                    self.assertIn("if (isMessageLayout421 && r3State.seed) return;", rendered)
                if node:
                    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as tf:
                        tf.write(rendered)
                        tmp_path = tf.name
                    try:
                        res = subprocess.run(
                            [node, "--check", tmp_path],
                            capture_output=True,
                            text=True,
                            timeout=10,
                        )
                        self.assertEqual(res.returncode, 0, res.stderr)
                    finally:
                        os.unlink(tmp_path)


class Deploy421SupportTests(unittest.TestCase):
    def test_supported_builds_include_415_and_421(self):
        self.assertIn("270135", deploy.SUPPORTED_BUILDS)
        self.assertIn("270627", deploy.SUPPORTED_BUILDS)
        self.assertEqual(deploy.SUPPORTED_BUILDS["270135"]["config"], "4_1_15_55_r3.json")
        self.assertEqual(deploy.SUPPORTED_BUILDS["270627"]["config"], "4_2_1_mac.json")
        text = deploy.supported_builds_text()
        self.assertIn("4.1.15", text)
        self.assertIn("270135", text)
        self.assertIn("4.2.1", text)
        self.assertIn("270627", text)

    def test_source_info_accepts_421_and_415_and_rejects_270115(self):
        with mock.patch("os.path.isdir", return_value=True), mock.patch.object(
            deploy, "_dmg_path", return_value=""
        ):
            with mock.patch.object(deploy, "_plist", return_value="270627"):
                info = deploy._source_info()
                self.assertTrue(info["ok"])
                self.assertIn("4.2.1", info["detail"])
                self.assertIn("270627", info["detail"])

            with mock.patch.object(deploy, "_plist", return_value="270135"):
                info = deploy._source_info()
                self.assertTrue(info["ok"])
                self.assertIn("4.1.15", info["detail"])

            with mock.patch.object(deploy, "_plist", return_value="270115"):
                info = deploy._source_info()
                self.assertFalse(info["ok"])
                self.assertIn("270115", info["detail"])
                self.assertIn("270627", info["detail"])

    def test_make_patched_app_rejects_unsupported_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_app = os.path.join(tmp, "WeChat.app")
            os.makedirs(os.path.join(fake_app, "Contents"))
            with open(os.path.join(fake_app, "Contents", "Info.plist"), "wb") as fh:
                plistlib.dump({"CFBundleVersion": "270115"}, fh)
            result = deploy.make_patched_app(source=fake_app)
            self.assertFalse(result["ok"])
            self.assertEqual(result.get("build"), "270115")
            self.assertIn("270627", result["message"])

    def test_patched_app_prefers_running_gadget_instance(self):
        with mock.patch.object(
            deploy, "_running_patched_app", return_value="/Users/demo/Applications/WeChat-421.app"
        ):
            self.assertEqual(deploy._patched_app(), "/Users/demo/Applications/WeChat-421.app")

    def test_probe_candidates_include_wechat_421(self):
        self.assertIn("~/Applications/WeChat-421.app", probe.APP_CANDIDATES)


@unittest.skipIf(sys.platform != "darwin", "wxbot.sh 仅在 macOS 上测试")
class WxbotScript421Tests(unittest.TestCase):
    def _extract_wechat_conf_fn(self):
        with open(os.path.join(ROOT, "wxbot.sh"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("$HOME/Applications/WeChat-421.app", text)
        match = re.search(r"wechat_conf_for_app\(\)\s*\{.*?\n\}", text, flags=re.S)
        self.assertIsNotNone(match, "wxbot.sh 缺少 wechat_conf_for_app()")
        return match.group(0)

    def _run_conf_lookup(self, fn_src, build):
        with tempfile.TemporaryDirectory() as tmp:
            fake_app = os.path.join(tmp, "FakeWeChat.app")
            os.makedirs(os.path.join(fake_app, "Contents"))
            with open(os.path.join(fake_app, "Contents", "Info.plist"), "wb") as fh:
                plistlib.dump({"CFBundleVersion": build}, fh)
            script = f'ROOT="{ROOT}"\n{fn_src}\nwechat_conf_for_app "{fake_app}"\n'
            return subprocess.run(
                ["/bin/bash", "-c", script],
                capture_output=True,
                text=True,
                timeout=10,
            )

    def test_wechat_conf_for_app_selects_expected_json(self):
        fn_src = self._extract_wechat_conf_fn()

        r421 = self._run_conf_lookup(fn_src, "270627")
        self.assertEqual(r421.returncode, 0, r421.stderr)
        self.assertTrue(r421.stdout.strip().endswith("4_2_1_mac.json"), r421.stdout)

        r415 = self._run_conf_lookup(fn_src, "270135")
        self.assertEqual(r415.returncode, 0, r415.stderr)
        self.assertTrue(r415.stdout.strip().endswith("4_1_15_55_r3.json"), r415.stdout)

        rbad = self._run_conf_lookup(fn_src, "270115")
        self.assertNotEqual(rbad.returncode, 0)

    def test_wxbot_checks_established_link_and_trailing_slash_image_path(self):
        with open(os.path.join(ROOT, "wxbot.sh"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("-image_path \"${IMG_DIR%/}/\"", text)
        self.assertIn("僵尸连接", text)
        self.assertIn("$HOME/tools/ffmpeg", text)

    def test_botctl_flags_zombie_onebot_without_27042_link(self):
        import botctl
        fake_listen = mock.MagicMock(returncode=0, stdout="74059\n")
        fake_no_est = mock.MagicMock(returncode=0, stdout="")
        with mock.patch("subprocess.run", side_effect=[fake_listen, fake_no_est]), mock.patch.object(
            botctl, "_listening", return_value=True
        ):
            rows = dict(botctl._macos_chain_status({"onebot": "http://127.0.0.1:58080"}))
        self.assertFalse(rows["OneBot"]["ok"])
        self.assertIn("僵尸连接", rows["OneBot"]["text"])

    def test_voiceout_ffmpeg_binary_falls_back_to_common_install_paths(self):
        from botlib import voiceout

        with tempfile.TemporaryDirectory() as tmp:
            fake_home = tmp
            fake_bin = os.path.join(fake_home, "tools", "ffmpeg", "ffmpeg")
            os.makedirs(os.path.dirname(fake_bin))
            with open(fake_bin, "w", encoding="utf-8") as fh:
                fh.write("#!/bin/sh\n")
            os.chmod(fake_bin, 0o755)
            with mock.patch("shutil.which", return_value=None), mock.patch(
                "os.path.expanduser", return_value=fake_home
            ):
                found = voiceout.ffmpeg_binary()
            self.assertTrue(
                found == fake_bin or found.endswith("/ffmpeg"),
                f"未探测到兜底 ffmpeg: {found!r}",
            )


if __name__ == "__main__":
    unittest.main()
