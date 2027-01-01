"""可插拔多通道适配层（Channel Adapter & Hub）。

核心理念：把「微信 4.2.1 R3 / OneBot / wcferry」从硬绑定降级成一个可热插拔的通道插件，
而把 100% 本地记忆大脑（Brain + Semantic + Facts + CRM + Copilot + Schedules）留在中枢。

这样未来接入 iMessage / 邮件 / Telegram / 飞书 / Obsidian 时，只需实现轻量 ChannelAdapter
或通过 POST /control/channels (action=ingest) 投递标准事件，所有记忆、知识图谱与工作流零改造复用。
"""

from __future__ import annotations

import threading
import time
import urllib.request
import json
from dataclasses import dataclass, field


@dataclass
class UnifiedEvent:
    """跨通道标准化入站事件。"""
    channel: str
    event_id: str
    chat_type: str  # "private" | "group"
    chat_id: str
    sender_id: str
    sender_name: str = ""
    text: str = ""
    chat_name: str = ""
    is_at: bool = False
    media: list[dict] = field(default_factory=list)
    timestamp: float = field(default_factory=time.time)
    raw: dict = field(default_factory=dict)

    @property
    def window_key(self) -> str:
        prefix = "group" if self.chat_type == "group" else "user"
        if self.channel in ("", "onebot", "wechat"):
            return f"{prefix}:{self.chat_id}"
        return f"{self.channel}:{prefix}:{self.chat_id}"

    def as_dict(self) -> dict:
        return {
            "channel": self.channel,
            "event_id": self.event_id,
            "window_key": self.window_key,
            "chat_type": self.chat_type,
            "chat_id": self.chat_id,
            "chat_name": self.chat_name,
            "sender_id": self.sender_id,
            "sender_name": self.sender_name,
            "text": self.text,
            "is_at": self.is_at,
            "media": list(self.media),
            "timestamp": self.timestamp,
        }


class ChannelAdapter:
    """所有外部消息通道的抽象基类。"""

    name: str = "generic"
    capabilities: tuple[str, ...] = ("text",)

    def health(self) -> dict:
        return {"ok": True, "channel": self.name, "capabilities": list(self.capabilities)}

    def normalize_inbound(self, payload: dict) -> UnifiedEvent | None:
        raise NotImplementedError

    def send_text(self, target: str, text: str, **kwargs) -> dict:
        raise NotImplementedError

    def send_media(self, target: str, **kwargs) -> dict:
        return {"ok": False, "state": "unsupported", "detail": f"{self.name} 暂不支持媒体发送"}


class OneBotChannelAdapter(ChannelAdapter):
    """封装现有 OneBotTransport（兼容 macOS 4.2.1/4.1.15 与 Windows wcferry 桥）。"""

    name = "wechat"
    capabilities = ("text", "quote", "image", "video", "file", "voice", "sticker", "card")

    def __init__(self, transport):
        self.transport = transport

    def health(self) -> dict:
        return {
            "ok": self.transport is not None,
            "channel": self.name,
            "kind": "onebot11",
            "capabilities": list(self.capabilities),
        }

    def normalize_inbound(self, payload: dict) -> UnifiedEvent | None:
        if not isinstance(payload, dict):
            return None
        if payload.get("post_type") != "message":
            return None
        msg_type = str(payload.get("message_type") or "private")
        chat_type = "group" if msg_type == "group" else "private"
        sender = payload.get("sender") if isinstance(payload.get("sender"), dict) else {}
        sender_id = str(payload.get("user_id") or sender.get("user_id") or "").strip()
        chat_id = str(payload.get("group_id") if chat_type == "group" else sender_id).strip()
        if not chat_id:
            return None
        text = str(payload.get("raw_message") or "").strip()
        return UnifiedEvent(
            channel=self.name,
            event_id=str(payload.get("message_id") or ""),
            chat_type=chat_type,
            chat_id=chat_id,
            chat_name=str(payload.get("group_name") or sender.get("nickname") or chat_id),
            sender_id=sender_id,
            sender_name=str(sender.get("card") or sender.get("nickname") or sender_id),
            text=text,
            timestamp=float(payload.get("time") or time.time()),
            raw=payload,
        )

    def send_text(self, target: str, text: str, **kwargs) -> dict:
        if self.transport is None:
            return {"ok": False, "state": "unconfigured", "detail": "transport 未就绪"}
        outcome = self.transport.send(target, text, **kwargs)
        return outcome.as_dict() if hasattr(outcome, "as_dict") else {"ok": bool(outcome)}

    def send_media(self, target: str, **kwargs) -> dict:
        if self.transport is None:
            return {"ok": False, "state": "unconfigured", "detail": "transport 未就绪"}
        outcome = self.transport.send_media(target, **kwargs)
        return outcome.as_dict() if hasattr(outcome, "as_dict") else {"ok": bool(outcome)}


class WebhookChannelAdapter(ChannelAdapter):
    """通用 Webhook / 本地桥适配器（支持 iMessage / Telegram / 飞书 / Obsidian 快速接入）。"""

    capabilities = ("text",)

    def __init__(self, name: str, outbound_url: str = "", token: str = ""):
        self.name = str(name or "webhook").strip().lower()
        self.outbound_url = str(outbound_url or "").strip()
        self.token = str(token or "").strip()

    def health(self) -> dict:
        return {
            "ok": True,
            "channel": self.name,
            "kind": "webhook",
            "outbound_configured": bool(self.outbound_url),
            "capabilities": list(self.capabilities),
        }

    def normalize_inbound(self, payload: dict) -> UnifiedEvent | None:
        if not isinstance(payload, dict):
            return None
        chat_id = str(payload.get("chat_id") or payload.get("sender_id") or "").strip()
        text = str(payload.get("text") or "").strip()
        if not chat_id or not text:
            return None
        chat_type = "group" if str(payload.get("chat_type") or "").lower() == "group" else "private"
        return UnifiedEvent(
            channel=self.name,
            event_id=str(payload.get("event_id") or f"{self.name}-{int(time.time() * 1000)}"),
            chat_type=chat_type,
            chat_id=chat_id,
            chat_name=str(payload.get("chat_name") or chat_id),
            sender_id=str(payload.get("sender_id") or chat_id),
            sender_name=str(payload.get("sender_name") or payload.get("sender_id") or chat_id),
            text=text,
            is_at=bool(payload.get("is_at", False)),
            timestamp=float(payload.get("timestamp") or time.time()),
            raw=payload,
        )

    def send_text(self, target: str, text: str, **kwargs) -> dict:
        if not self.outbound_url:
            return {"ok": True, "state": "recorded-only", "detail": "未配置 outbound_url，仅本地入脑"}
        body = json.dumps({"channel": self.name, "target": target, "text": text}, ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(self.outbound_url, body, headers)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return {"ok": 200 <= resp.status < 300, "state": "ok", "detail": f"HTTP {resp.status}"}
        except Exception as exc:
            return {"ok": False, "state": "error", "detail": str(exc)}


class ChannelHub:
    """多通道统一注册中心与事件汇流总线。"""

    def __init__(self, *, brain=None, semantic=None, facts=None, followups=None):
        self._adapters: dict[str, ChannelAdapter] = {}
        self._lock = threading.RLock()
        self.brain = brain
        self.semantic = semantic
        self.facts = facts
        self.followups = followups
        self._ingested_count = 0

    def register(self, adapter: ChannelAdapter) -> None:
        with self._lock:
            self._adapters[adapter.name] = adapter

    def get(self, name: str) -> ChannelAdapter | None:
        with self._lock:
            return self._adapters.get(str(name or "").strip().lower())

    def status(self) -> dict:
        with self._lock:
            adapters = [a.health() for a in self._adapters.values()]
            return {
                "ok": True,
                "channels": adapters,
                "ingested_count": self._ingested_count,
            }

    def ingest(self, channel_name: str, payload: dict) -> dict:
        """把任意外部通道事件标准化并同步写入本地 Brain / Semantic / Facts 记忆库。"""
        cname = str(channel_name or "").strip().lower()
        adapter = self.get(cname)
        if adapter is None:
            adapter = WebhookChannelAdapter(cname or "external")
            self.register(adapter)
        event = adapter.normalize_inbound(payload)
        if event is None:
            return {"ok": False, "error": "事件缺少有效 chat_id 或 text"}

        recorded = {"brain": False, "semantic": False, "fact": False}
        if self.brain is not None and hasattr(self.brain, "record"):
            try:
                self.brain.record(
                    chat_key=event.window_key,
                    chat_name=event.chat_name,
                    sender=event.sender_name or event.sender_id,
                    text=event.text,
                    ts=event.timestamp,
                )
                recorded["brain"] = True
            except Exception:
                pass
        if self.semantic is not None and hasattr(self.semantic, "upsert"):
            try:
                ok = self.semantic.upsert(
                    f"ch:{event.channel}:{event.event_id}",
                    event.text,
                    chat_key=event.window_key,
                    kind="channel",
                    ts=event.timestamp,
                    meta={"channel": event.channel, "sender": event.sender_name or event.sender_id},
                )
                recorded["semantic"] = bool(ok)
            except Exception:
                pass
        if self.facts is not None:
            try:
                from . import facts as facts_mod
                extracted = facts_mod.extract(event.text, now=event.timestamp)
                if extracted and hasattr(self.facts, "learn"):
                    self.facts.learn(
                        event.sender_name or event.sender_id,
                        event.window_key,
                        extracted,
                        source=event.text,
                        when=event.timestamp,
                    )
                    recorded["fact"] = True
            except Exception:
                pass

        with self._lock:
            self._ingested_count += 1
        return {"ok": True, "event": event.as_dict(), "recorded": recorded}
