"""wcferry 消息 ↔ OneBot 11 协议的纯转换层。

Windows 端不重写 bot：bot.py 只认 OneBot 11 事件和 `/send_*_msg` 请求。
所以这里只做两件事，且不导入 wcferry、不碰网络，方便单测：

  wcferry 消息  →  OneBot 11 事件（POST 给 bot.py）
  OneBot 消息段 →  wcferry 发送动作（send_text/send_image/...）

为什么单独抽一层：协议转换最容易出错的地方是「谁是谁」——群消息的
`content` 前面带着 `wxid:`、@ 只存在于 `<atuserlist>`、引用和文件都塞在
`type=49` 的 XML 里。把这些判断写成纯函数，才能在 Mac 上直接验证。
"""

from __future__ import annotations

import html
import os
import re

from .uri import file_uri_to_path, path_to_file_uri

# wcferry 的消息类型。数值来自微信本地库的 msg.type，不是 OneBot 的。
TYPE_TEXT = 1
TYPE_IMAGE = 3
TYPE_VOICE = 34
TYPE_CARD = 42
TYPE_VIDEO = 43
TYPE_EMOJI = 47
TYPE_LOCATION = 48
TYPE_APP = 49
TYPE_SYSTEM = 10000
TYPE_SYSTEM_2 = 10002

# 群消息前缀里的发送人 id 不一定是 `wxid_` 开头（改过号的、企业号、老号都可能）。
# 但冒号后必须紧跟空白，否则 `https://…` 这种正文会被误当成前缀切掉。
_GROUP_PREFIX = re.compile(r"^([A-Za-z0-9_@.\-]{3,64}):[ \t]*(?:\r?\n|[ \t])")
_ATUSERS = re.compile(r"<atuserlist>(.*?)</atuserlist>", re.S)
# appmsg 上通常带 appid/sdkver 属性，写成 `<appmsg>` 会漏掉真实消息。
_APP_TYPE = re.compile(r"<appmsg\b[^>]*>.*?<type>\s*(\d+)\s*</type>", re.S)
_TITLE = re.compile(r"<title>\s*(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?\s*</title>", re.S)
_TOTALLEN = re.compile(r'(?<![A-Za-z])totallen="(\d+)"')
_VOICE_LEN = re.compile(r'(?<![A-Za-z])voicelength="(\d+)"')
_PLAY_LEN = re.compile(r'(?<![A-Za-z])playlength="(\d+)"')
_EMOJI_MD5 = re.compile(r'<emoji\b[^>]*\bmd5="([0-9a-fA-F]{32})"')

APP_LINK = 5
APP_FILE = 6
APP_QUOTE = 57


def strip_group_prefix(content, sender=""):
    """群消息的 content 是 `wxid:\n正文`，直接当正文会让模型读到一串 id。"""
    text = str(content or "")
    match = _GROUP_PREFIX.match(text)
    if not match:
        return text
    head = match.group(1)
    if sender:
        if head != sender:
            # 前缀不是发送人，说明这只是一句恰好带冒号的普通文本，不要切。
            return text
    elif not (head.startswith("wxid_") or head.endswith("@chatroom")):
        # 不知道发送人时只认得出明确形态的 id，别把普通句子切一半。
        return text
    return text[match.end():]


def looks_like_xml(text):
    """正文是不是 XML 片段。appmsg / sysmsg 都走这个判断。"""
    return str(text or "").lstrip()[:1] == "<"


def plain_content(content, sender=""):
    """正文里真正给人看的那段。

    wcferry 对 type=49 的消息，`content` 可能是 XML，也可能是用户补的一句话，
    两种都得扛住：是 XML 就当没有正文，剩下的交给 appmsg 解析。
    """
    text = strip_group_prefix(content, sender).strip()
    if not text or looks_like_xml(text):
        return ""
    return text


def parse_at_users(xml):
    """`<atuserlist>` 里的 wxid 列表；@所有人 不算具体人。"""
    match = _ATUSERS.search(str(xml or ""))
    if not match:
        return []
    # 实际 XML 里常写成 `<atuserlist><![CDATA[wxid_a,wxid_b]]></atuserlist>`，
    # 也有被实体转义的写法。不剥 CDATA，split 出来的是 `<![CDATA[wxid_a` 和
    # `wxid_b]]>`：@ 检测（拿 wxid 比）永远不命中，回复里的 @ 目标也是垃圾。
    # 先反转义再剥，两种写法都能覆盖。
    raw = html.unescape(match.group(1)).strip()
    raw = re.sub(r"^\s*<!\[CDATA\[|\]\]>\s*$", "", raw).strip()
    if not raw or raw == "notify@all":
        return []
    found = []
    for item in re.split(r"[,;\s]+", raw):
        value = item.strip().strip(",")
        if value and value not in found:
            found.append(value)
    return found


def appmsg_type(xml):
    match = _APP_TYPE.search(str(xml or ""))
    return int(match.group(1)) if match else 0


def appmsg_title(xml):
    match = _TITLE.search(str(xml or ""))
    if not match:
        return ""
    return html.unescape(re.sub(r"^\s*<!\[CDATA\[|\]\]>\s*$", "", match.group(1).strip()))[:120]


def emoji_md5(xml):
    match = _EMOJI_MD5.search(str(xml or ""))
    return match.group(1).lower() if match else ""


def message_kind(kind, xml=""):
    """把 wcferry 的 type(+XML) 归一成内部语义。"""
    if kind == TYPE_TEXT:
        return "text"
    if kind == TYPE_IMAGE:
        return "image"
    if kind == TYPE_EMOJI:
        return "emoji"
    if kind == TYPE_VOICE:
        return "voice"
    if kind == TYPE_VIDEO:
        return "video"
    if kind == TYPE_SYSTEM or kind == TYPE_SYSTEM_2:
        return "system"
    if kind == TYPE_APP:
        sub = appmsg_type(xml)
        if sub == APP_QUOTE:
            return "quote"
        if sub == APP_FILE:
            return "file"
        if sub == APP_LINK:
            return "link"
        return "app"
    return "other"


def _text_segment(text):
    return {"type": "text", "data": {"text": text}}


def to_onebot_event(msg, self_wxid="", at_users=None):
    """把一条 wcferry 消息转成 OneBot 11 事件。

    msg 需要的字段与 wcferry.WxMsg 同名：type/id/ts/xml/sender/roomid/
    content/thumb/extra/is_self/is_group，另外可以带解析好的媒体路径：

        msg["media"] = {"image": "C:/...", "emoji": "C:/...", ...}

    媒体由桥接层下载（wcferry 的 download_image / get_audio_msg），这里只负责
    怎么把路径放进 OneBot 消息段，让 bot 的既有提取逻辑直接命中。
    """
    kind = int(msg.get("type") or 0)
    xml = str(msg.get("xml") or "")
    sender = str(msg.get("sender") or "")
    roomid = str(msg.get("roomid") or "")
    is_group = bool(msg.get("is_group")) or bool(roomid)
    semantic = message_kind(kind, xml)
    media = msg.get("media") or {}
    at_list = at_users if at_users is not None else parse_at_users(xml)

    segments = []
    text = ""

    if semantic == "text":
        text = strip_group_prefix(msg.get("content") or "", sender)
        if text:
            segments.append(_text_segment(text))
    elif semantic in ("image", "emoji", "voice", "video", "file"):
        segments.extend(_media_segments(semantic, xml, media))
    elif semantic == "quote":
        # 引用必须保留原始 XML：bot 从 <refermsg> 还原「引用了谁、说了什么」。
        # 只给占位符会让模型以为有人发了个链接。
        # 引用消息本身也可能带一句回复正文，一起留下。
        reply = plain_content(msg.get("content") or "", sender)
        text = ("[引用] " + reply).strip() if reply else "[引用]"
        segments.append(_text_segment(text))
    elif semantic == "link":
        title = appmsg_title(xml)
        reply = plain_content(msg.get("content") or "", sender)
        text = " ".join(item for item in (reply, f"[链接] {title}".strip()) if item)
        segments.append(_text_segment(text))
    elif semantic == "app":
        title = appmsg_title(xml)
        reply = plain_content(msg.get("content") or "", sender)
        text = " ".join(item for item in (reply, f"[卡片] {title}".strip()) if item)
        segments.append(_text_segment(text))
    elif semantic == "system":
        # 撤回也走这里：dispatch 会先解析 raw_message 里的 <revokemsg>。
        text = ""
    else:
        text = appmsg_title(xml) or plain_content(msg.get("content") or "", sender)
        if text:
            segments.append(_text_segment(text))

    # raw_message 是 bot 用来还原引用/撤回/"真正的正文"的来源，只有文本和
    # 系统消息才该填 content。图片/表情的 content 是别的东西，填进来会让
    # event_to_message 把占位符覆盖成一句不相干的话（实测 "[图片]" 会变 "hi"）。
    if xml.strip():
        raw = xml
    elif semantic in ("text", "system"):
        raw = str(msg.get("content") or "") or text
    else:
        raw = ""
    event = {
        "post_type": "message",
        "message_type": "group" if is_group else "private",
        "sub_type": "normal",
        "self_id": str(self_wxid or ""),
        "time": int(float(msg.get("ts") or 0) * 1000),
        "message_id": str(msg.get("id") or ""),
        "user_id": sender,
        "group_id": roomid if is_group else "",
        "sender": {"user_id": sender, "nickname": ""},
        "message": segments,
        "raw_message": raw,
    }
    if msg.get("ocr"):
        # Windows 用微信自带 OCR 补的逐字内容。单独放一个字段，不塞进正文：
        # 微信里本来就没有「图片+文字」同一条消息，混进去会让模型以为对方发了字。
        event["wcferry_ocr"] = str(msg.get("ocr"))
    if at_list:
        # 放在消息段最前面，和 onebot 的行为一致；bot 的 gate.parse_mentions
        # 只认 type=at，不会去解析 XML。
        event["message"] = [
            {"type": "at", "data": {"qq": user}} for user in at_list
        ] + event["message"]
        if not text:
            # 纯 @ 没有正文时也要给一句，否则 bot 的 `if not text: return` 会吞掉。
            event["message"].append(_text_segment("[@]"))
    return event


def _media_segments(semantic, xml, media):
    path = str(media.get(semantic) or "")
    # Windows 路径是 `C:\x`，直接拼 `file://` 会得到 `file://C:\x`；虽然
    # 解析侧能认，但换成标准形式（`file:///C:/x`）两边都不会踩坑。
    file_uri = path_to_file_uri(path) if path else ""
    if semantic == "image":
        if file_uri:
            return [{"type": "image", "data": {"file": file_uri}}]
        return [_text_segment("[图片]")]
    if semantic == "emoji":
        # 带上 XML，bot 才能从 <emoji desc/md5> 取名字和稳定的缓存 key。
        return [{"type": "face", "data": {"text": xml, "file": file_uri}}]
    if semantic == "voice":
        return [{"type": "record", "data": {"text": xml, "file": file_uri}}]
    if semantic == "video":
        return [{"type": "video", "data": {"text": xml, "file": file_uri}}]
    return [{"type": "file", "data": {"text": xml, "file": file_uri}}]


def target_of(payload, group=False):
    """从 OneBot 发送请求里取接收者。"""
    if group:
        return str(payload.get("group_id") or "")
    return str(payload.get("user_id") or "")


def send_plan(segments, has_emoji_file=None):
    """OneBot 消息段 → wcferry 发送动作列表。

    返回 [{"op": ..., ...}]，由桥接层顺序执行：

      text   {"text": 正文, "aters": [wxid...]}
      image  {"base64": ...} / {"path": ...}
      file   {"base64": ..., "name": ...} / {"path": ...}
      emoji  {"md5": ...}

    wcferry 的 send_text 要求正文里的 `@` 数量和 aters 一致，所以这里把
    @ 段从正文里摘出来，统一在开头补 `@` 占位。
    """
    ops = []
    text_parts = []
    aters = []
    emoji_only = []
    for item in segments or []:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("type") or "")
        data = item.get("data") or {}
        if kind == "text":
            value = str(data.get("text") or "")
            # bot 用 `#emoji:<md5>` 这个文本触发器发原生收藏表情
            # （macOS 的 script.js 认这个前缀）。Windows 侧必须在这里截住，
            # 否则这串字符会被当成普通文本发进聊天。
            if value.startswith("#emoji:"):
                digest = value[len("#emoji:"):].strip().lower()
                if len(digest) == 32:
                    emoji_only.append({"op": "emoji", "md5": digest})
                    continue
            text_parts.append(value)
        elif kind == "at":
            target = str(data.get("qq") or "").strip()
            if target:
                aters.append(target)
        elif kind == "reply":
            # macOS 走 onebot 的 reply 段发引用卡片；wcferry 没有等价的稳定接口，
            # 这里必须把正文取出来当普通文本发——直接忽略会导致「回复彻底消失」，
            # 比丢掉引用样式严重得多。引用关系在 Windows 上按已知限制降级。
            value = str(data.get("text") or "")
            if value:
                text_parts.append(value)
        elif kind == "image":
            file_value = str(data.get("file") or data.get("url") or "")
            if file_value.startswith("data:"):
                ops.append({"op": "image", "base64": _strip_data_url(file_value)})
            elif file_value:
                if _is_local_path(file_value):
                    ops.append({"op": "image", "path": _strip_file_uri(file_value)})
                else:
                    # OneBotTransport 传的是裸 base64（没有 data: 前缀）。
                    ops.append({"op": "image", "base64": file_value})
        elif kind == "file":
            file_value = str(data.get("file") or "")
            name = str(data.get("name") or "")
            if file_value.startswith("data:"):
                ops.append({"op": "file", "base64": _strip_data_url(file_value), "name": name})
            elif file_value:
                if _is_local_path(file_value):
                    ops.append({"op": "file", "path": _strip_file_uri(file_value), "name": name})
                else:
                    ops.append({"op": "file", "base64": file_value, "name": name})
        elif kind == "face":
            value = str(data.get("text") or "")
            if value.startswith("#emoji:"):
                ops.append({"op": "emoji", "md5": value[len("#emoji:"):].strip().lower()})
        elif kind in ("record", "voice"):
            # wcferry 没有发送语音的接口（SDK 里只有 text/image/file/xml/emotion）。
            # 这里不能悄悄跳过：跳过会让 bot 以为"发成功了"，而对面什么都没收到。
            ops.append({"op": "voice", "unsupported": True})
        elif kind == "video":
            file_value = str(data.get("file") or "")
            if file_value.startswith("data:"):
                ops.append({"op": "video", "base64": _strip_data_url(file_value)})
            elif file_value:
                if _is_local_path(file_value):
                    ops.append({"op": "video", "path": _strip_file_uri(file_value)})
                else:
                    ops.append({"op": "video", "base64": file_value})

    ops.extend(emoji_only)
    text = "".join(text_parts)
    if text or aters:
        ops.insert(0, {"op": "text", "text": text, "aters": aters})
    return ops


def _strip_data_url(value):
    text = str(value or "")
    if "," in text and text.startswith("data:"):
        return text.split(",", 1)[1]
    return text


def _strip_file_uri(value):
    # 和 botlib.messages 用同一套解析：Windows 的 `file:///C:/x` 不能变成
    # `/C:/x`，否则 wcferry 的 send_image 会去读一个不存在的路径。
    return file_uri_to_path(value)


def _is_local_path(value):
    """区分「本地路径」和「裸 base64」。

    OneBot 的 image/file 段既可能是 file:// 路径，也可能是 base64 字符串；
    把 base64 当路径去 open() 会得到一个含 `/` 的巨长假路径，错误还很难看懂。
    """
    text = str(value or "")
    if not text:
        return False
    if text.startswith("file://"):
        return True
    if os.path.exists(text):
        return True
    if len(text) > 512 or "\n" in text or " " in text:
        return False
    # 路径一定带分隔符或盘符；base64 里不会出现反斜杠，出现基本就是 Windows 路径。
    return "/" in text or "\\" in text or re.match(r"^[A-Za-z]:", text) is not None


def contacts_export(contacts, rooms=None, now_ms=0):
    """wcferry 通讯录 → botlib.contacts 认识的导出格式。

    contacts: wcferry.get_contacts() 的返回（列表）
    rooms:    {roomid: {wxid: 群昵称}}，由 get_chatroom_members 得到

    只写名字，不落任何密钥。格式与 macOS 的 contacts_export.json 一致，
    这样 bot 的 contacts.split_entries 可以原样复用。
    """
    users = {}
    groups = {}
    for item in contacts or []:
        if not isinstance(item, dict):
            continue
        wxid = str(item.get("wxid") or "").strip()
        if not wxid:
            continue
        if wxid.endswith("@chatroom"):
            groups[wxid] = {
                "display": str(item.get("name") or item.get("remark") or ""),
                "nickname": str(item.get("name") or ""),
                "members": {},
            }
            continue
        users[wxid] = {
            "remark": str(item.get("remark") or ""),
            "nickname": str(item.get("name") or ""),
        }
    for roomid, members in (rooms or {}).items():
        group = groups.setdefault(roomid, {"display": "", "nickname": "", "members": {}})
        for wxid, name in (members or {}).items():
            group["members"][str(wxid)] = {"display": str(name or "")}
    return {"ok": True, "at": int(now_ms or 0), "users": users, "groups": groups}

