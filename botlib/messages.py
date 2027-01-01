"""onebot 事件 → 内部消息结构。

最容易被忽略的一点：群消息的 raw_message 是 `wxid_xxx:正文`
（见 wechat_chatter/onebot/protobuf_handler.go 的 RawMessage: content）。
如果直接把它当正文，模型会读到一串 wxid，而且会把发送人前缀当成你说的话。
"""

from __future__ import annotations

import html
import re

from . import forward as forward_mod, gate, pat as pat_mod, recall, stickers
from . import uri as uri_mod
from . import names as names_mod
from .timeutil import to_seconds

_WXID = re.compile(r"^wxid_[A-Za-z0-9_-]+$")
_SYSTEM_NOTICE = re.compile(r"撤回了一条消息|加入了群聊|退出了群聊|以下为新消息")
_NON_TEXT = {"face", "image", "record", "video", "file", "share", "sys"}
_MEDIA_LABEL = {
    "record": "语音",
    "video": "视频",
    "file": "文件",
    "share": "链接",
}
# onebot 的 raw_message 对非文字消息就是原始 XML（见 protobuf_handler.go 的
# RawMessage: content）。图片、表情、语音、视频、文件消息的 content 本身就是
# 整段 XML，不会和文字拼在一条里。直接当正文会让模型读到一整段 XML，所以这类
# 事件一律走 message 数组提取。
_XML_PREFIXES = ("<msg", "<?xml", "<sysmsg", "<msg><op")


def unwrap_group_prefix(raw, sender_id=""):
    text = str(raw or "").strip()
    if ":" not in text:
        return text
    head, _, tail = text.partition(":")
    head = head.strip()
    if sender_id and head == sender_id:
        return tail.strip()
    if _WXID.match(head):
        return tail.strip()
    # 群名或昵称里可能带冒号，只有确认是 wxid 前缀才切。
    return text


def _looks_like_xml(text):
    return str(text or "").lstrip()[:12].startswith(_XML_PREFIXES)


def _emoji_hint(data):
    """从表情的 desc / attachedtext 里取一句能读懂的说明。

    微信内置小表情的 desc 是「微笑」「捂脸」这类名字，表情包的 desc 往往为空，
    只剩设计师或产品名。返回值可能为空，交给视觉理解兜底。
    """
    for key in ("desc", "attachedtext", "summary"):
        value = str((data or {}).get(key) or "").strip()
        if value and not value.startswith("http"):
            return value[:40]
    return ""


def extract_text(message_array):
    if isinstance(message_array, str):
        return message_array.strip()
    pieces = []
    for item in message_array or []:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("type") or "")
        if kind == "image":
            # onebot 把下载解密后的图片放进 url（file:// 路径）；用占位符让模型知道
            # 这里有一张图，真正的图片数据在 attachments 里。
            pieces.append(" [图片]")
            continue
        if kind == "face":
            # 表情包本质也是图片；onebot 已下载好，占位符加名字方便模型对上号。
            data = item.get("data") or {}
            # 名字通常在 XML 的 desc 属性里，而不是 data 的字段上。
            hint = stickers.parse_emoji_xml(data.get("text")).get("desc") or _emoji_hint(data)
            pieces.append(f" [表情包:{hint}]" if hint else " [表情包]")
            continue
        if kind in _NON_TEXT:
            continue
        data = item.get("data") or {}
        if kind == "text":
            pieces.append(str(data.get("text") or ""))
    return "".join(pieces).strip()


def _local_path(data):
    raw = str((data or {}).get("url") or (data or {}).get("file") or "").strip()
    if not raw:
        return ""
    return uri_mod.file_uri_to_path(raw)


_IMG_TAG = re.compile(r"<img\b([^>]*)/?>", re.I)
_ATTR = re.compile(r'([A-Za-z_][\w:.-]*)\s*=\s*"([^"]*)"')
# 这几个属性在不同版本里指向同一份原图；按优先级排，解密时逐个试。
_IMAGE_URL_ATTRS = ("cdnbigimgurl", "cdnmidimgurl", "cdnthumburl")


def image_xmls(raw_message):
    """从 raw_message 里挖出 <img> 的属性。

    为什么必须从 raw_message 挖：onebot 把图片折成了「[图片]」文本，message
    数组里没有任何图片信息，唯一还带着 cdn 地址和 aeskey 的地方就是这段原始
    XML。有了 url 才能对上 Frida hook 落盘的密文，自己做解密。

    XML 消息本身不拼「wxid:」前缀（前缀只加在文本消息上），但要经得住传进来
    带前缀的串，所以先剥。图片和文字也不会挤在同一条里，这里只找 XML 段。
    """
    raw = str(raw_message or "")
    if "<img" not in raw:
        return []
    start = raw.find("<")
    if start > 0:
        raw = raw[start:]
    found = []
    for match in _IMG_TAG.finditer(raw):
        attrs = {name.lower(): html.unescape(value) for name, value in _ATTR.findall(match.group(1))}
        urls = [attrs[name] for name in _IMAGE_URL_ATTRS if attrs.get(name)]
        if not urls:
            continue
        try:
            length = int(attrs.get("length") or 0)
        except ValueError:
            length = 0
        found.append(
            {
                "urls": urls,
                "aeskey": attrs.get("aeskey") or attrs.get("cdnthumbaeskey") or "",
                "length": length,
                "md5": attrs.get("md5") or "",
            }
        )
    return found


def extract_images(message_array, kinds=("image",)):
    """取出图片的本地路径。onebot 已下载解密，给出的就是 file:// 路径。"""
    images = []
    for item in message_array or []:
        if not isinstance(item, dict):
            continue
        if str(item.get("type") or "") not in kinds:
            continue
        path = _local_path(item.get("data"))
        if path:
            images.append(path)
    return images


def extract_stickers(message_array):
    """表情包：[(本地路径, 表情名)]。内置小表情没有图，只留下名字。"""
    found = []
    for item in message_array or []:
        if not isinstance(item, dict) or str(item.get("type") or "") != "face":
            continue
        data = item.get("data") or {}
        info = stickers.parse_emoji_xml(data.get("text"))
        path = _local_path(data)
        found.append(
            {
                "path": path,
                "name": info.get("desc") or _emoji_hint(data),
                "key": stickers.key_for(info, path),
            }
        )
    return found


# onebot 现状：表情事件的 message 段是 type=text / "[表情]"，真正的
# <emoji md5=... cdnurl=...> 只留在 raw_message 里。按类型找 face 永远找不到，
# 于是表情永远只有名字、没有画面。这里直接从原始 XML 补一条。
_PLACEHOLDERS = {
    "[表情]": "face",
    "[表情包]": "face",
    "[图片]": "image",
}


def has_media_placeholder(text):
    """正文里只有“[图片]”“[表情包]”这类占位符时，说明这条其实是附件消息。

    为什么要单独判断：onebot 不发 image/face 段，图片消息的 `images` 永远是空的，
    只剩正文一句 "[图片]"。如果拿它当内容指纹，同一个人 90 秒内发第二张就会被
    当成重复吞掉——表现就是"发图片 bot 不吭声"。
    """
    line = str(text or "")
    if not line:
        return False
    # "[表情包:狗头]" 带名字，不能用 "[表情包]" 去精确匹配，统一按 "[表情" 认。
    return any(token in line for token in ("[图片]", "[表情", "[语音", "[视频", "[文件]", "[链接]"))


def sticker_from_raw(raw_message, cache_dir=""):
    """从 raw_message 的 <emoji> XML 还原表情；没图就返回 None。

    下载是可选的：没给 cache_dir 时只解析元数据（单测用），不联网。
    """
    raw = str(raw_message or "")
    if "<emoji" not in raw:
        return None
    attrs = stickers.parse_emoji_attrs(raw)
    if not attrs:
        return None
    info = {
        "md5": attrs.get("md5", ""),
        "desc": (attrs.get("desc") or "").strip(),
    }
    path = ""
    if cache_dir:
        path, _md5, error = stickers.fetch_emoji(raw, cache_dir)
        if error:
            # 下载失败不抛：退化成"只知道有人发了个表情"，和以前一样，但至少留痕。
            path = ""
    return {
        "path": path,
        "name": info.get("desc") or "",
        "key": stickers.key_for(info, path),
    }


_TITLE = re.compile(r"<title>\s*(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?\s*</title>", re.S)
# 引用回复是 appmsg type=57，正文在 <title>，被引用的原文在 <refermsg><content>。
# onebot 把所有 appmsg 都压成「[链接/文件]」，于是"回你一句"变成了"发了条链接"。
_REFERMSG = re.compile(r"<refermsg>(.*?)</refermsg>", re.S)


def _tag_text(xml, tag):
    """取一个标签里的纯文本，去掉 CDATA 并反转义。"""
    match = re.search(rf"<{tag}>(.*?)</{tag}>", str(xml or ""), re.S)
    if not match:
        return ""
    value = re.sub(r"^\s*<!\[CDATA\[|\]\]>\s*$", "", match.group(1).strip())
    return html.unescape(value).strip()


def _quoted_summary(content):
    """被引用的内容本身也可能是 XML（图/表情/语音），换成可读占位符。"""
    raw = str(content or "").strip()
    if not raw.startswith("<"):
        return raw
    if "<img" in raw:
        return "[图片]"
    if "<emoji" in raw:
        return "[表情包]"
    if "<voicemsg" in raw:
        return "[语音]"
    if "<videomsg" in raw:
        return "[视频]"
    return "[非文字内容]"


def quote_from_raw(raw_message):
    """引用回复 → 可读正文；不是引用返回空串。

    实测（2026-11-26 21:16）用户引用了「好蠢的样子」并回了「被我修坏了」，
    模型收到的却是「[链接/文件]」，于是回了一句"这啥链接啊，我没点开"。
    引用根本不是链接，必须还原成"引用了谁说的什么 + 这次回了什么"。
    """
    match = _REFERMSG.search(str(raw_message or ""))
    if not match:
        return ""
    block = match.group(1)
    quoted = _quoted_summary(_tag_text(block, "content"))
    if not quoted:
        return ""
    who = _tag_text(block, "displayname") or _tag_text(block, "chatusr")
    reply = _tag_text(raw_message, "title")
    head = f"[引用 {who}：{quoted}]" if who else f"[引用：{quoted}]"
    return f"{head} {reply}".strip() if reply else head


def appmsg_summary(raw_message):
    """非引用的 appmsg（链接、小程序、公众号卡片…）→ 能读懂的正文。

    onebot 一律给「[链接/文件]」。有 <url> 的确实是链接，带上标题和域名；
    没有 <url> 的是小程序/卡片一类，写清类型就够，别让模型以为有人发了文件。
    """
    raw = str(raw_message or "")
    if "<appmsg" not in raw:
        return ""
    title = _tag_text(raw, "title")[:80]
    # URL 在 <url>…</url> 标签里，不是属性；用 _xml_attr 永远取不到。
    url = _tag_text(raw, "url")[:200]
    if url:
        host = re.sub(r"^https?://", "", url).split("/")[0]
        return f"[链接] {title or host} {url}" if title else f"[链接] {url}"
    if title:
        return f"[卡片] {title}"
    return "[卡片] 一条无法解析的分享消息"


def _xml_attr(text, name):
    # 前面必须是非字母：否则 length 会匹配到 playlength 的尾部。
    match = re.search(rf'(?<![A-Za-z]){name}="([^"]*)"', str(text or ""))
    return match.group(1) if match else ""


def extract_media(message_array):
    """语音、视频、文件、分享：onebot 已下载的本地路径 + 能读到的描述信息。

    这四类原来整条被丢掉，模型完全不知道有人发过东西。现在留下路径和元数据，
    由上层按开关决定要不要真的去转写/抽帧。
    """
    found = []
    for item in message_array or []:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("type") or "")
        if kind not in _MEDIA_LABEL:
            continue
        data = item.get("data") or {}
        xml = str(data.get("text") or "")
        entry = {
            "kind": kind,
            "path": _local_path(data),
            "name": "",
            "size": 0,
            "duration": 0,
            "url": "",
        }
        if kind == "record":
            entry["duration"] = int(float(_xml_attr(xml, "voicelength") or 0)) // 1000
        elif kind == "video":
            entry["duration"] = int(float(_xml_attr(xml, "playlength") or 0))
            entry["size"] = int(float(_xml_attr(xml, "length") or 0))
        elif kind == "file":
            title = _TITLE.search(xml)
            entry["name"] = (title.group(1).strip() if title else "")[:80]
            entry["size"] = int(float(_xml_attr(xml, "totallen") or 0))
        elif kind == "share":
            title = _TITLE.search(xml)
            entry["name"] = (title.group(1).strip() if title else "")[:80]
            entry["url"] = _xml_attr(xml, "url")[:200]
        found.append(entry)
    return found


def _media_label(entry):
    kind = entry["kind"]
    extra = ""
    if entry.get("name"):
        extra = f" {entry['name']}"
    elif entry.get("duration"):
        extra = f" {entry['duration']}秒"
    return f"[{_MEDIA_LABEL[kind]}{extra}]"


def is_system_message(event):
    raw = str(event.get("raw_message") or "")
    # 拍一拍在 Windows 侧可能被打成 type=10000 系统消息，必须排在类型判断前面，
    # 否则还没解析就被当系统提示丢掉。
    if pat_mod.looks_like_pat(raw):
        return False
    if str(event.get("msg_type") or "") in ("10000", "10002"):
        return True
    # 撤回要单独处理，不能当普通系统提示丢掉。
    if recall.is_recall(raw):
        return False
    return bool(_SYSTEM_NOTICE.search(raw))


def recall_from_event(event):
    """撤回事件 → 解析结果；不是撤回返回 None。"""
    raw = event.get("raw_message")
    texts = [raw] if isinstance(raw, str) else []
    for item in event.get("message") or []:
        if isinstance(item, dict):
            data = item.get("data") or {}
            if str(data.get("text") or ""):
                texts.append(str(data.get("text")))
    for text in texts:
        parsed = recall.parse_recall(text)
        if parsed:
            parsed["ts"] = to_seconds(event.get("time"))
            return parsed
    return None


def is_self_message(message, bot_wxid):
    return bool(bot_wxid) and message.get("user_id") == bot_wxid


def event_to_message(event, sticker_cache=""):
    sender = event.get("sender") or {}
    group_id = str(event.get("group_id") or "")
    user_id = str(sender.get("user_id") or event.get("user_id") or "")
    chat_type = "group" if group_id else "private"

    raw = event.get("raw_message")
    text = ""
    if isinstance(raw, str) and raw.strip():
        # 群里是 “wxid:正文”，先剥前缀再判断是不是 XML，否则前缀会让判断失明。
        candidate = unwrap_group_prefix(raw, user_id)
        if candidate and not _looks_like_xml(candidate):
            text = candidate
    if not text:
        text = extract_text(event.get("message"))

    # 微信 4.x 的入站事件里没有昵称，onebot 把 `sender.nickname` 填成了
    # user_id 本身。不判这一点的话，模型收到的说话人就是 "wxid_xxx"，
    # 于是答不上"我是谁"——它手上根本没有名字（2026-11-27 实测）。
    # 用 wxid 本身当显示名等于没给，直接留空，让上层去 NameBook 补。
    raw_nick = str(sender.get("nickname") or sender.get("card") or "").strip()
    nick = "" if (not raw_nick or raw_nick == user_id
                  or names_mod.looks_like_wxid(raw_nick)) else raw_nick
    message = {
        "chat_type": chat_type,
        "group_id": group_id,
        "user_id": user_id,
        "sender_name": nick or user_id or "对方",
        "text": text,
        "message_id": str(event.get("message_id") or ""),
        "self_id": str(event.get("self_id") or ""),
        "at": gate.parse_mentions(event.get("message")),
        # 事件里的 time 是毫秒，内部一律用秒，避免媒体匹配/撤回窗口算错。
        "time": to_seconds(event.get("time")),
        # 图片的 cdn 地址和 aeskey 只在原始 XML 里（message 段被压成了「[图片]」）。
        # 留着让 media 层能按 cdn_url 找回 hook 落盘的密文。
        "raw_message": raw if isinstance(raw, str) else "",
        # 引用回复要用原始 msgsource 才能让客户端显示引用卡片。
        # 某些版本给的是空串；为空时调用方会退回普通文本回复。
        "msgsource": str(event.get("msgsource") or event.get("msg_source") or ""),
    }
    images = extract_images(event.get("message"))
    if images:
        message["images"] = images
        # onebot 的 raw_message 只有文字，图片不会出现在里面。不补占位符，
        # 模型就只看到"看这个"而不知道有一张图。
        if "[图片]" not in message["text"]:
            message["text"] = (message["text"] + " [图片]").strip()

    found = extract_stickers(event.get("message"))
    if not found:
        # onebot 把表情压成了 "[表情]"，只有 raw_message 里还有 XML。
        recovered = sticker_from_raw(raw, sticker_cache)
        if recovered:
            found = [recovered]
    if found:
        message["stickers"] = found
        names = [s["name"] for s in found if s["name"]]
        # onebot 已经写了个 "[表情]" 占位符，那就直接替换成带名字的版本，
        # 别再追加一个，否则正文会变成 "[表情] [表情包]"。
        if "[表情包" in message["text"]:
            pass
        elif "[表情]" in message["text"]:
            label = f"[表情包:{'/'.join(names)}]" if names else "[表情包]"
            message["text"] = message["text"].replace("[表情]", label, 1).strip()
        else:
            label = f"[表情包:{'/'.join(names)}]" if names else "[表情包]"
            message["text"] = (message["text"] + " " + label).strip()

    # 合并转发聊天记录（appmsg type=19）：还原成可读条数并保留结构化记录，
    # 供上层直接把记录喂给模型做总结/提待办，而不是压成「[链接/文件]」。
    fwd = forward_mod.parse(raw)
    quoted = "" if fwd else quote_from_raw(raw)
    if fwd:
        message["forward"] = fwd
        message["text"] = forward_mod.short_label(fwd)
    elif quoted:
        message["text"] = quoted
        message["quoted"] = True
    elif "[链接" in message["text"]:
        # 不是引用、但 onebot 给了「[链接/文件]」占位符：换成标题。
        # 没有 <url> 的小程序卡片不该被说成"链接/文件"，模型会追问"能打开吗"。
        summary = appmsg_summary(raw)
        if summary:
            message["text"] = summary

    media = extract_media(event.get("message"))
    if media:
        message["media"] = media
        # 正文里留占位符：即使开关全关，模型也知道"有人发了个东西"，
        # 而不是对着空气回话。
        labels = " ".join(_media_label(m) for m in media)
        if labels not in message["text"]:
            message["text"] = (message["text"] + " " + labels).strip()
    # 拍一拍：onebot 只给了「张三拍了拍李四」这句标题，谁拍谁要看原始 XML。
    # 没有目标 id（只有一句"拍了拍"的普通聊天）时不算 pat，按普通消息走。
    pat_info = pat_mod.parse(raw)
    if pat_mod.is_valid(pat_info):
        message["pat"] = pat_info
        title = str(pat_info.get("title") or "").strip()
        if title:
            message["text"] = title
        # 拍一拍不是任何媒体消息；前面按「[图片]」之类误加的东西要撤掉。
        message.pop("images", None)
        message.pop("stickers", None)
        message["text"] = str(message["text"] or title or "拍一拍").strip()
    # Windows 桥接层用微信自带 OCR 预先识别的文字。只在配置开启图片文字
    # 提取时才使用（见 media.collect），否则纯属白花 token。
    ocr_text = str(event.get("wcferry_ocr") or "").strip()
    if ocr_text:
        message["ocr_text"] = ocr_text[:600]
    return message
