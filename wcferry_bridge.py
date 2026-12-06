"""Windows 通道：wcferry ↔ OneBot 11 桥。

为什么是「桥」而不是重写 bot：bot.py 只依赖两样东西——

  1. 进来的事件：OneBot 11 的 JSON，带 `X-Signature: sha1=HMAC-SHA1(body, token)`
  2. 出去的发送：`POST /send_private_msg`、`/send_group_msg`

所以 Windows 端只要把 wcferry 的消息翻成 (1)，再把 (2) 落到 wcferry 的
`send_text/send_image/...` 上，bot.py、会话、记忆、多模态、GUI 全部原样可用。
macOS 的 Frida/onebot 链路一行都不用改。

硬限制（先读再装）：
  * wcferry 主仓库已归档，最后版本对应 **微信 3.9.12.51**，不支持 4.x。
  * 它通过 `wcf.exe` 子进程注入 32 位 spy.dll，所以 Python 用 64 位也可以，
    但微信必须是 32 位 3.9.12.51，且注入前要退出已登录的微信。

用法：

    python wcferry_bridge.py --token MuseBot

    # 只做协议自检，不连微信
    python wcferry_bridge.py --check
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import queue
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from botlib import netutil  # noqa: E402
from botlib import wcferry_protocol as proto  # noqa: E402
from botlib import console_io  # noqa: E402
from botlib import version as version_mod  # noqa: E402

# Windows 控制台默认 cp936，日志里的中文会抛 UnicodeEncodeError。
console_io.utf8_stdio()

DEFAULT_PORT = 58080
DEFAULT_BOT = "http://127.0.0.1:36060"
MAX_BODY_BYTES = 16 * 1024 * 1024
# 媒体下载的并行度。wcferry 的 RPC 由 _rpc_lock 串行，这里并行只是为了让
# "后到的文字"不被前面的图片卡住（见 _deliver_loop）。
MEDIA_WORKERS = 3
# 一条消息为下载最多等多久。超时就按占位符先发，不让人对着空气等。
MEDIA_WAIT_SECONDS = 20.0


_IMAGE_MAGIC = (
    b"\x89PNG\r\n\x1a\n",
    b"\xff\xd8\xff",
    b"GIF87a",
    b"GIF89a",
    b"BM",
)


def _is_image_file(path):
    """这个路径是不是一张能直接解码的图。

    只看文件头，不信扩展名：wcferry 的图片缓存有 `.dat`/`.tmp`/无后缀
    各种形态，扩展名完全不可靠。
    """
    value = str(path or "").strip()
    if not value or not os.path.isfile(value):
        return False
    try:
        if os.path.getsize(value) < 12:
            return False
        with open(value, "rb") as handle:
            head = handle.read(16)
    except OSError:
        return False
    if any(head.startswith(magic) for magic in _IMAGE_MAGIC):
        return True
    return head[:4] == b"RIFF" and head[8:12] == b"WEBP"


def default_state_dir():
    """bot 的 state_dir 在哪，桥就把联系人/表情缓存写到哪。

    只读 `state_dir` 这一个键，不读、不打印 api_key / wxid 之类的字段：
    表情缓存和通讯录必须落在 bot 真正读取的目录，否则表情理解会静默失效。
    """
    value = str(os.environ.get("WXBOT_STATE_DIR") or "").strip()
    config_path = os.environ.get("WXBOT_CONFIG") or os.path.join(ROOT, "bot_config.json")
    if not value:
        try:
            with open(config_path, encoding="utf-8") as handle:
                value = str(json.load(handle).get("state_dir") or "").strip()
        except (OSError, ValueError, AttributeError):
            value = ""
    if not value:
        # 和 botlib.instance.state_dir 保持同一个默认：运行数据集中到 state/。
        path = os.path.join(ROOT, "state")
        os.makedirs(path, exist_ok=True)
        return path
    # 相对路径按配置文件所在目录解析，和 botlib.config.normalize(base_dir=...)
    # 一致。用 ROOT 解析会在 WXBOT_CONFIG 指向别处时把缓存写到错误目录。
    base = os.path.dirname(os.path.abspath(config_path))
    return value if os.path.isabs(value) else os.path.join(base, value)


def log(*parts):
    print(time.strftime("%H:%M:%S"), *parts, flush=True)


class BridgeError(Exception):
    pass


class WcfBridge:
    """把 wcferry 的收发包装成 bot 需要的样子。"""

    def __init__(self, token, bot_url, state_dir, download_dir="", ocr=False,
                 download_voice=True, download_video=False, event_token=""):
        self.token = str(token or "")
        # 事件签名和发送鉴权可以用不同令牌（bot 的 event_token / token）。
        # 留空则和 token 一致，和老配置兼容。
        self.event_token = str(event_token or self.token)
        self.bot_url = str(bot_url).rstrip("/")
        self.state_dir = state_dir or ROOT
        self.download_dir = download_dir or os.path.join(self.state_dir, "wcferry_media")
        self.ocr = bool(ocr)
        self.download_voice = bool(download_voice)
        self.download_video = bool(download_video)
        self.wcf = None
        self.self_wxid = ""
        self.online = False
        self._send_lock = threading.Lock()
        # wcferry 的 RPC 走一条 cmd socket，并发调用会把响应串掉。
        # 下载和发送都必须在同一把锁里排队。
        self._rpc_lock = threading.Lock()
        self._last_event_at = 0.0
        self._event_count = 0
        self._dropped = 0
        self._error = ""
        # 事件按到达顺序排队，媒体下载在别的线程里做，但投递顺序保持不变。
        # 原实现把图片丢进一个队列、文字直接 POST，结果「先发图后发字」到 bot
        # 那边会变成「字在前、图在后」，模型看到的是两句不相干的话。
        self._deliver = queue.Queue()
        self._deliver_worker = None
        self._media_pool = None
        self._pending_lock = threading.Lock()
        self._contacts_thread = None
        self.media_wait = MEDIA_WAIT_SECONDS
        # 优雅退出开关：GUI 停止时会先请求 /shutdown，而不是直接 taskkill。
        # 直接杀进程会跳过 wcferry 的 cleanup()，注入进微信的 spy.dll 和
        # wcf.exe 都留在原地，下次启动容易卡在「已注入但连不上」。
        self._stop = threading.Event()

    # ------------------------------------------------------------ 生命周期

    def connect(self, block=True):
        from wcferry import Wcf  # 延迟导入：--check 在没装 wcferry 的机器上也能跑

        os.makedirs(self.download_dir, exist_ok=True)
        log("[wcferry] 启动/连接注入器…")
        self.wcf = Wcf(block=block)
        self.online = bool(self.wcf.is_login())
        if self.online:
            self.self_wxid = self.wcf.get_self_wxid()
            log("[wcferry] 已登录:", self.self_wxid)
        else:
            log("[wcferry] 尚未登录（请在弹出的微信里扫码）")
        return self.online

    def _wait_login(self, interval=2.0):
        """`--no-block` 起服务后，扫码成功也要自己接上，不然用户以为桥坏了。"""
        if self.wcf is None:
            return
        while not self._stop.is_set():
            if self.wcf is None:
                return
            try:
                if self.wcf.is_login():
                    self.self_wxid = self.wcf.get_self_wxid()
                    self.online = True
                    log("[wcferry] 已登录:", self.self_wxid)
                    if not self.wcf.is_receiving_msg():
                        self.start_receiving()
                    return
            except Exception as error:
                log("[wcferry] 等待登录出错:", str(error)[:120])
            time.sleep(interval)

    def start_receiving(self):
        if self.wcf is None:
            raise BridgeError("还没连接 wcferry")
        if not self.wcf.enable_receiving_msg():
            raise BridgeError("开启消息接收失败：微信未登录或版本不匹配")
        if self._deliver_worker is None:
            self._deliver_worker = threading.Thread(
                target=self._deliver_loop, name="wcferry-deliver", daemon=True
            )
            self._deliver_worker.start()
        if self._media_pool is None:
            self._media_pool = ThreadPoolExecutor(
                max_workers=MEDIA_WORKERS, thread_name_prefix="wcferry-media"
            )
        threading.Thread(target=self._receive_loop, name="wcferry-recv", daemon=True).start()
        log("[wcferry] 开始接收消息")

    def _deliver_loop(self):
        """按到达顺序把事件发给 bot。

        每个事件是一个槽位：媒体在别的线程下载，槽位等到自己的下载完成
        才放行，所以顺序不会被下载耗时打乱。收消息线程则完全不等下载，
        不会因为一张图没缓存就把后面的消息堵在 wcferry 队列里。

        下载太久（默认 20s）就先按占位符投递，别让一句话等一张图等到用户
        以为机器人死了。
        """
        while True:
            try:
                slot = self._deliver.get(timeout=0.5)
            except queue.Empty:
                if self._stop.is_set() and self._deliver.empty():
                    return
                continue
            if slot is None:
                return
            # 每个槽位的等待预算是「排队时间 + media_wait」，而不是每条都重新
            # 数 20 秒。连发三张要下载的图时，第三条不会再把用户拖 60 秒；
            # 前面的图等满就按占位符走，整队耗时被压住。
            queued_at = float(slot.get("queued_at") or time.time())
            remaining = max(0.2, self.media_wait - (time.time() - queued_at))
            if not slot["done"].wait(remaining):
                self._abandon(slot)
            event = slot["event"]
            if event is None:
                continue
            try:
                self._post_event(event)
            except Exception:
                log("[wcferry] 媒体事件转发失败:", traceback.format_exc(limit=2))
                continue
            self._event_count += 1
            self._last_event_at = time.time()

    def _abandon(self, slot):
        """下载超时：用已经解析好的部分（没有媒体路径）先发出去。"""
        with self._pending_lock:
            if slot.get("delivered"):
                return
            slot["delivered"] = True
            base = slot.get("base") or {}
            slot["event"] = proto.to_onebot_event(base, self_wxid=self.self_wxid)
        log("[wcferry] 媒体下载超时，先按占位符投递:", base.get("id"))

    def _receive_loop(self):
        while not self._stop.is_set():
            # close() 会把 self.wcf 置空；这里不先判一下，退出后线程会一直
            # 对 None 调 get_msg，每秒刷一条 AttributeError。
            wcf = self.wcf
            if wcf is None:
                return
            try:
                # wcferry 的签名是 get_msg(block=True)，内部固定 1 秒超时。
                msg = wcf.get_msg(True)
            except Exception as error:
                # get_msg 在队列为空时会抛 Empty；这不是故障，别刷日志。
                if "Empty" in type(error).__name__:
                    self._refresh_login()
                    continue
                if self._stop.is_set():
                    return
                self._error = f"{type(error).__name__}: {error}"
                log("[wcferry] 收消息异常:", self._error)
                time.sleep(1)
                continue
            try:
                self.handle(msg)
            except Exception:
                log("[wcferry] 处理消息失败:", traceback.format_exc(limit=3))

    def _refresh_login(self):
        """wxferry 断线重连后 self_wxid 可能变；低频刷新，别每条消息都打 RPC。"""
        if self.wcf is None or self._stop.is_set():
            return
        now = time.time()
        if now - getattr(self, "_login_checked_at", 0) < 15:
            return
        self._login_checked_at = now
        try:
            # 这条 RPC 会被 HTTP 线程（GUI 轮询 /get_status）调起，必须和下载、
            # 发送共用一把锁：wcferry 的 cmd socket 是单条 pair socket，两个线程
            # 同时读写会把响应串给对方，表现为"发送成功但内容不对"或随机超时。
            with self._rpc_lock:
                self.online = bool(self.wcf.is_login())
                if self.online and not self.self_wxid:
                    self.self_wxid = self.wcf.get_self_wxid()
        except Exception:
            self.online = False

    # ------------------------------------------------------------ 入站

    def handle(self, msg):
        """wcferry.WxMsg → 下载媒体 → POST 给 bot。"""
        semantic = proto.message_kind(int(msg.type or 0), msg.xml)
        base = self._payload(msg)
        # OCR 必须在 download_image 之前（wcferry 只认未下载的 extra），
        # 但它同样是一次 RPC，而且很慢（timeout 2s）。放在接收线程里做会有
        # 两个问题：接收被一张图卡住；且它绕过了 _rpc_lock，会和媒体线程
        # 抢同一条 cmd socket，把响应串给对方。所以只记下意图，真正调用
        # 放进媒体线程、并在锁内先 OCR 后下载。
        want_ocr = bool(self.ocr and semantic == "image" and msg.extra)
        wanted = self._media_kind(msg, semantic)
        if wanted is None:
            # 不需要下载（或者压根没东西可下）：直接按顺序投递。
            self._enqueue(base, proto.to_onebot_event(base, self_wxid=self.self_wxid))
            return

        # 有媒体要下：先占一个顺序槽位，下载完再把路径补进同一份 event。
        # 这样后面到达的文字不会被这张图堵住，而顺序仍然是原来的顺序。
        slot = {
            "done": threading.Event(),
            "event": None,
            "base": base,
            "queued_at": time.time(),
        }
        self._deliver.put(slot)
        assert self._media_pool is not None
        self._media_pool.submit(self._download_then_fill, msg, wanted, want_ocr, slot)

    def _media_kind(self, msg, semantic):
        """这条消息需要下载什么；不需要返回 None。

        图片没有 extra 时 download_image 必然失败，直接给占位事件，
        让模型至少知道有人发了图。
        """
        if semantic == "image":
            return "image" if msg.extra else None
        if semantic == "emoji":
            return "emoji"
        if semantic == "voice" and self.download_voice:
            return "voice"
        if semantic == "video" and self.download_video:
            return "video"
        return None

    def _download_then_fill(self, msg, semantic, want_ocr, slot):
        path = ""
        ocr_text = ""
        try:
            if semantic == "emoji":
                # 表情的兜底是走 cdnurl 网络下载，不能握着 RPC 锁等几十秒，
                # 否则这期间所有图片/发送都会排队超时。它也不需要 OCR。
                path = self._download_emoji(msg)
            else:
                # OCR 和下载共用一把锁、同一个线程，顺序固定：先 OCR 再下载。
                # 反过来的话 extra 已被解密，微信的 OCR 接口就认不出它了。
                with self._rpc_lock:
                    if want_ocr:
                        ocr_text = self._ocr(msg)
                    path = self._download_locked(msg, semantic)
        except Exception as error:
            log("[wcferry] 媒体下载失败:", semantic, str(error)[:120])
        with self._pending_lock:
            if slot.get("delivered"):
                # 已经按占位符发出去了，再补一条重复事件只会让模型看到两张图。
                return
            base = slot["base"]
            if path:
                base["media"] = {semantic: path}
            if ocr_text:
                base["ocr"] = ocr_text
            slot["event"] = proto.to_onebot_event(base, self_wxid=self.self_wxid)
        slot["done"].set()

    def _enqueue(self, base, event):
        """不需要下载的事件：立刻放行，但仍然排在队列里保持顺序。

        wcferry 不保证自己发的消息会回灌事件流（不同版本行为不一致）。bot 靠
        「事件流里看到自己那句话」确认发送成功，所以自己发的文本要在它后面
        补一条合成回声：只用于确认，bot 会按 user_id == bot_wxid 丢掉，不进对话。
        """
        slot = {
            "done": threading.Event(),
            "event": event,
            "base": base,
            "queued_at": time.time(),
        }
        slot["done"].set()
        self._deliver.put(slot)
        if base.get("is_self") and int(base.get("type") or 0) == proto.TYPE_TEXT:
            self._synthesize_echo(event)

    def _payload(self, msg):
        return {
            "type": msg.type,
            "id": msg.id,
            "ts": msg.ts,
            "xml": msg.xml,
            "sender": msg.sender,
            "roomid": msg.roomid,
            "content": msg.content,
            "thumb": msg.thumb,
            "extra": msg.extra,
            "is_self": 1 if msg.from_self() else 0,
            "is_group": bool(msg.from_group()),
        }

    def _synthesize_echo(self, event):
        """把自己发出的文本复制成一条「来自 bot 自己」的事件。

        用 self_id 作 user_id：bot 的 dispatch 第一件事就是把
        user_id == bot_wxid 的消息当成发送实证吃掉。
        """
        if not self.self_wxid:
            return
        echo = dict(event)
        echo["user_id"] = self.self_wxid
        echo["sender"] = {"user_id": self.self_wxid, "nickname": ""}
        echo["message_id"] = str(event.get("message_id") or "") + "-echo"
        # 也走顺序队列：同步直发会让这条回声越过还没下载完的图，
        # 变成「先确认后收到」的乱序。
        slot = {
            "done": threading.Event(),
            "event": echo,
            "base": {},
            "queued_at": time.time(),
        }
        slot["done"].set()
        self._deliver.put(slot)

    def _download_locked(self, msg, semantic):
        """真正的下载。调用方必须已经持有 `_rpc_lock`。"""
        os.makedirs(self.download_dir, exist_ok=True)
        if semantic == "image":
            extra = str(msg.extra or "")
            # wcferry 给的 extra 通常是**加密的 .dat**，不是能直接看的图。
            # 旧实现看到文件存在就直接返回，模型拿到一堆二进制，表现成
            # "Windows 上图片理解从来不起作用"。
            if _is_image_file(extra):
                return extra
            path = self.wcf.download_image(
                msg.id, msg.extra, self.download_dir, timeout=20
            ) or ""
            if _is_image_file(path):
                return path
            # 原图下载失败时还有缩略图：thumb 是客户端已经落盘的 jpg。
            # 糊一点也比"看不到"强，bot 会在提示里说明细节不足。
            thumb = str(msg.thumb or "")
            if _is_image_file(thumb):
                log("[wcferry] 原图下载失败，改用缩略图:", os.path.basename(thumb))
                return thumb
            return ""
        if semantic == "voice":
            return self.wcf.get_audio_msg(
                msg.id, self.download_dir, timeout=10
            ) or ""
        if semantic == "video":
            return self.wcf.download_video(
                msg.id, msg.thumb, self.download_dir, timeout=30
            ) or ""
        return ""

    def _download_emoji(self, msg):
        """表情下载：RPC/文件检查在锁内，网络拉取在锁外。

        wcferry 没有"下载收藏表情"的接口，extra 一般是微信已落盘的 gif；
        没有的话只能按 XML 里的 cdnurl 自己去拉（复用 bot 的缓存逻辑）。
        """
        with self._rpc_lock:
            extra = str(msg.extra or "")
            if _is_image_file(extra):
                return extra
            # 表情没有稳定的下载接口：extra 一般已经是微信落盘的 gif。
            md5 = proto.emoji_md5(msg.xml)
            cached = self._find_emoji(md5)
        if cached:
            return cached
        # wcferry 不下收藏表情，但 XML 里带 cdnurl：借用 bot 的
        # sticker_cache 当落点，下一次两份缓存都能命中。
        return self._fetch_emoji(msg.xml, md5)

    def _ocr(self, msg):
        """Windows 上没有 macOS Vision，就用微信自带的 OCR。

        wcferry 的 OCR 只接受「还没被下载过」的 extra，注释里也写了这点；
        所以调用要放在 download_image **之前**由 handle 控制顺序。失败静默，
        bot 仍会走自己的图片理解。
        """
        try:
            text = self.wcf.get_ocr_result(msg.extra, timeout=2)
            return " ".join(str(text or "").split())[:600]
        except Exception:
            return ""

    def _post_event(self, event):
        raw = json.dumps(event, ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.event_token:
            digest = hmac.new(
                self.event_token.encode("utf-8"), raw, hashlib.sha1
            ).hexdigest()
            headers["X-Signature"] = "sha1=" + digest
        request = urllib.request.Request(
            self.bot_url + "/", raw, headers, method="POST"
        )
        # bot 可能比桥晚启动几秒（GUI 是先桥后 bot）。丢一条消息是不可恢复的，
        # 所以重试几次；仍然失败就计数，让界面能看出「有事件没送到」。
        for attempt in range(3):
            try:
                with urllib.request.urlopen(request, timeout=10) as response:
                    response.read()
                return True
            except (urllib.error.URLError, OSError) as error:
                reason = str(getattr(error, "reason", error))
                if attempt == 2:
                    self._dropped += 1
                    self._error = "转发失败: " + reason[:120]
                    log("[wcferry] 转发给 bot 失败（已重试 3 次）:", reason[:120])
                    return False
                time.sleep(0.5 + attempt)
        return False

    # ------------------------------------------------------------ 出站

    def send(self, target, segments, is_group):
        if self.wcf is None:
            raise BridgeError("wcferry 未连接")
        ops = proto.send_plan(segments)
        if not ops:
            raise BridgeError("消息段为空")
        results = []
        # wcferry 的发送接口非线程安全，而且和下载共用一条 RPC socket，
        # 所以两把锁都要拿。
        with self._send_lock, self._rpc_lock:
            for op in ops:
                results.append(self._run_op(op, target))
        failed = [item for item in results if item.get("code") not in (0,)]
        if failed:
            detail = "; ".join(str(item.get("detail") or item) for item in failed)[:300]
            raise BridgeError(detail or "发送失败")
        return {"message_id": results[0].get("message_id", "") if results else ""}

    def _run_op(self, op, target):
        kind = op.get("op")
        if kind == "text":
            text = str(op.get("text") or "")
            # wcferry 的 send_text 对真实换行处理不稳定（有的版本会把消息
            # 截断在第一行）。这里显式转成 `\n` 字面量，微信会渲染成换行。
            text = text.replace("\r\n", "\n").replace("\n", "\\n")
            aters = [item for item in (op.get("aters") or []) if item]
            if aters:
                # wcferry 要求正文里的 @ 数量与 aters 一致，由它替换成昵称。
                text = " ".join(["@"] * len(aters)) + " " + text
            code = self.wcf.send_text(text, target, ",".join(aters))
            return {"op": kind, "code": int(code or 0)}
        if kind == "image":
            path = op.get("path") or self._materialize(op.get("base64"), ".png")
            code = self.wcf.send_image(path, target)
            return {"op": kind, "code": int(code or 0), "path": path}
        if kind == "video":
            path = op.get("path") or self._materialize(op.get("base64"), ".mp4")
            sender = getattr(self.wcf, "send_video", None)
            if not callable(sender):
                # wcferry 的版本差异很大：有的版本根本没有 send_video。
                # 明确报错，别让调用方以为视频发出去了。
                raise BridgeError(
                    "当前 wcferry 版本没有 send_video，无法发送视频。"
                    "可以改用「文件」发送，或升级到带视频接口的版本。"
                )
            code = sender(path, target)
            return {"op": kind, "code": int(code or 0), "path": path}
        if kind == "file":
            suffix = os.path.splitext(str(op.get("name") or ""))[1] or ".bin"
            path = op.get("path") or self._materialize(op.get("base64"), suffix)
            code = self.wcf.send_file(path, target)
            return {"op": kind, "code": int(code or 0), "path": path}
        if kind == "emoji":
            path = self._find_emoji(str(op.get("md5") or ""))
            if not path:
                raise BridgeError("本地没有这张收藏表情的图（需要先缓存 md5）")
            code = self.wcf.send_emotion(path, target)
            return {"op": kind, "code": int(code or 0), "path": path}
        if kind == "voice":
            # 明确失败而不是静默跳过：静默跳过会让 bot 记成"已发送"，
            # 而对方其实什么都没收到，事后也查不出原因。
            raise BridgeError(
                "wcferry 不支持发送语音（官方 SDK 没有 send_voice）。"
                "Windows 上请关闭 voice_reply，或让 bot 退回文字。"
            )
        raise BridgeError("不支持的发送动作: " + str(kind))

    def _materialize(self, encoded, suffix):
        data = base64.b64decode(encoded or "")
        if not data:
            raise BridgeError("媒体内容为空")
        os.makedirs(self.download_dir, exist_ok=True)
        path = os.path.join(
            self.download_dir, "send-%d%s" % (int(time.time() * 1000), suffix)
        )
        with open(path, "wb") as handle:
            handle.write(data)
        return path

    def _find_emoji(self, md5):
        value = str(md5 or "").strip().lower()
        if len(value) != 32:
            return ""
        for base in (os.path.join(self.state_dir, "sticker_cache"), self.download_dir):
            for ext in ("gif", "png", "jpg", "webp", "bin"):
                path = os.path.join(base, "%s.%s" % (value, ext))
                if _is_image_file(path):
                    return path
        return ""

    def _fetch_emoji(self, xml, md5):
        """按 XML 里的 cdnurl 下载表情，落到 bot 的 sticker_cache。

        为什么要桥来做：macOS 侧是 bot 自己按 cdnurl 拉的，但 Windows 的
        wcferry 只给 XML、不下载表情文件，`_find_emoji` 永远命中不了，
        结果每一张表情都退化成"[表情包]"，模型完全看不到图。
        直接复用 botlib.stickers 的下载逻辑，两边共用同一份缓存和同一个 key。
        """
        try:
            from botlib import stickers as stickers_mod
        except Exception:
            return ""
        cache = os.path.join(self.state_dir, "sticker_cache")
        path, found_md5, error = stickers_mod.fetch_emoji(xml, cache)
        if path:
            return path
        if error:
            log("[wcferry] 表情下载失败:", str(error)[:120])
        return self._find_emoji(found_md5 or md5)

    # ------------------------------------------------------------ 状态

    def status(self):
        self._refresh_login()
        return {
            "online": bool(self.online),
            "self_wxid": self.self_wxid,
            "events": self._event_count,
            "dropped": self._dropped,
            "last_event_at": self._last_event_at or None,
            "error": self._error,
            # 同机多份仓库副本时，端口能通不等于对面是这一份。
            "root": ROOT,
        }

    # ------------------------------------------------------------ 退出

    def request_stop(self):
        self._stop.set()

    def close(self):
        """断开 wcferry：disable 收消息 + wcf.exe stop，把注入清干净。

        每一步都单独兜住异常：退出路径上任何一步失败都不该阻止后面的清理，
        否则用户点「停止」会看到一个半死的桥。
        """
        self._stop.set()
        # 叫停投递线程和媒体线程：否则退出后它们还会继续跑一会儿，
        # 在日志里留下指向已关闭 socket 的异常。
        try:
            self._deliver.put(None)
        except Exception:
            pass
        pool = self._media_pool
        if pool is not None:
            try:
                pool.shutdown(wait=False, cancel_futures=True)
            except TypeError:  # Python 3.8 没有 cancel_futures
                pool.shutdown(wait=False)
        self._media_pool = None
        wcf = self.wcf
        if wcf is None:
            return
        try:
            wcf.disable_recv_msg()
        except Exception as error:
            log("[wcferry] 关闭收消息失败:", str(error)[:120])
        try:
            wcf.cleanup()
        except Exception as error:
            log("[wcferry] 清理失败:", str(error)[:120])
        self.wcf = None
        self.online = False


class Handler(BaseHTTPRequestHandler):
    bridge = None  # 由 main 注入

    def log_message(self, *args):
        pass

    def _json(self, payload, code=200):
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _authorized(self):
        token = self.bridge.token if self.bridge else ""
        if not token:
            return True
        header = str(self.headers.get("Authorization") or "")
        return header == "Bearer " + token

    def _body(self):
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            return b""
        length = int(raw_length)
        if length < 0 or length > MAX_BODY_BYTES:
            raise ValueError("请求体过大或非法")
        return self.rfile.read(length) if length else b""

    def do_GET(self):
        path = self.path.split("?", 1)[0].rstrip("/") or "/"
        if path in ("/", "/get_status", "/health"):
            return self._json({"status": "ok", "retcode": 0, "data": self.bridge.status()})
        if path == "/get_login_info":
            data = self.bridge.status()
            return self._json({
                "status": "ok",
                "retcode": 0,
                "data": {"user_id": data["self_wxid"], "nickname": ""},
            })
        if path == "/get_version_info":
            return self._json({
                "status": "ok",
                "retcode": 0,
                "data": {
                    "app_name": "wcferry-bridge",
                    "app_version": version_mod.read(),
                },
            })
        return self._json({"status": "failed", "retcode": 404, "error": "not found"}, 404)

    def do_POST(self):
        path = self.path.split("?", 1)[0].rstrip("/")
        if path in ("/shutdown", "/stop"):
            # 供 GUI 优雅停止：先回 200，再在后台清理，避免调用方等超时。
            if not self._authorized():
                return self._json(
                    {"status": "failed", "retcode": 401, "error": "unauthorized"}, 401
                )
            self._json({"status": "ok", "retcode": 0, "data": {"stopping": True}})
            threading.Thread(
                target=self.bridge.request_stop, name="wcferry-stop", daemon=True
            ).start()
            return
        if path not in ("/send_private_msg", "/send_group_msg"):
            return self._json(
                {"status": "failed", "retcode": 404, "error": "not found"}, 404
            )
        if not self._authorized():
            return self._json(
                {"status": "failed", "retcode": 401, "error": "unauthorized"}, 401
            )
        try:
            payload = json.loads(self._body().decode("utf-8", "ignore") or "{}")
        except (ValueError, UnicodeDecodeError) as error:
            return self._json(
                {"status": "failed", "retcode": 400, "error": str(error)}, 400
            )
        is_group = path == "/send_group_msg"
        target = proto.target_of(payload, group=is_group)
        if not target:
            return self._json(
                {"status": "failed", "retcode": 400, "error": "缺少接收者"}, 400
            )
        segments = payload.get("message")
        if isinstance(segments, str):
            segments = [{"type": "text", "data": {"text": segments}}]
        try:
            data = self.bridge.send(target, segments, is_group)
        except BridgeError as error:
            log("[wcferry] 发送失败:", str(error)[:160])
            return self._json({"status": "failed", "retcode": 500, "error": str(error)})
        except Exception as error:
            log("[wcferry] 发送异常:", traceback.format_exc(limit=2))
            return self._json({
                "status": "failed",
                "retcode": 500,
                "error": "%s: %s" % (type(error).__name__, error),
            })
        return self._json({"status": "ok", "retcode": 0, "data": data})


def _export_contacts(bridge, path):
    """把 wcferry 通讯录写成 bot 认识的 contacts_export.json。

    只写名字、不写密钥。群成员逐个查会慢，默认只导群名；需要群昵称时加
    `--room-members`（首次会调几百次 RPC，慢但只做一次）。
    """
    def call(func, *args):
        # 逐次拿锁，不把整段导出包在一个大锁里：几百个群挨个查成员时，
        # 包大锁会让所有图片下载在这几十秒里全部超时。
        with bridge._rpc_lock:
            return func(*args)

    contacts = call(bridge.wcf.get_contacts) or []
    rooms = {}
    if getattr(bridge, "room_members", False):
        for item in contacts:
            wxid = str((item or {}).get("wxid") or "")
            if not wxid.endswith("@chatroom"):
                continue
            try:
                rooms[wxid] = call(bridge.wcf.get_chatroom_members, wxid)
            except Exception:
                continue
    data = proto.contacts_export(contacts, rooms, now_ms=int(time.time() * 1000))
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    return len(data.get("users") or {}), len(data.get("groups") or {})


def _export_contacts_async(bridge, path):
    """后台导出通讯录。

    别在启动路径里同步做：`get_contacts` 加上 `--room-members` 可能是几十次
    到几百次 RPC，会把收消息线程堵住几十秒，用户看到的是「登录了但一条不回」。
    """
    def run():
        try:
            users, groups = _export_contacts(bridge, path)
            log("[bridge] 通讯录已导出: %d 人 / %d 群 -> %s" % (users, groups, path))
        except Exception as error:
            log("[bridge] 通讯录导出失败:", str(error)[:160])

    if getattr(bridge, "_contacts_thread", None) and bridge._contacts_thread.is_alive():
        return
    thread = threading.Thread(target=run, name="wcferry-contacts", daemon=True)
    bridge._contacts_thread = thread
    thread.start()


def _wait_login_then_export(bridge, path):
    """`--no-block` 下扫码成功后再导出一次，不然通讯录永远是空的。"""
    bridge._wait_login()
    if bridge.online:
        if not bridge.wcf.is_receiving_msg():
            try:
                bridge.start_receiving()
            except Exception as error:
                log("[wcferry] 登录后开启收消息失败:", str(error)[:120])
        _export_contacts_async(bridge, path)


def main():
    parser = argparse.ArgumentParser(description="wcferry → OneBot 11 桥（Windows）")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--host", default="127.0.0.1")
    # 用 get 的默认值而不是 `or`：GUI 会把配置里的 token 原样放进 WXBOT_TOKEN，
    # 用户把 token 清空时也要能传空串（否则桥自己退回 MuseBot，和 bot 对不上）。
    parser.add_argument("--token", default=os.environ.get("WXBOT_TOKEN", "MuseBot"))
    parser.add_argument("--bot", default=DEFAULT_BOT, help="bot.py 的地址")
    parser.add_argument("--state-dir", default=ROOT)
    parser.add_argument(
        "--follow-bot-state", action="store_true",
        help="媒体与通讯录写到 bot_config.json 的 state_dir（推荐）",
    )
    parser.add_argument("--media-dir", default="")
    parser.add_argument("--ocr", action="store_true", help="用微信自带 OCR 补图片文字")
    parser.add_argument("--no-voice", action="store_true", help="不下载语音")
    parser.add_argument("--download-video", action="store_true")
    parser.add_argument("--room-members", action="store_true", help="通讯录连群昵称一起导")
    parser.add_argument("--contacts", default="", help="通讯录导出路径")
    parser.add_argument("--no-block", action="store_true", help="微信未登录也先起服务")
    parser.add_argument("--check", action="store_true", help="只做协议自检")
    args = parser.parse_args()

    if args.check:
        sample = {
            "type": 1, "id": "1", "ts": 1700000000,
            "xml": "", "sender": "wxid_a", "roomid": "", "content": "hi",
        }
        print(json.dumps(proto.to_onebot_event(sample), ensure_ascii=False, indent=2))
        return 0

    state_dir = default_state_dir() if args.follow_bot_state else args.state_dir
    os.makedirs(state_dir, exist_ok=True)
    bridge = WcfBridge(
        token=args.token,
        bot_url=args.bot,
        state_dir=state_dir,
        download_dir=args.media_dir,
        ocr=args.ocr,
        download_voice=not args.no_voice,
        download_video=args.download_video,
        event_token=os.environ.get("WXBOT_EVENT_TOKEN") or "",
    )
    bridge.room_members = bool(args.room_members)
    Handler.bridge = bridge

    # Windows 的 SO_REUSEADDR 允许多实例绑同一端口，这里用独占模式让
    # 「端口已被占用」直接失败，而不是两个桥悄悄分走事件。
    class Server(netutil.WindowsExclusiveBind, ThreadingHTTPServer):
        allow_reuse_address = netutil.reuse_address()

    try:
        server = Server((args.host, args.port), Handler)
    except OSError as error:
        log("[bridge]", netutil.bind_error(args.port, error))
        return 1
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, name="onebot-api", daemon=True).start()
    log("[bridge] OneBot 兼容接口: http://%s:%d" % (args.host, args.port))

    bridge.connect(block=not args.no_block)
    contacts_path = args.contacts or os.path.join(state_dir, "contacts_export.json")
    if bridge.online:
        bridge.start_receiving()
        _export_contacts_async(bridge, contacts_path)
    elif not args.no_block:
        log("[bridge] 没等到登录，服务仍在运行；扫码后会在下次轮询时接上")
    if not bridge.online:
        threading.Thread(
            target=_wait_login_then_export,
            args=(bridge, contacts_path),
            name="wcferry-login", daemon=True,
        ).start()

    try:
        # 可被 /shutdown 唤醒：GUI 停止时走这条路，比 taskkill 干净，
        # 会把 spy.dll 从微信里摘掉。
        while not bridge._stop.wait(1.0):
            pass
    except KeyboardInterrupt:
        pass
    log("[bridge] 退出中，清理注入…")
    bridge.close()
    log("[bridge] 已退出")
    return 0


if __name__ == "__main__":
    sys.exit(main())

