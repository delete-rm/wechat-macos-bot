"""onebot HTTP 发送，带"发出去了吗"的实证。

原来的做法是：遇到 timeout 就当作已发送。问题是 r3 模式下**根本没有回执**，
所以无论真的发出、被吞、还是微信还没登录，都会得到同一个 "assumed-ok"——
这既可能重复发，也可能悄悄丢消息，而且日志上看不出来。

这里的做法是分支处理，而不是假定：

  ok                       接口确认成功，结束
  accepted                 onebot 报了 "send timeout"：任务已交给微信、只是它等不到
                           完成回调（R3 原生发送不发回车，不回写本地库）→ 算已送达
  not-ready                 发送通道还没就绪（缺 newsendmsg 闭包 seed）：**确定没发**。
                            消息压根没进队列，等通道恢复后应该重发，不能当失败丢掉。
  timeout / 5xx            任务多半已经交给微信 → 等回声确认
  4xx                      参数或鉴权问题，确定没发，直接报错
  回声确认                 等自己发出的消息从事件流回来（和真人发言后看到"已发送"等价）

"send timeout" 单独拎出来是因为它不是"没发出去"，而是"发出去了但没人回话"：
实测 22:57 那几条回复在你大号上都能看到，本机却只有一行 500。把它当失败会让
bot 丢掉上下文（不记账、不进冷却），下一轮又把同一句话重说一遍。
"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request


class SendOutcome:
    __slots__ = ("ok", "state", "detail", "assumed")

    def __init__(self, ok, state, detail="", assumed=False):
        self.ok = ok
        self.state = state
        self.detail = detail
        self.assumed = assumed

    def as_dict(self):
        return {"ok": self.ok, "state": self.state, "detail": self.detail, "assumed": self.assumed}

    def __repr__(self):
        return f"SendOutcome(ok={self.ok}, state={self.state!r}, assumed={self.assumed})"


# onebot 的 R3 发送路径不会给 Go 侧回"任务完成"，worker 只能等满 15s 再报这个错。
# 它出现在任务确实提交之后，所以是"已送达、无回执"，不是失败。
_ACCEPTED_MARKERS = ("send timeout",)

# 这些说明发送通道还没就绪（r3 需要一个真实的 newsendmsg 闭包当模板，微信每次重启
# 都会失效），消息根本没进队列。和"发出去了但没回声"必须分开，处理方式完全不同。
_NOT_READY_MARKERS = ("send text failed", "send img failed", "no seed", "no closure")

# not-ready 是"确定没发"，所以值得等通道恢复后补发；但微信重启后可能很久都没人
# 手动发消息，无限等服务启动就没意义了。超过这个时长就放弃，如实记成失败。
NOT_READY_RETRY_SECONDS = 600


def _is_accepted_marker(text):
    lowered = str(text or "").lower()
    return any(marker in lowered for marker in _ACCEPTED_MARKERS)


def _is_not_ready_marker(text):
    lowered = str(text or "").lower()
    return any(marker in lowered for marker in _NOT_READY_MARKERS)


class EchoLedger:
    """记住"我刚发了什么"，等事件流把它送回来。

    onebot 会把机器人自己发出的消息也作为事件推回来；同一目标 + 同一文本在
    窗口期内出现，就是发送成功的实证。
    """

    def __init__(self, clock=None):
        self._clock = clock or time.time
        self._pending = {}
        self._lock = threading.Lock()

    @staticmethod
    def _key(target, text):
        return f"{target}::{str(text or '').strip()}"

    def expect(self, target, text, timeout=6.0):
        key = self._key(target, text)
        with self._lock:
            self._pending[key] = {
                "deadline": self._clock() + float(timeout),
                "event": threading.Event(),
            }
        return key

    def confirm(self, target, text):
        key = self._key(target, text)
        with self._lock:
            entry = self._pending.get(key)
        if entry is None:
            return False
        entry["event"].set()
        return True

    def wait(self, key, timeout):
        with self._lock:
            entry = self._pending.get(key)
        if entry is None:
            return False
        fired = entry["event"].wait(timeout)
        with self._lock:
            self._pending.pop(key, None)
        return fired

    def discard(self, key):
        with self._lock:
            self._pending.pop(key, None)


class OneBotTransport:
    def __init__(self, base_url, token, timeout_seconds=40, ledger=None):
        self.base_url = str(base_url).rstrip("/")
        self.token = token
        self.timeout_seconds = int(timeout_seconds)
        self.ledger = ledger or EchoLedger()

    def send(self, target, text, at_wxid="", at_list=None, confirm_seconds=0.0):
        segments = [{"type": "text", "data": {"text": text}}]
        # onebot 的 http.go 会把多个 at 段拼成 atUserID，所以多人 @ 直接多插几段。
        targets = [item for item in (at_list or []) if item]
        if not targets and at_wxid:
            targets = [at_wxid]
        for position, user in enumerate(targets):
            segments.insert(position, {"type": "at", "data": {"qq": user}})
        return self.send_segments(
            target, segments, confirm_text=text, confirm_seconds=confirm_seconds
        )

    def send_media(
        self,
        target,
        *,
        image_base64=None,
        file_base64=None,
        file_name="",
        at_wxid="",
        at_list=None,
        confirm_seconds=0.0,
    ):
        """发一条图片或文件。

        onebot 的 image/file 分支只解码 data.file，不接受本地路径；控制层负责
        在受控目录里读文件并编码，到这里只传 base64。图片和文件不混在同一条
        消息里：微信里图片和文件是两种消息气泡。
        """
        if bool(image_base64) == bool(file_base64):
            raise ValueError("图片和文件必须恰好传一个")
        segments = []
        targets = [item for item in (at_list or []) if item]
        if not targets and at_wxid:
            targets = [at_wxid]
        for position, user in enumerate(targets):
            segments.insert(position, {"type": "at", "data": {"qq": user}})
        if image_base64:
            segments.append({"type": "image", "data": {"file": image_base64}})
        else:
            # onebot 根据内容识别扩展名，file_name 只用于日志和调用方展示。
            segments.append({"type": "file", "data": {"file": file_base64, "name": file_name}})
        return self.send_segments(
            target, segments, confirm_text="", confirm_seconds=confirm_seconds
        )

    def send_face(self, target, md5, confirm_seconds=0.0):
        """通过 #emoji 文本触发器发送微信原生收藏表情。

        onebot 上游没有 face 消息段，但本仓库补丁版 script.js 会在文本正文命中
        ``#emoji:<32位md5>`` 时改走 sendemoji。这里刻意不走回声确认：微信对原生
        表情没有稳定的文本回声，只有 slot13 已提交这一层事实。
        """
        value = str(md5 or "").strip().lower()
        if len(value) != 32 or any(ch not in "0123456789abcdef" for ch in value):
            raise ValueError("md5 必须是 32 位十六进制")
        segments = [{"type": "text", "data": {"text": "#emoji:" + value}}]
        return self.send_segments(target, segments, confirm_text="", confirm_seconds=0)

    def send_segments(self, target, segments, confirm_text="", confirm_seconds=0.0):
        """发送一条由多个 onebot message 段组成的消息。

        http.go 会把连续的 text/at 拼成一个文本气泡，把每个 image/file 各自
        提交成独立气泡；调用方要控制"多气泡"时仍应分多次调用 send()，否则
        文本会被 onebot 合并成一条。
        """
        if not isinstance(segments, list) or not segments:
            raise ValueError("消息段不能为空")
        payload = {"message": segments}
        if str(target).endswith("@chatroom"):
            payload["group_id"] = target
            path = "/send_group_msg"
        else:
            payload["user_id"] = target
            path = "/send_private_msg"

        key = None
        if confirm_seconds and confirm_seconds > 0 and confirm_text:
            key = self.ledger.expect(target, confirm_text, confirm_seconds)

        try:
            outcome = self._post(path, payload)
        except Exception as error:  # 网络层直接失败：确定没发出去
            if key:
                self.ledger.discard(key)
            return SendOutcome(False, "network-error", str(error))

        # "accepted" / "accepted-timeout" 都已经确定把任务交给微信了，不用再等回声——
        # R3 原生发送不写本地库，压根不会有回声，等下去只会白等。
        if outcome.state in ("ok", "failed", "accepted", "accepted-timeout"):
            if key:
                self.ledger.discard(key)
            return outcome
        # "not-ready" 是确定没发（发送通道没就绪），同样不能去等回声。
        if outcome.state == "not-ready":
            if key:
                self.ledger.discard(key)
            return outcome

        # 拿不到确定结果：等回声，等到就是实证，等不到就如实说"无法确认"。
        if key:
            if self.ledger.wait(key, confirm_seconds):
                return SendOutcome(True, "confirmed", "事件流中已看到这条消息")
            return SendOutcome(False, "unconfirmed", "接口超时且未在事件流中看到回声", assumed=True)
        return outcome

    def _post(self, path, payload):
        raw = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            self.base_url + path,
            raw,
            {
                "Content-Type": "application/json",
                "Authorization": "Bearer " + str(self.token or ""),
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                body = response.read().decode("utf-8", "ignore")
                return _interpret(body)
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", "ignore")
            detail = body[:300]
            if error.code == 401:
                return SendOutcome(False, "unauthorized", detail)
            if error.code == 400:
                return SendOutcome(False, "bad-request", detail)
            # 500 里也可能是 "send timeout"：先按内容判，再按状态码兜底。
            interpreted = _interpret(body)
            if interpreted.state == "accepted":
                return interpreted
            # "send text failed" 之类是通道没就绪、消息压根没进队列。
            # 不能落到下面的 server-error 分支：那条 assumed=True 会让 bot 再等
            # 回声、最后报 "unconfirmed"，把"没发"说成"发不确定"。
            if interpreted.state == "not-ready":
                return interpreted
            if "timeout" in body.lower():
                return SendOutcome(False, "timeout", detail, assumed=True)
            if error.code >= 500:
                return SendOutcome(False, "server-error", detail, assumed=True)
            return SendOutcome(False, f"http-{error.code}", detail)
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            reason = str(getattr(error, "reason", error))
            if "timed out" in reason.lower() or "timeout" in reason.lower():
                # 我们主动断开的：slot13 在 1 秒内就提交完了，断开不影响送达，
                # 只是省下 onebot 那 15 秒的干等。
                return SendOutcome(True, "accepted-timeout", reason, assumed=True)
            return SendOutcome(False, "network-error", reason)


def _interpret(body):
    text = str(body or "").strip()
    if not text:
        return SendOutcome(True, "ok", "")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return SendOutcome(True, "ok", text[:200])
    status = str(data.get("status") or "").lower()
    if status in ("ok", "success", "async"):
        return SendOutcome(True, "ok", text[:200])
    if status in ("failed", "error"):
        reason = str(data.get("error") or text)
        if _is_not_ready_marker(reason):
            # 抛出去，让 bot 侧把它当成"发送通道未就绪"，而不是普通失败。
            return SendOutcome(False, "not-ready", reason[:300])
        if _is_accepted_marker(reason):
            return SendOutcome(True, "accepted", reason[:300], assumed=True)
        return SendOutcome(False, "failed", reason[:300])
    return SendOutcome(True, "ok", text[:200])
