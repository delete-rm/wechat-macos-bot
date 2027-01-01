"""本机控制端：有边界的读取、发送、记忆查询与定时提醒。

这里不是微信数据库的通用代理。读取只碰 bot 自己写的 transcript；发送只接受
目标、纯文本、登记过的表情，以及 control_media_dir 内的图片/文件。令牌和
onebot 的分开，任何一个泄露都不会顺带暴露另一个。

为什么媒体不直接传本地绝对路径：模型可能被聊天内容诱导去发 ~/.ssh/id_rsa。
路径必须先落在专用目录里，再由这里做 realpath 越界检查、大小与扩展名校验。
"""

from __future__ import annotations

import base64
import hmac
import json
import os
import re

from botlib import transcript as transcript_mod
from botlib import voiceout
from botlib.memory import MemoryStore
from botlib.schedule import ScheduleBook, ScheduleError
from botlib.stickers import StickerBook

MAX_TEXT_CHARS = 500
MAX_BODY_BYTES = 16 * 1024
MAX_READ_CHAT = 200
MAX_READ_LIST = 50
MAX_MEMORY_ENTRIES = 20

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm", ".flv"}
FILE_EXTENSIONS = {
    ".pdf", ".txt", ".md", ".csv", ".json", ".zip",
    ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
    ".png", ".jpg", ".jpeg", ".gif", ".webp",
    ".mp3", ".m4a", ".wav", ".mp4", ".mov",
}
_SAFE_NAME = re.compile(r"[^\w.\-（）()\u4e00-\u9fff ]+")


class ControlError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _bearer(headers):
    value = str(headers.get("Authorization") or "")
    if not value.lower().startswith("bearer "):
        return ""
    return value[7:].strip()


def _authorize(cfg, headers):
    expected = str(cfg.get("control_token") or "")
    if not expected:
        raise ControlError("control_token 未配置", 404)
    if not hmac.compare_digest(_bearer(headers), expected):
        raise ControlError("unauthorized", 401)


def authorize(cfg, headers):
    """Public authorization check for callers that must reject before reading."""
    _authorize(cfg, headers)


def _json_body(raw):
    if not raw or len(raw) > MAX_BODY_BYTES:
        raise ControlError("请求体大小无效")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except Exception:
        raise ControlError("请求体不是合法 JSON")
    if not isinstance(payload, dict):
        raise ControlError("请求体必须是 JSON 对象")
    return payload


def _target(value):
    target = str(value or "").strip()
    if not target:
        raise ControlError("target 不能为空")
    if len(target) > 128 or any(ch.isspace() or ord(ch) < 32 for ch in target):
        raise ControlError("target 格式无效")
    return target


def _state_dir(cfg):
    return str(cfg.get("state_dir") or "")


def media_root(cfg):
    """控制端可读取的媒体目录。GUI 用它展示投放位置。"""
    root = str(cfg.get("control_media_dir") or "").strip()
    if not root:
        root = os.path.join(_state_dir(cfg), "control_inbox")
    root = os.path.realpath(os.path.abspath(root))
    os.makedirs(root, exist_ok=True)
    return root


def _inside(root, path):
    try:
        return os.path.commonpath([root, path]) == root
    except ValueError:
        return False


def _read_media(cfg, ref, *, image):
    """读取并编码 media_root 内的一个文件。"""
    if isinstance(ref, dict):
        relative = str(ref.get("path") or "").strip()
        display_name = str(ref.get("name") or "").strip()
    else:
        relative = str(ref or "").strip()
        display_name = ""
    if not relative:
        raise ControlError("媒体路径不能为空")
    if os.path.isabs(relative):
        raise ControlError("媒体路径必须是 control_media_dir 内的相对路径")
    root = media_root(cfg)
    path = os.path.realpath(os.path.join(root, relative))
    if not _inside(root, path) or path == root:
        raise ControlError("媒体路径越界")
    if not os.path.isfile(path):
        raise ControlError("找不到媒体文件")
    ext = os.path.splitext(path)[1].lower()
    if image is True:
        allowed = IMAGE_EXTENSIONS
        limit_key = "control_max_image_mb"
    elif image == "video":
        allowed = VIDEO_EXTENSIONS
        limit_key = "control_max_file_mb"
    else:
        allowed = FILE_EXTENSIONS
        limit_key = "control_max_file_mb"
    if ext not in allowed:
        raise ControlError(f"不允许发送 {ext or '无扩展名'} 文件")
    limit_mb = int(cfg.get(limit_key) or 0)
    if limit_mb <= 0:
        raise ControlError("控制端媒体发送已关闭")
    size = os.path.getsize(path)
    if size <= 0:
        raise ControlError("媒体文件为空")
    if size > limit_mb * 1024 * 1024:
        raise ControlError(f"媒体超过 {limit_mb}MB 上限")
    with open(path, "rb") as handle:
        data = handle.read()
    if not display_name:
        display_name = os.path.basename(path)
    display_name = _SAFE_NAME.sub("_", display_name).strip(" .")[:96] or os.path.basename(path)
    return {
        "path": path,
        "name": display_name,
        "size": size,
        "base64": base64.b64encode(data).decode("ascii"),
    }


def _read_sticker(cfg, query):
    """按 key、名字或描述找一张本地表情。只允许 state_dir 内的文件。"""
    wanted = str(query or "").strip()
    if not wanted:
        raise ControlError("缺少表情 key 或名字")
    state = os.path.realpath(_state_dir(cfg))
    book = StickerBook(os.path.join(state, "sticker_book.json"))
    rows = book.entries(limit=1000)
    exact = [row for row in rows if row.get("key") == wanted]
    matches = exact or [
        row for row in rows
        if wanted.lower() in str(row.get("name") or "").lower()
        or wanted in str(row.get("description") or "")
    ]
    if not matches:
        raise ControlError("没有找到这张表情，先从聊天里学过或换个名字")
    if len(matches) > 1:
        names = [str(row.get("name") or row.get("key"))[:24] for row in matches[:5]]
        raise ControlError("有多张表情匹配，请用 key 指定：" + "、".join(names))
    row = matches[0]
    path = os.path.realpath(str(row.get("path") or ""))
    if not path or not os.path.isfile(path) or not _inside(state, path):
        raise ControlError("这张表情没有可用的本地原图")
    ext = os.path.splitext(path)[1].lower()
    if ext not in IMAGE_EXTENSIONS:
        raise ControlError("表情原图格式不支持")
    limit_mb = int(cfg.get("control_max_image_mb") or 10)
    if os.path.getsize(path) > limit_mb * 1024 * 1024:
        raise ControlError(f"表情超过 {limit_mb}MB 上限")
    with open(path, "rb") as handle:
        data = handle.read()
    return {
        "key": row.get("key") or "",
        "name": row.get("name") or "",
        "base64": base64.b64encode(data).decode("ascii"),
        "size": len(data),
    }


def _read_native_sticker(cfg, query):
    """找一张已学习、且带微信原生 md5 的表情。

    原生收藏表情只能由 sendemoji 发，不能把本地图片当替身；所以这里要求
    StickerBook 的 key 是 md5:<32位>，sha: 回退键直接拒绝。原图只用于证明
    bot 确实见过这张表情，不需要读取内容或传输。
    """
    wanted = str(query or "").strip()
    if not wanted:
        raise ControlError("缺少表情 key 或名字")
    state = os.path.realpath(_state_dir(cfg))
    book = StickerBook(os.path.join(state, "sticker_book.json"))
    rows = book.entries(limit=1000)
    exact = [row for row in rows if row.get("key") == wanted]
    matches = exact or [
        row for row in rows
        if wanted.lower() in str(row.get("name") or "").lower()
        or wanted in str(row.get("description") or "")
    ]
    if not matches:
        raise ControlError("没有找到这张表情，先从聊天里学过或换个名字")
    if len(matches) > 1:
        names = [str(row.get("name") or row.get("key"))[:24] for row in matches[:5]]
        raise ControlError("有多张表情匹配，请用 key 指定：" + "、".join(names))
    row = matches[0]
    key = str(row.get("key") or "")
    md5 = key[4:].lower() if key.startswith("md5:") else ""
    if len(md5) != 32 or any(ch not in "0123456789abcdef" for ch in md5):
        raise ControlError("这张表情没有微信原生 md5，只能按图片表情发送")
    path = os.path.realpath(str(row.get("path") or ""))
    if not path or not os.path.isfile(path) or not _inside(state, path):
        raise ControlError("这张表情没有可用的本地原图")
    return {
        "md5": md5,
        "key": key,
        "name": row.get("name") or "",
        "path": path,
        "size": os.path.getsize(path),
    }


def _at_list(payload, target):
    raw = payload.get("at")
    if raw is None and payload.get("at_wxid"):
        raw = [payload.get("at_wxid")]
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ControlError("at 必须是 wxid 数组")
    values = []
    for item in raw:
        value = str(item or "").strip()
        if not value:
            continue
        if len(value) > 80 or any(ch.isspace() for ch in value):
            raise ControlError("at 里有无效 wxid")
        values.append(value)
    if len(values) > 5:
        raise ControlError("一次最多 @ 5 个人")
    if values and not str(target).endswith("@chatroom"):
        raise ControlError("@ 只能用于群聊")
    return values


def _bubbles(payload, cfg):
    raw = payload.get("bubbles")
    if raw is None:
        text = str(payload.get("text") or "").strip()
        if not text:
            raise ControlError("text 或 bubbles 不能为空")
        raw = [text]
    if not isinstance(raw, list):
        raise ControlError("bubbles 必须是字符串数组")
    limit = int(cfg.get("control_max_bubbles") or 5)
    if len(raw) > limit:
        raise ControlError(f"一次最多 {limit} 个气泡")
    out = []
    for item in raw:
        text = str(item or "").strip()
        if not text:
            continue
        if "\n" in text or "\r" in text:
            raise ControlError("每个气泡不能包含换行")
        if len(text) > MAX_TEXT_CHARS:
            raise ControlError(f"单条 message 超过 {MAX_TEXT_CHARS} 字上限")
        out.append(text)
    if not out:
        raise ControlError("bubbles 不能全为空")
    return out


def _send_text(cfg, transport, target, texts, at):
    items = []
    for position, text in enumerate(texts):
        outcome = transport.send(
            target,
            text,
            # 只让第一条带 @：每条都带会在群里重复提醒，看起来像刷屏。
            at_list=at if position == 0 else [],
            confirm_seconds=cfg["echo_confirm_seconds"],
        )
        row = outcome.as_dict()
        row["text"] = text[:80]
        items.append(row)
        if not outcome.ok and not row.get("assumed"):
            break
    ok = bool(items) and len(items) == len(texts) and all(item.get("ok") for item in items)
    first = items[0] if items else {"state": "failed", "detail": "没有发送"}
    return {
        "ok": ok,
        "state": first.get("state") if len(items) == 1 else ("sent" if ok else "partial"),
        "detail": first.get("detail") or "",
        "assumed": any(item.get("assumed") for item in items),
        "items": items,
        "sent": sum(1 for item in items if item.get("ok")),
        "total": len(texts),
    }


def _send_parts(cfg, transport, target, parts):
    """按顺序发多条气泡。每条只允许一种类型，和微信的限制保持一致。

    为什么要一个"组合"接口：模型经常想发"一句话 + 一张图"。如果让调用方
    拆成两次 HTTP，中间一次失败就会留下半截对话；这里一次调用里串起来，
    失败时明确告诉对方"发到第几条、后面没发"，不会假装全成功。
    """
    if not isinstance(parts, list) or not parts:
        raise ControlError("parts 必须是非空数组")
    limit = int(cfg.get("control_max_parts") or 6)
    if len(parts) > limit:
        raise ControlError(f"一次最多 %d 个 part" % limit)
    handled = []
    for index, part in enumerate(parts):
        if not isinstance(part, dict):
            raise ControlError(f"第 {index + 1} 个 part 不是对象")
        inner = dict(part)
        inner["target"] = target
        kind = _part_kind(inner)
        try:
            # 复用单类型发送：校验、读取、编码、发送全在一处，不会两套逻辑漂移。
            result = _send_one(cfg, transport, target, inner)
        except ControlError as error:
            return {
                "ok": False,
                "state": "partial" if handled else "failed",
                "detail": f"第 {index + 1} 个 part 失败：{error}",
                "items": handled,
                "sent": len(handled),
                "total": len(parts),
            }
        item = dict(result)
        item["kind"] = kind
        handled.append(item)
        if not item.get("ok"):
            return {
                "ok": False,
                "state": "partial" if len(handled) > 1 else item.get("state") or "failed",
                "detail": f"第 {index + 1} 个 part 未发出：{item.get('detail') or ''}",
                "items": handled,
                "sent": sum(1 for row in handled if row.get("ok")),
                "total": len(parts),
            }
    return {
        "ok": True,
        "state": "sent",
        "detail": "",
        "items": handled,
        "sent": len(handled),
        "total": len(parts),
    }


def _part_kind(part):
    for key in ("text", "bubbles", "image", "sticker", "video", "file", "voice", "native_sticker"):
        if part.get(key):
            return key
    return "unknown"


def _send_one(cfg, transport, target, payload):
    """发送一个单类型 part。抽出来是为了让 parts 复用同一套校验。"""
    at = _at_list(payload, target)
    has_text = bool(payload.get("text") or payload.get("bubbles"))
    has_image = bool(payload.get("image") or payload.get("sticker"))
    has_video = bool(payload.get("video"))
    has_file = bool(payload.get("file"))
    has_native = bool(payload.get("native_sticker"))
    has_voice = bool(payload.get("voice"))
    if sum((has_text, has_image, has_video, has_file, has_native, has_voice)) != 1:
        raise ControlError("每个 part 只能是一种类型")

    if has_text:
        return _send_text(cfg, transport, target, _bubbles(payload, cfg), at)
    if has_voice:
        return send_voice(cfg, transport, target, payload.get("voice"), at)
    if has_native:
        if at:
            raise ControlError("原生收藏表情不能带 @")
        sticker = _read_native_sticker(cfg, payload.get("native_sticker"))
        outcome = transport.send_face(target, sticker["md5"], confirm_seconds=0)
        result = outcome.as_dict()
        result.update({
            "md5": sticker["md5"],
            "key": sticker["key"],
            "name": sticker["name"] or sticker["key"],
        })
        return result
    if has_image:
        if payload.get("image") and payload.get("sticker"):
            raise ControlError("image 和 sticker 只能选一个")
        media = (
            _read_media(cfg, payload.get("image"), image=True)
            if payload.get("image")
            else _read_sticker(cfg, payload.get("sticker"))
        )
        outcome = transport.send_media(
            target,
            image_base64=media["base64"],
            at_list=at,
            confirm_seconds=cfg["echo_confirm_seconds"],
        )
        result = outcome.as_dict()
        result.update({"name": media.get("name") or media.get("key") or "",
                       "bytes": media.get("size") or 0})
        return result
    if has_video:
        media = _read_media(cfg, payload.get("video"), image="video")
        outcome = transport.send_media(
            target,
            video_base64=media["base64"],
            at_list=at,
            confirm_seconds=cfg["echo_confirm_seconds"],
        )
        result = outcome.as_dict()
        result.update({"name": media["name"], "bytes": media["size"]})
        return result
    media = _read_media(cfg, payload.get("file"), image=False)
    outcome = transport.send_media(
        target,
        file_base64=media["base64"],
        file_name=media["name"],
        at_list=at,
        confirm_seconds=cfg["echo_confirm_seconds"],
    )
    result = outcome.as_dict()
    result.update({"name": media["name"], "bytes": media["size"]})
    return result


def send_voice(cfg, transport, target, text, at):
    """把一段文字合成语音条发出去。

    @ 只带在语音前面没有意义（微信语音条不显示 @），所以群里明确拒绝，
    避免用户以为提醒到了但其实没有。
    """
    if at:
        raise ControlError("语音条不能带 @（微信不显示），请先发一条文字再补语音")
    if not hasattr(transport, "send_voice"):
        raise ControlError("当前发送通道不支持语音", 501)
    spoken = str(text or "").strip()
    if not spoken:
        raise ControlError("text 不能为空")
    if len(spoken) > MAX_TEXT_CHARS:
        raise ControlError(f"单条语音文本超过 {MAX_TEXT_CHARS} 字上限")
    try:
        audio = voiceout.synthesize(spoken, cfg)
    except voiceout.VoiceError as error:
        raise ControlError(f"语音合成失败：{error}", 409)
    raw_pcm = base64.b64decode(audio["base64"])
    outcome = transport.send_voice(
        target,
        voiceout.wav_header(raw_pcm),
        audio["seconds"],
    )
    result = outcome.as_dict()
    result.update({
        "kind": "voice",
        "seconds": audio["seconds"],
        "backend": audio["backend"],
        "truncated": audio["truncated"],
        "spoken": audio["spoken"][:120],
    })
    if not result.get("ok"):
        hint = _voice_failure_hint(cfg, result)
        if hint:
            result["hint"] = hint
    return result


def _voice_failure_hint(cfg, result):
    """把"失败"翻译成用户能动手改的一句话。"""
    detail = str(result.get("detail") or "").lower()
    state = str(result.get("state") or "")
    if state == "not-ready":
        return "发送通道还没就绪：先在补丁版微信里手动发一条消息，再重试"
    if "ffmpeg" in detail:
        return "onebot 找不到 ffmpeg：请运行 brew install ffmpeg，并确认启动 onebot 的 PATH 包含 ffmpeg"
    if "voice" in detail or "silk" in detail or "audio" in detail:
        return "微信侧语音上传失败。确认已安装 ffmpeg 与 pilk（pip install pilk），且 onebot 为带语音补丁的版本"
    return ""


def send(cfg, headers, raw, transport):
    """发送纯文本、多气泡、图片、视频、文件、语音、表情。

    一条微信消息里不会同时有图片和文字，所以这里也拒绝把 image/file 与
    text/bubbles 混在一次请求里。原生收藏表情同样独占一条消息。

    需要"图 + 文字"这种组合时用 parts：一次请求里按顺序发多条气泡，
    每条自己仍是"单一类型"——这样既符合微信的限制，又不用调用方自己
    拆成多次 HTTP（多次请求中间可能失败，留下半截对话）。
    """
    _authorize(cfg, headers)
    payload = _json_body(raw)
    target = _target(payload.get("target"))
    at = _at_list(payload, target)

    # 组合发送优先：每个 part 自己校验、自己发，失败就停在那一part。
    parts = payload.get("parts")
    if parts is not None:
        if at:
            raise ControlError("组合发送不能带 @，请把 @ 放在第一个文字 part 里")
        return _send_parts(cfg, transport, target, parts)

    has_text = bool(payload.get("text") or payload.get("bubbles"))
    has_image = bool(payload.get("image") or payload.get("sticker"))
    has_video = bool(payload.get("video"))
    has_file = bool(payload.get("file"))
    has_native = bool(payload.get("native_sticker"))
    has_voice = bool(payload.get("voice"))
    if sum((has_text, has_image, has_video, has_file, has_native, has_voice)) != 1:
        raise ControlError(
            "text/bubbles、image/sticker、video、file、native_sticker、voice 每次只能选一种"
        )

    if has_text:
        return _send_text(cfg, transport, target, _bubbles(payload, cfg), at)

    if has_voice:
        return send_voice(cfg, transport, target, payload.get("voice"), at)

    if has_native:
        if at:
            raise ControlError("原生收藏表情不能带 @")
        sticker = _read_native_sticker(cfg, payload.get("native_sticker"))
        if not hasattr(transport, "send_face"):
            raise ControlError("发送器不支持原生表情", 500)
        outcome = transport.send_face(target, sticker["md5"], confirm_seconds=0)
        result = outcome.as_dict()
        if result.get("state") == "not-ready":
            raise ControlError(
                "原生表情通道未就绪：请先在补丁版微信里手动发一条文字或表情，"
                "捕获 sendemoji seed/envelope 后再试",
                409,
            )
        result.update({
            "kind": "native_sticker",
            "md5": sticker["md5"],
            "key": sticker["key"],
            "name": sticker["name"] or sticker["key"],
            "bytes": sticker["size"],
        })
        return result

    if has_image:
        if payload.get("image") and payload.get("sticker"):
            raise ControlError("image 和 sticker 只能选一个")
        media = (
            _read_media(cfg, payload.get("image"), image=True)
            if payload.get("image")
            else _read_sticker(cfg, payload.get("sticker"))
        )
        if not hasattr(transport, "send_media"):
            raise ControlError("发送器不支持媒体", 500)
        outcome = transport.send_media(
            target,
            image_base64=media["base64"],
            at_list=at,
            confirm_seconds=cfg["echo_confirm_seconds"],
        )
        result = outcome.as_dict()
        result.update({"kind": "sticker" if payload.get("sticker") else "image",
                       "name": media.get("name") or media.get("key") or "",
                       "bytes": media.get("size") or 0})
        return result

    if has_video:
        media = _read_media(cfg, payload.get("video"), image="video")
        if not hasattr(transport, "send_media"):
            raise ControlError("发送器不支持媒体", 500)
        outcome = transport.send_media(
            target,
            video_base64=media["base64"],
            at_list=at,
            confirm_seconds=cfg["echo_confirm_seconds"],
        )
        result = outcome.as_dict()
        result.update({"kind": "video", "name": media["name"], "bytes": media["size"]})
        return result

    media = _read_media(cfg, payload.get("file"), image=False)
    if not hasattr(transport, "send_media"):
        raise ControlError("发送器不支持媒体", 500)
    requested_name = str(payload.get("file_name") or "").strip()
    if requested_name:
        requested_name = _SAFE_NAME.sub("_", requested_name).strip(" .")[:96]
        if requested_name:
            media["name"] = requested_name
    outcome = transport.send_media(
        target,
        file_base64=media["base64"],
        file_name=media["name"],
        at_list=at,
        confirm_seconds=cfg["echo_confirm_seconds"],
    )
    result = outcome.as_dict()
    result.update({"kind": "file", "name": media["name"], "bytes": media["size"]})
    return result


def read_conversations(cfg, headers, raw):
    """读会话清单或某个会话的尾部。只读 transcript，不碰微信数据库。"""
    _authorize(cfg, headers)
    payload = _json_body(raw)
    state = _state_dir(cfg)
    key = str(payload.get("chat") or payload.get("key") or "").strip()
    if not key:
        query = str(payload.get("query") or "").strip().lower()
        items = transcript_mod.index(state)
        if query:
            items = [
                item for item in items
                if query in str(item.get("name") or "").lower()
                or query in str(item.get("key") or "").lower()
                or query in str(item.get("last_text") or "").lower()
            ]
        return {"ok": True, "chats": items[:MAX_READ_LIST], "state_dir": state}
    try:
        limit = int(payload.get("limit") or 50)
    except (TypeError, ValueError):
        limit = 50
    limit = max(1, min(MAX_READ_CHAT, limit))
    rows = transcript_mod.read(state, key, limit)
    out = []
    for row in rows:
        entry = {
            "ts": row.get("ts"),
            "role": row.get("role"),
            "sender": str(row.get("sender") or "")[:40],
            "text": str(row.get("text") or "")[:4000],
            "state": row.get("state") or "",
            "ok": row.get("ok"),
            "source": transcript_mod.source_of(row),
        }
        if row.get("at"):
            entry["at"] = row.get("at")
        out.append(entry)
    return {"ok": True, "chat": key, "items": out, "count": len(out)}


def memory(cfg, headers, raw):
    """只读查询 MEMORY.md；给了 person 时附带这个人的画像。"""
    _authorize(cfg, headers)
    payload = _json_body(raw)
    query = str(payload.get("query") or "").strip()
    try:
        limit = int(payload.get("limit") or 8)
    except (TypeError, ValueError):
        limit = 8
    limit = max(1, min(MAX_MEMORY_ENTRIES, limit))
    state = _state_dir(cfg)
    store = MemoryStore(os.path.join(state, "MEMORY.md"))
    digest, entries = store.parse()
    if query:
        lowered = query.lower()
        entries = [
            item for item in entries
            if lowered in str(item.get("body") or "").lower()
            or lowered in str(item.get("stamp") or "").lower()
        ]
        if lowered not in digest.lower():
            digest = ""
    result = {
        "ok": True,
        "query": query,
        "digest": digest[:4000],
        "entries": entries[:limit],
        "count": len(entries),
    }
    person = str(payload.get("person") or "").strip()
    if person:
        result["profile"] = _profile(state, person)
    return result


def _profile(state, person):
    """读 profile.json 中某个人的结论，不做聊天内容检索。"""
    try:
        with open(os.path.join(state, "names.json"), encoding="utf-8") as handle:
            names = json.load(handle)
    except (OSError, ValueError):
        names = {}
    hit = ""
    lowered = person.lower()
    for wxid, item in names.items():
        display = str((item or {}).get("name") or "")
        if wxid == person or display == person or (display and lowered in display.lower()):
            hit = wxid
            break
    if not hit and person.startswith("wxid_"):
        hit = person
    if not hit:
        return {"found": False, "hint": "名字还没学到；请用 wxid 查询"}
    try:
        with open(os.path.join(state, "profile.json"), encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        data = {}
    entry = (data or {}).get("user:" + hit) or {}
    return {
        "found": bool(entry),
        "wxid": hit,
        "name": str((names.get(hit) or {}).get("name") or ""),
        "statements": [
            {"text": str(item.get("text") or "")[:240], "key": item.get("key") or ""}
            for item in (entry.get("statements") or [])[:10]
        ],
        "note": str(entry.get("note") or "")[:240],
    }


def schedule(cfg, headers, raw):
    """创建、列出或取消本地提醒。真正发送由 bot 的后台线程负责。"""
    _authorize(cfg, headers)
    payload = _json_body(raw)
    action = str(payload.get("action") or "list").strip().lower()
    book = ScheduleBook(os.path.join(_state_dir(cfg), "schedules.json"))
    if action == "list":
        return {"ok": True, "items": book.list(include_done=bool(payload.get("all")))[-100:]}
    if action == "cancel":
        removed = book.cancel(str(payload.get("id") or ""))
        return {"ok": removed, "id": str(payload.get("id") or ""),
                "error": "" if removed else "没有找到可取消的提醒"}
    if action != "add":
        raise ControlError("action 只能是 add、list 或 cancel")
    raw_targets = payload.get("targets") or payload.get("target")
    if isinstance(raw_targets, str):
        raw_targets = [raw_targets]
    if not isinstance(raw_targets, list):
        raise ControlError("targets 必须是数组")
    try:
        item = book.add(
            raw_targets,
            payload.get("text"),
            payload.get("when"),
            source="control",
        )
    except ScheduleError as error:
        raise ControlError(str(error))
    return {"ok": True, "item": item}


def notify_admin(cfg, headers, raw, transport):
    """显式配置的管理员通知；不接受调用方指定目标。"""
    _authorize(cfg, headers)
    payload = _json_body(raw)
    text = str(payload.get("text") or "").strip()
    if not text:
        raise ControlError("text 不能为空")
    if len(text) > MAX_TEXT_CHARS or "\n" in text or "\r" in text:
        raise ControlError(f"通知必须是一行，且不超过 {MAX_TEXT_CHARS} 字")
    target = str(cfg.get("admin_target") or "").strip()
    if target.startswith(("group:", "user:")):
        target = target.split(":", 1)[1].strip()
    if not target:
        raise ControlError("管理员目标未配置（admin_target）", 409)
    payload = {"target": target, "text": text}
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return send(cfg, headers, raw, transport)


def send_card(cfg, headers, raw, transport):
    """渲染一张高清摘要卡片 PNG 并直发到指定微信目标（POST /control/card）。"""
    import base64
    from . import cardrender

    _authorize(cfg, headers)
    payload = _json_body(raw)
    target = str(payload.get("target") or "").strip()
    if target.startswith(("group:", "user:")):
        target = target.split(":", 1)[1].strip()
    if not target:
        raise ControlError("target 不能为空")
    title = str(payload.get("title") or "").strip()
    subtitle = str(payload.get("subtitle") or "").strip()
    theme = str(payload.get("theme") or "dark").strip().lower()
    if theme not in ("dark", "light"):
        theme = "dark"
    sections = payload.get("sections")
    items = payload.get("items")
    if isinstance(sections, list) and sections:
        png = cardrender.render_digest_card(
            title=title or "摘要卡片",
            subtitle=subtitle,
            sections=sections,
            theme=theme,
        )
    else:
        clean_items = [str(x).strip() for x in (items or []) if str(x).strip()]
        if not title or not clean_items:
            raise ControlError("需要提供 title 与 items（或 sections）")
        png = cardrender.render_card_png(
            title=title,
            subtitle=subtitle,
            items=clean_items,
            theme=theme,
        )
    if not png:
        raise ControlError("卡片图渲染不可用（缺少 Pillow 或 macOS swift）", 500)
    outcome = transport.send_media(
        target, image_base64=base64.b64encode(png).decode("ascii")
    )
    if not outcome.ok:
        raise ControlError(f"发送卡片图失败：{outcome.detail}", 502)
    return {
        "ok": True,
        "target": target,
        "state": outcome.state,
        "bytes": len(png),
    }


def copilot(cfg, headers, raw, book, send_fn=None):
    """影子副驾草稿箱接口（POST /control/copilot）：list / approve / reject。"""
    _authorize(cfg, headers)
    payload = _json_body(raw)
    action = str(payload.get("action") or "list").strip().lower()
    if action == "list":
        status = str(payload.get("status") or "pending").strip().lower()
        limit = int(payload.get("limit") or 30)
        return {"ok": True, "items": book.list(status=status, limit=limit)}
    draft_id = str(payload.get("id") or "").strip()
    if not draft_id:
        raise ControlError("id 不能为空")
    if action == "reject":
        res = book.reject(draft_id)
        if not res.get("ok"):
            raise ControlError(res.get("error") or "驳回失败", 404)
        return res
    if action == "approve":
        res = book.approve(
            draft_id,
            variant_index=int(payload.get("variant_index") or 0),
            custom_text=str(payload.get("text") or ""),
            send_fn=send_fn,
        )
        if not res.get("ok"):
            raise ControlError(res.get("error") or "审批发送失败", 400)
        return res
    raise ControlError("action 只能是 list、approve 或 reject")


def crm(cfg, headers, raw, *, facts=None, followups=None, brain=None, semantic=None, profiles=None):
    """以人为中心的私人记忆图谱接口（POST /control/crm）：list / card / whisper。"""
    from . import crm as crm_mod

    _authorize(cfg, headers)
    payload = _json_body(raw)
    action = str(payload.get("action") or "list").strip().lower()
    if action == "list":
        limit = int(payload.get("limit") or 30)
        return {"ok": True, "people": crm_mod.list_people(facts=facts, followups=followups, limit=limit)}
    person = str(payload.get("person") or "").strip()
    if not person:
        raise ControlError("person 不能为空")
    card = crm_mod.build_person_card(
        person,
        facts=facts,
        followups=followups,
        brain=brain,
        semantic=semantic,
        profiles=profiles,
        chat_key=str(payload.get("chat_key") or ""),
    )
    if action == "whisper":
        return {"ok": True, "person": person, "whisper": card.get("whisper") or ""}
    if action == "card":
        return {"ok": True, "card": card, "text": crm_mod.render_person_text(card)}
    raise ControlError("action 只能是 list、card 或 whisper")


def remote(cfg, headers, raw, *, approvals=None, transport=None):
    """随身 Mac 远程指挥台接口（POST /control/remote）：只读查状态/搜文件 + 二次确认审批流。"""
    from . import remote_ops as remote_mod

    _authorize(cfg, headers)
    if not cfg.get("remote_ops_enabled", False):
        raise ControlError("remote_ops_enabled 未开启", 403)
    payload = _json_body(raw)
    action = str(payload.get("action") or "status").strip().lower()
    if action == "status":
        return remote_mod.system_status(cfg)
    if action == "tail_log":
        return {"ok": True, "log": remote_mod.tail_bot_log(cfg, lines=int(payload.get("lines") or 20))}
    if action == "find_files":
        keyword = str(payload.get("keyword") or "").strip()
        if not keyword:
            raise ControlError("keyword 不能为空")
        return {"ok": True, "files": remote_mod.find_files(cfg, keyword, limit=int(payload.get("limit") or 10))}
    if approvals is None:
        raise ControlError("审批簿未初始化", 500)
    if action == "list":
        return {"ok": True, "items": approvals.list(status=str(payload.get("status") or "pending"))}
    if action == "request_send_file":
        query = str(payload.get("path") or payload.get("query") or "").strip()
        roots = remote_mod.allowed_roots(cfg)
        ok, real_or_err = remote_mod.is_safe_path(query, roots)
        if not ok:
            hits = remote_mod.find_files(cfg, query, limit=1)
            if not hits:
                raise ControlError(f"未找到可安全访问的文件：{real_or_err}", 403)
            real_or_err = hits[0]["path"]
        if not os.path.isfile(real_or_err):
            raise ControlError("目标不是普通文件", 400)
        size = os.path.getsize(real_or_err)
        if size > remote_mod.MAX_FILE_BYTES:
            raise ControlError("文件超过 20MB 上限", 400)
        target = str(payload.get("target") or cfg.get("admin_target") or "").strip()
        if target.startswith(("user:", "group:")):
            target = target.split(":", 1)[1].strip()
        if not target:
            raise ControlError("未指定接收目标（target 或 admin_target）", 400)
        ticket = approvals.request(
            action="send_local_file",
            summary=f"发送本机文件 {os.path.basename(real_or_err)} ({size}B) -> {target}",
            params={"path": real_or_err, "target": target, "name": os.path.basename(real_or_err)},
            requester=str(payload.get("actor") or "control"),
        )
        return {"ok": True, "ticket": ticket, "prompt": remote_mod.format_confirm_prompt(ticket)}
    if action == "confirm":
        ticket_id = str(payload.get("id") or "").strip()
        if not ticket_id:
            raise ControlError("id 不能为空")

        def _exec(ticket):
            if ticket.get("action") == "send_local_file":
                p = ticket.get("params") or {}
                ok, real = remote_mod.is_safe_path(p.get("path") or "", remote_mod.allowed_roots(cfg))
                if not ok:
                    return {"ok": False, "error": real}
                with open(real, "rb") as fh:
                    b64 = base64.b64encode(fh.read()).decode("ascii")
                if transport is None:
                    return {"ok": False, "error": "transport 未就绪"}
                out = transport.send_media(
                    p.get("target"),
                    file_base64=b64,
                    file_name=p.get("name") or os.path.basename(real),
                )
                return {"ok": bool(out.ok), "detail": out.state, "error": "" if out.ok else out.detail}
            return {"ok": False, "error": f"不支持的远程动作：{ticket.get('action')}"}

        res = approvals.confirm(ticket_id, actor=str(payload.get("actor") or "control"), executor=_exec)
        if not res.get("ok"):
            raise ControlError(res.get("error") or "确认执行失败", 400)
        return res
    if action == "cancel":
        ticket_id = str(payload.get("id") or "").strip()
        res = approvals.cancel(ticket_id)
        if not res.get("ok"):
            raise ControlError(res.get("error") or "取消失败", 404)
        return res
    raise ControlError("不支持的 remote action")


def channels(cfg, headers, raw, *, hub):
    """可插拔多通道适配层接口（POST /control/channels）：status / ingest。"""
    _authorize(cfg, headers)
    payload = _json_body(raw)
    action = str(payload.get("action") or "status").strip().lower()
    if action == "status":
        return hub.status()
    if action == "ingest":
        channel_name = str(payload.get("channel") or "external").strip()
        event = payload.get("event") if isinstance(payload.get("event"), dict) else payload
        res = hub.ingest(channel_name, event)
        if not res.get("ok"):
            raise ControlError(res.get("error") or "事件入脑失败", 400)
        return res
    raise ControlError("action 只能是 status 或 ingest")


def intel(
    cfg,
    headers,
    raw,
    *,
    brain=None,
    followups=None,
    facts=None,
    radar=None,
    links=None,
    copilot=None,
    transport=None,
):
    """每日个人情报海报接口（POST /control/intel）：preview / send。"""
    import base64
    from . import intel as intel_mod

    _authorize(cfg, headers)
    payload = _json_body(raw)
    action = str(payload.get("action") or "send").strip().lower()
    data = intel_mod.build_daily_intel(
        brain=brain,
        followups=followups,
        facts=facts,
        radar=radar,
        links=links,
        copilot=copilot,
    )
    if action == "preview":
        return {"ok": True, "intel": data}
    if action != "send":
        raise ControlError("action 只能是 preview 或 send")
    target = str(payload.get("target") or cfg.get("admin_target") or "").strip()
    if target.startswith(("group:", "user:")):
        target = target.split(":", 1)[1].strip()
    if not target:
        raise ControlError("未指定目标且未配置 admin_target", 409)
    if transport is None:
        raise ControlError("transport 未就绪", 500)
    theme = str(payload.get("theme") or "dark").strip().lower()
    if theme not in ("dark", "light"):
        theme = "dark"
    png = intel_mod.render_intel_card(data, theme=theme)
    if png and hasattr(transport, "send_media"):
        outcome = transport.send_media(
            target, image_base64=base64.b64encode(png).decode("ascii")
        )
        if outcome.ok:
            return {
                "ok": True,
                "kind": "image",
                "target": target,
                "state": outcome.state,
                "bytes": len(png),
                "title": data.get("title") or "",
                "message": "已推送今日情报海报卡片",
            }
    outcome = transport.send(
        target,
        data.get("summary_text") or data.get("title") or "今日个人情报",
        confirm_seconds=cfg.get("echo_confirm_seconds", 3),
    )
    if not outcome.ok:
        raise ControlError(f"发送情报失败：{outcome.detail}", 502)
    return {
        "ok": True,
        "kind": "text",
        "target": target,
        "state": outcome.state,
        "title": data.get("title") or "",
        "message": "已推送今日情报文字版",
    }


def mcp(cfg, headers, raw, *, registry=None):
    """原生 MCP 工具服务状态与发现接口（POST /control/mcp）：status / tools。"""
    from . import mcp_client as mcp_mod

    _authorize(cfg, headers)
    payload = _json_body(raw)
    action = str(payload.get("action") or "status").strip().lower()
    reg = registry if registry is not None else mcp_mod.MCPRegistry(cfg)
    if action == "status":
        return {"ok": True, **reg.status()}
    if action == "tools":
        tools = reg.list_tools()
        return {"ok": True, "tools": tools, "count": len(tools)}
    raise ControlError("action 只能是 status 或 tools")


def offsets(cfg, headers, raw, *, repo_root=""):
    """微信偏移配置与 3 步开箱体检接口（POST /control/offsets）：list / onboarding / check。"""
    from . import offsets as offsets_mod

    _authorize(cfg, headers)
    payload = _json_body(raw)
    action = str(payload.get("action") or "list").strip().lower()
    root = repo_root or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if action == "list":
        return {"ok": True, "offsets": offsets_mod.local_configs(root)}
    if action == "onboarding":
        return {"ok": True, "steps": offsets_mod.onboarding_steps(root, cfg)}
    if action == "check":
        local = offsets_mod.local_configs(root)
        url = str(payload.get("manifest_url") or cfg.get("offset_manifest_url") or "").strip()
        remote = offsets_mod.check_manifest(url, repo_root=root) if url else None
        return {
            "ok": True,
            "offsets": local,
            "remote": remote,
            "message": f"本地已加载 {len(local)} 份微信偏移配置",
        }
    raise ControlError("action 只能是 list、onboarding 或 check")


def _normalize_chat_key(value):
    raw = str(value or "").strip()
    if not raw or len(raw) > 128 or any(ch.isspace() for ch in raw):
        raise ControlError("chat 格式无效（需为 group:<id>@chatroom 或 user:<wxid>）")
    if not raw.startswith(("group:", "user:")):
        raw = f"group:{raw}" if raw.endswith("@chatroom") else f"user:{raw}"
    return raw


def draft(cfg, headers, raw, *, llm_complete=None):
    """真人级 AI 帮拟回复接口（POST /control/draft）：结合个人语料蒸馏库生成 3 条候选。"""
    from . import draft as draft_mod

    _authorize(cfg, headers)
    payload = _json_body(raw)
    chat = str(payload.get("chat") or "").strip()
    if not chat:
        raise ControlError("chat 不能为空（需为 group:<id>@chatroom 或 user:<wxid>）")
    key = _normalize_chat_key(chat)
    tone = str(payload.get("tone") or "self").strip().lower()
    if tone not in ("self", "brief", "eq", "casual", "work"):
        tone = "self"
    hint = str(payload.get("hint") or "").strip()[:300]
    avoid_raw = payload.get("avoid")
    avoid = [str(x).strip()[:200] for x in avoid_raw[:12]] if isinstance(avoid_raw, list) else []
    try:
        limit = int(payload.get("limit") or 24)
    except (TypeError, ValueError):
        limit = 24
    limit = max(4, min(60, limit))
    state = _state_dir(cfg)
    rows = transcript_mod.read(state, key, limit)
    if not rows:
        raise ControlError("该会话还没有本地聊天记录，无法帮拟回复", 404)
    chat_name = ""
    for row in reversed(rows):
        name = str(row.get("chat_name") or "").strip()
        if name:
            chat_name = name
            break
    kwargs = {
        "cfg": cfg,
        "state_dir": state,
        "chat_key": key,
        "chat_name": chat_name,
        "recent_rows": rows,
        "tone": tone,
        "hint": hint,
        "avoid": avoid,
    }
    if llm_complete is not None:
        kwargs["llm_complete"] = llm_complete
    result = draft_mod.generate_drafts(**kwargs)
    if not result.get("ok"):
        raise ControlError(result.get("error") or "帮拟回复失败", 502)
    return {
        "ok": True,
        "chat": key,
        "chat_name": chat_name,
        "tone": tone,
        "drafts": result.get("drafts") or [],
        "style": result.get("style") or {},
    }


def takeover(cfg, headers, raw, *, mute_book=None):
    """人工接管控制接口（POST /control/takeover）：list / take / release / release_all。"""
    from . import commands as commands_mod

    _authorize(cfg, headers)
    payload = _json_body(raw)
    action = str(payload.get("action") or "list").strip().lower()
    book = mute_book if mute_book is not None else commands_mod.MuteBook(
        os.path.join(_state_dir(cfg), "mute.json")
    )

    def _snapshot():
        active_map = book.active_takeovers()
        items = [
            {"chat": k, "remaining_seconds": int(rem)}
            for k, rem in sorted(active_map.items())
        ]
        return {"ok": True, "active": items, "count": len(items)}

    if action == "list":
        return _snapshot()
    if action == "release_all":
        for active_key in list(book.active_takeovers().keys()):
            book.unmute(chat_key=active_key)
        out = _snapshot()
        out["message"] = "已交还全部人工接管会话"
        return out
    chat = str(payload.get("chat") or payload.get("target") or "").strip()
    if not chat:
        raise ControlError("chat 不能为空")
    key = _normalize_chat_key(chat)
    if action == "take":
        try:
            minutes = int(payload.get("minutes") or 30)
        except (TypeError, ValueError):
            minutes = 30
        minutes = max(1, min(1440, minutes))
        book.mute(minutes * 60, chat_key=key)
        out = _snapshot()
        out["chat"] = key
        out["minutes"] = minutes
        out["message"] = f"已人工接管 {key}（{minutes} 分钟内机器人不自动插话）"
        return out
    if action == "release":
        book.unmute(chat_key=key)
        out = _snapshot()
        out["chat"] = key
        out["message"] = f"已交还 {key} 给机器人"
        return out
    raise ControlError("action 只能是 list、take、release 或 release_all")


def triggers(cfg, headers, raw):
    """微信 → DSH 事件触发器控制接口（POST /control/triggers）：status / test。"""
    from . import dsh_bridge as bridge_mod

    _authorize(cfg, headers)
    payload = _json_body(raw)
    action = str(payload.get("action") or "status").strip().lower()
    state = _state_dir(cfg)
    if action == "status":
        return {"ok": True, **bridge_mod.trigger_status(cfg, state)}
    if action == "test":
        title = str(payload.get("title") or "微信触发测试任务").strip()[:80]
        instructions = str(
            payload.get("instructions")
            or "这是一条来自控制接口的触发器自检任务。请调用 onebot_status 确认状态并用一句话回复。"
        ).strip()[:4000]
        chat_key = str(payload.get("chat") or "").strip()
        row = bridge_mod.enqueue_trigger_task(
            state,
            title=title,
            instructions=instructions,
            chat_key=chat_key,
            sender="control",
            reason="手动自检",
            notify_admin=bool(payload.get("notify_admin", False)),
        )
        return {"ok": True, "task": {"id": row["id"], "title": row["title"], "state": row["state"]}}
    raise ControlError("action 只能是 status 或 test")
