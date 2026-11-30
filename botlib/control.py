"""本机控制端发送入口的校验与执行。

和 onebot 回调入口分开：这里只接受单条纯文本，令牌独立，且复用调用方传入的
transport，保证回声确认、not-ready 和超时语义与正常回复一致。
"""

from __future__ import annotations

import hmac
import json

MAX_TEXT_CHARS = 500
MAX_BODY_BYTES = 8192


class ControlError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _bearer(headers):
    value = str(headers.get("Authorization") or "")
    if not value.lower().startswith("bearer "):
        return ""
    return value[7:].strip()


def send(cfg, headers, raw, transport):
    """Validate one control request and send it.

    Returns the transport outcome as a dict. Raises ControlError for every
    rejection so the HTTP layer cannot accidentally send on a bad request.
    """
    expected = str(cfg.get("control_token") or "")
    if not expected:
        raise ControlError("control_token 未配置", 404)
    if not hmac.compare_digest(_bearer(headers), expected):
        raise ControlError("unauthorized", 401)
    if not raw or len(raw) > MAX_BODY_BYTES:
        raise ControlError("请求体大小无效")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except Exception:
        raise ControlError("请求体不是合法 JSON")
    if not isinstance(payload, dict):
        raise ControlError("请求体必须是 JSON 对象")
    target = str(payload.get("target") or "").strip()
    text = str(payload.get("text") or "").strip()
    if not target:
        raise ControlError("target 不能为空")
    if not text:
        raise ControlError("text 不能为空")
    if "\n" in text or "\r" in text:
        raise ControlError("一次只发一条，text 不能包含换行")
    if len(text) > MAX_TEXT_CHARS:
        raise ControlError(f"text 超过 {MAX_TEXT_CHARS} 字上限")

    outcome = transport.send(
        target,
        text,
        confirm_seconds=cfg["echo_confirm_seconds"],
    )
    return outcome.as_dict()
