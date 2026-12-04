"""把一轮消息里的各种模态整理成模型输入。

每条路的花费不同，所以各有开关：

  图片    每次都要看，因为每张内容都不一样
  表情包  同一张会被反复发，所以只让模型看第一次，之后用缓存的描述
  语音    本地转写（不上传音频），配置正确时几乎零成本
  视频    抽一帧当图片看，一个视频 = 一张图
  文件/分享  只留文件名和链接，不读内容

全部关掉也不会崩：占位符（如「[语音 4秒]」）始终留在正文里，模型至少知道
有人发过东西，而不是对着空气回话。
"""

from __future__ import annotations

import os
import re
import tempfile
import time
from . import messages as messages_mod
from . import wxcdn
from . import imageindex
from . import docread
from .timeutil import to_seconds

MAX_IMAGES_PER_TURN = 3

# onebot 主动下载图片时，明文直接写在它自己的 image_path 下，文件名是
# `<消息ID>_<fileType>.tmp`（2=原图，3=缩略图）。
# 这是最省事的一条路：不需要 AES、不需要转码，文件本身就是完整 JPEG。
# 默认值必须指向**微信容器内**的路径：script.js 跑在微信进程里，只能写沙盒。
# 补丁版重新签名后 bundle id 会变（bH0432 / bot / …），写死一个会在换应用后
# 静默读不到明文图。这里按顺序挑第一个真实存在的容器。
_CONTAINER_SUFFIXES = (".bot", ".bH0432", "")


def container_app_data_dirs():
    """所有补丁版容器的 app_data。补丁版 bundle id 可自定义，不能只认几个后缀。"""
    dirs = []
    root = os.path.expanduser("~/Library/Containers")
    try:
        names = os.listdir(root)
    except OSError:
        names = []
    for name in names:
        if not name.startswith("com.tencent.xinWeChat."):
            continue
        base = os.path.join(root, name, "Data", "Documents", "app_data")
        if os.path.isdir(base):
            dirs.append(base)
    # 常见后缀优先，其余按路径排，顺序稳定。
    order = {suffix: index for index, suffix in enumerate(_CONTAINER_SUFFIXES)}
    dirs.sort(key=lambda path: (order.get(
        path.split("com.tencent.xinWeChat", 1)[-1].split("/")[0], 99), path))
    return dirs


def onebot_image_dirs():
    """每次现算：补丁版可能刚被安装/删除，导入时算一次会拿到过期路径。"""
    dirs = [os.path.join(base, "img_tmp") for base in container_app_data_dirs()]
    if dirs:
        return tuple(dirs)
    return tuple(
        os.path.expanduser(
            f"~/Library/Containers/com.tencent.xinWeChat{suffix}"
            "/Data/Documents/app_data/img_tmp")
        for suffix in _CONTAINER_SUFFIXES
    )

# 图没拿到时的补充说明。措辞刻意不给模型留编造的余地：它只看到正文里的
# “[图片]”，如果不点明“看不到”，就会顺着聊天内容编出一张图。
_MISSING_IMAGE_HINT = (
    "[图片] 这张图没能加载到（本地还没有它的缓存），你**看不到**画面。"
    "不要描述或猜测图里的内容，只用一句话说没加载出来，或者就着文字回复。"
)


def wx_roots(cfg):
    """配置里的微信数据目录，支持多个（逗号或换行分隔）。

    为什么要多个：明文图只落在「把这张图点开的那一端」的缓存里。
    平时用大号看消息、bot 跑在小号上，所以两个号都得能读。
    """
    raw = cfg.get("wechat_files_dir") or ""
    if isinstance(raw, (list, tuple)):
        items = [str(item or "") for item in raw]
    else:
        items = str(raw).replace("\n", ",").split(",")
    return [item.strip() for item in items if item.strip()]


def _resolve_images(msg, cfg, imgcache, log=None, notes=None, exclude=None, window=75,
                    wait_seconds=0.0):
    """给一条消息找出真正能读的图片文件，返回本地路径列表。

    三条来源，按可靠度排：
      1. onebot 如果给了存在的本地路径（file:// 已被 messages.py 剥掉），直接用；
      2. hook 落盘的 CDN 密文：按消息 XML 里的 cdn 地址匹配，自己 AES 解密；
      3. 微信本地缓存：先 ImageTemp 明文（机主点开过才有），再 Thumb 缩略图。

    onebot 现状：图片事件只有 XML，`msg["images"]` 里是空字符串或不存在的路径，
    所以实际走第 2 条；没下载过（比如历史回放）才落到第 3 条。

    notes 传入一个 list 时，走到缩略图会往里加一句提示，让模型知道细节是糊的。
    exclude 是这一轮已经用过的原图路径，换下一个候选。

    没有配置 imgcache（拿不到 wechat_files_dir）时保持老行为：原样交给
    vision.prepare，由它决定能不能读，避免悄悄丢掉上游给的路径。
    """
    raw_paths = []
    for raw in msg.get("images") or []:
        path = str(raw or "").strip()
        if path:
            raw_paths.append(path)
    if not raw_paths and "[图片]" not in str(msg.get("text") or ""):
        # 纯文字消息别去缓存里按时间捞图：同群 3 分钟内别人发的图会被误认成这张。
        return raw_paths

    paths = [path for path in raw_paths if os.path.exists(path)]
    if paths:
        return paths

    # 两条异步来源共享一份等待预算：先等明文（更可靠），等不到再把剩余时间
    # 给 CDN 密文。各等一遍会让最坏情况翻倍（25s + 25s），用户体感就是"发图半天才回"。
    deadline = _wait_deadline(msg, wait_seconds, window)

    # 第一条半：onebot 主动下载落的**明文**图（`<消息ID>_2.tmp`）。
    # 比下面解密 CDN 密文更可靠：文件本身已经是可解码的 JPEG/PNG，
    # 不依赖 aeskey 是否解析正确，也不会遇到"分片只写了一半"的半截文件。
    #
    # 但重发同一张图会触发微信「秒传」：CDN 判定文件已存在，不再下载，
    # 新 message_id 对应的文件永远不会出现。所以先查 md5 索引，
    # 之前解出过的图直接复用（这项检查是纯本地读，不会多等）。
    reused, reused_thumb = imageindex.lookup(cfg, msg, log)
    if reused and not reused_thumb:
        if log:
            log("[image] md5 命中已有图片（秒传复用）:", os.path.basename(reused))
        return [reused]

    plain = _from_onebot_plain(msg, cfg, log, deadline=deadline)
    if plain:
        return plain
    if reused:
        # 只命中缩略图：原图多半是秒传不会再来，缩略图也比"看不到"强。
        if log:
            log("[image] md5 只命中缩略图，先用它:", os.path.basename(reused))
        return [reused]
    # 明文那一步可能已经把整份预算等完了；剩下的时间才给密文用。
    budget = max(0.0, deadline - time.time()) if deadline else 0.0

    # 第二条：hook 落盘的 CDN 密文自己解密。这条路不要求机主点开过图，
    # 只要客户端把这张图下载下来了就行——覆盖"没点开所以缓存里没有"的绝大多数情况。
    #
    # 但落盘是异步的：主动下载要经历 CDN 建连 + 分片回调，实测能拖 40 秒以上
    # （19:38:36 发起 → 19:39:20 收完）。这里必须等一下，否则会对着刚到的图片
    # 回一句"图挂了没加载出来"，用户看到的就是"明明发了图它说没有"。
    dumped = (_from_cdn_dump(msg, cfg, log, wait=budget, wait_recent=window)
              if imgcache is not None and budget > 0 else [])
    if imgcache is not None and not dumped and budget <= 0:
        # 预算已用完（多半明文那一步就等满了）：再用极短时间尝试一次已落盘的密文，
        # 不进入等待循环，避免同一张图被拖到下一个回合。
        dumped = _from_cdn_dump(msg, cfg, log, wait=0.0, wait_recent=window)
    if dumped:
        decoded = []
        for blob in dumped:
            data, error = blob["decode"]()
            if not data:
                if log:
                    log("[cdn] 解密失败:", str(error)[:100])
                continue
            # 原图常常是 wxgf 容器（HEVC），不是模型能直接吃的格式——
            # 和本地缓存那条路一样先转码，否则模型收到的是乱码。
            if wxcdn.sniff(data) in ("wxgf", "hevc"):
                convert = getattr(imgcache, "decode_bytes", None)
                if callable(convert):
                    data, error = convert(data)
                    if not data:
                        if log:
                            log("[cdn] wxgf 转码失败:", str(error)[:100])
                        continue
            out = write_cache_image(data, imgcache, msg, log)
            if out:
                remember(cfg, msg, out, thumb=False, log=log)
                decoded.append(out)
        if decoded:
            return decoded

    if imgcache is None:
        return raw_paths

    roots = wx_roots(cfg)
    if not roots:
        if notes is not None and "[图片]" in str(msg.get("text") or ""):
            notes.append(_MISSING_IMAGE_HINT)
        return raw_paths
    chat_id = msg.get("group_id") or msg.get("user_id") or ""
    found = None
    is_thumb = False
    for root in roots:
        found, is_thumb = imgcache.find_image(
            root, chat_id, msg.get("time"), window=window, exclude=exclude
        )
        if found:
            break
    if not found:
        # 取不到图时必须说出来：否则模型只看到正文里的“[图片]”，会顺着上下文
        # 编一张图出来（实测 15:20 那张就被编成了“这图可以啊，哪找的”）。
        if notes is not None:
            notes.append(_MISSING_IMAGE_HINT)
        return raw_paths
    if is_thumb and log:
        log("[image] 用的是缩略图（这张没点开过大图）:", os.path.basename(found))
    if is_thumb and notes is not None:
        notes.append("[图片] 这张只拿到缩略图，细节可能糊；看不清就说不确定，别硬猜文字。")
    if exclude is not None:
        exclude.add(found)
    data, error = imgcache.decode_wxgf(found)
    if not data:
        if log:
            log("[image] 缓存图片解码失败:", str(error)[:100])
        if notes is not None:
            notes.append(_MISSING_IMAGE_HINT)
        return raw_paths

    out = write_cache_image(data, imgcache, msg, log)
    if out:
        remember(cfg, msg, out, thumb=is_thumb, log=log)
        paths.append(out)
    return paths


def _plain_dir(cfg):
    raw = str((cfg or {}).get("onebot_image_dir") or "").strip()
    if raw:
        return raw
    # 配置没写时按容器顺序现挑：换补丁版（容器变了）也不用改配置。
    candidates = onebot_image_dirs()
    for path in candidates:
        if os.path.isdir(path):
            return path
    return candidates[0]


def _plain_candidates(cfg, msg):
    """列出这条消息可能对应的明文图：[(路径, 是否缩略图)]。原图优先。"""
    sid = str(msg.get("message_id") or "").strip()
    if not sid or os.sep in sid:
        return []
    root = _plain_dir(cfg)
    found = []
    for kind, is_thumb in (("2", False), ("3", True)):
        path = os.path.join(root, f"{sid}_{kind}.tmp")
        try:
            if os.path.getsize(path) > 0:
                found.append((path, is_thumb))
        except OSError:
            continue
    return found


def _wait_deadline(msg, wait_seconds, wait_recent):
    """算出这条消息最多等到什么时候。0 = 不等（历史回放 / 开关关闭）。"""
    if not wait_seconds or wait_seconds <= 0:
        return 0.0
    try:
        age = time.time() - to_seconds(msg.get("time"), default=0.0)
    except (TypeError, ValueError):
        age = 1e9
    if age > float(wait_recent or wait_seconds):
        return 0.0
    return time.time() + float(wait_seconds)


def _from_onebot_plain(msg, cfg, log=None, deadline=0.0):
    """读 onebot 主动下载的明文图，返回可直接交给模型的本地路径。

    主动下载是异步的（CDN 建连 + 落盘，实测 3~40 秒），所以最近的消息要等一等。
    历史回放不等：那些图要么早就下完了，要么早就被清理掉了。
    """
    if "[图片]" not in str(msg.get("text") or "") and not msg.get("images"):
        return []

    while True:
        for path, is_thumb in _plain_candidates(cfg, msg):
            try:
                with open(path, "rb") as handle:
                    data = handle.read()
            except OSError:
                continue
            if not data or not wxcdn.looks_like_image(data):
                continue
            if not is_thumb:
                out = write_cache_image(data, None, msg, log)
                if out:
                    remember(cfg, msg, out, thumb=False, log=log)
                    if log:
                        log("[image] 用 onebot 明文原图:", os.path.basename(path))
                    return [out]
            # 只有缩略图时不立刻返回：原图可能还在路上，等它。
        if time.time() >= deadline:
            break
        time.sleep(0.8)

    # 等不到原图就退回缩略图，至少能看出画面大概是什么。
    for path, is_thumb in _plain_candidates(cfg, msg):
        if not is_thumb:
            continue
        try:
            with open(path, "rb") as handle:
                data = handle.read()
        except OSError:
            continue
        if not data or not wxcdn.looks_like_image(data):
            continue
        out = write_cache_image(data, None, msg, log)
        if out:
            remember(cfg, msg, out, thumb=True, log=log)
            if log:
                log("[image] 只有缩略图:", os.path.basename(path))
            return [out]
    return []


_CACHE_DIR = None


def _cache_dir():
    """固定目录 + 随手清旧文件。

    早期每张图都新建一个 mkdtemp，长期运行会攒下几千个目录；改成一个固定
    目录，每次写入前删掉两小时前的旧图（当前这一轮的图刚写，不会被删）。
    """
    global _CACHE_DIR
    if _CACHE_DIR is None:
        _CACHE_DIR = os.path.join(tempfile.gettempdir(), "wxbot-cache-img")
        os.makedirs(_CACHE_DIR, exist_ok=True)
    return _CACHE_DIR


def image_ext(data):
    """按文件头判扩展名；imgcache 不在时也能用。"""
    head = bytes((data or b"")[:16])
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if head.startswith(b"GIF8"):
        return ".gif"
    if head.startswith(b"RIFF") and b"WEBP" in head[8:12]:
        return ".webp"
    return ".jpg"


def write_cache_image(data, imgcache, msg=None, log=None, ttl_seconds=7200):
    """把解码后的图片落到缓存目录，返回路径；失败返回空串。"""
    directory = _cache_dir()
    try:
        now = time.time()
        for name in os.listdir(directory):
            stale = os.path.join(directory, name)
            try:
                if now - os.path.getmtime(stale) > ttl_seconds:
                    os.unlink(stale)
            except OSError:
                continue
    except OSError:
        pass

    # 文件名用毫秒，和微信缓存命名习惯一致；这里只要求同一轮不重名。
    stamp = int(to_seconds((msg or {}).get("time"), default=0.0) * 1000)
    get_ext = getattr(imgcache, "image_ext", None)
    ext = get_ext(data) if callable(get_ext) else image_ext(data)
    name = f"{stamp}_{os.urandom(4).hex()}{ext}"
    out = os.path.join(directory, name)
    try:
        with open(out, "wb") as handle:
            handle.write(data)
    except OSError as error:
        if log:
            log("[image] 写临时文件失败:", str(error)[:100])
        return ""
    return out


def resolve_for_archive(msg, *, cfg, imgcache=None, log=None):
    """只解析媒体本地路径，不做 OCR/转写，供后台归档使用。

    返回 [(path, kind)]，kind 是 image / sticker / record / video。
    与 collect() 的区别：不看模型、不产出 prompt 片段，纯粹为了把原始文件
    复制进档案。任何一路失败都只是少一条，不影响其它媒体。
    """
    found = []
    try:
        paths = _resolve_images(msg, cfg, imgcache, log, window=int(cfg.get("image_match_window") or 75))
        for path in paths:
            if path and os.path.isfile(path):
                found.append((path, "image"))
    except Exception as error:
        if log:
            log("[brain] 归档解析图片失败:", str(error)[:80])
    for item in msg.get("stickers") or []:
        path = item.get("path") or ""
        if path and os.path.isfile(path):
            found.append((path, "sticker"))
    for entry in msg.get("media") or []:
        path = entry.get("path") or ""
        kind = str(entry.get("kind") or "")
        if path and os.path.isfile(path) and kind in ("record", "video"):
            found.append((path, kind))
    return found


def remember(cfg, msg, path, thumb=False, log=None):
    """把拿到的图片登记进 md5 索引，供秒传重发时复用。失败不影响本轮。"""
    try:
        imageindex.remember_file(cfg, msg, path, thumb=thumb, log=log)
    except Exception as error:  # 索引只是优化，任何异常都不该打断回复
        if log:
            log("[image] 登记 md5 索引失败:", str(error)[:80])


def collect(messages, *, cfg, vision, book, log=None, speech=None, root=".",
            imgcache=None, voiceprints=None, on_media=None):
    """返回 (parts, notes, unknown)。

    parts    多模态段（图片本体、首次见到的表情包）
    notes    文字补充（OCR 结果、已知表情的含义）
    unknown  [(key, path, name)]，调用方负责后台学习

    imgcache 不是 None 时（传 botlib.imgcache），图片会先尝试从微信本地
    缓存里取图——onebot 给的 image 路径往往根本不存在。

    voiceprints 不是 None 时（传 botlib.voiceprint.VoiceBook），语音会额外
    标出"是谁说的"，并把声纹写回消息供上层使用。

    on_media 是可选回调 on_media(msg, path, kind)：图片/表情/语音真正拿到
    本地文件时通知上层。撤回时原图会被微信清掉，上层靠这个回调提前留副本。
    """
    parts = []
    notes = []
    unknown = []
    seen = []
    # 这一轮已经匹配过的原图路径，跨消息共用：同一个时间窗口里连着几张图时，
    # 后一条不会又指回前一条已经用过的那张。
    claimed = set()
    max_images = int(cfg.get("max_images_per_turn") or MAX_IMAGES_PER_TURN)

    def room():
        return len(parts) < max_images

    def note(text):
        if text:
            notes.append(text)

    visual_ok = vision.vision_supported(cfg)
    # 缩略图/明文的文件名时间戳和消息时间中位数只差 1 秒，75 秒足够覆盖
    # 首次下载的延迟，又把"同一分钟里几张图互相串"的概率压下去。
    match_window = int(cfg.get("image_match_window") or 75)

    # 等密文落盘的上限（秒）。只对"确实带图、但还没落盘"的消息生效，
    # 已经能读到图的场景不会多等一毫秒。
    image_wait = float(cfg.get("image_wait_seconds") or 0)

    for msg in messages:
        wants_image = "[图片]" in str(msg.get("text") or "")
        # 不看图就别去解密/转码：AES + ffmpeg 都不便宜，关掉开关时纯属浪费。
        image_paths = []
        if visual_ok:
            image_paths = _resolve_images(
                msg, cfg, imgcache, log, notes=notes, exclude=claimed,
                window=match_window, wait_seconds=image_wait,
            )
        for path in image_paths:
            if not room():
                break
            if path in seen:
                continue
            seen.append(path)
            if on_media is not None:
                try:
                    on_media(msg, path, "image")
                except Exception:
                    pass

            data, media_type = vision.prepare(path, cfg.get("image_max_width", 1000))
            if data:
                parts.append(vision.image_part(data, media_type))
            elif wants_image:
                note(_MISSING_IMAGE_HINT)

            # 逐字内容交给 Vision：模型认得"这是报错"，但容易看错具体数字。
            if cfg.get("image_ocr", True):
                text, error = vision.ocr_text(path)
                if text:
                    note(text[:600])
                elif error and log:
                    log("[vision] OCR 失败:", str(error)[:80])

        if wants_image and not visual_ok:
            note(_MISSING_IMAGE_HINT)

        # 桥接层预识别好的文字（Windows 微信 OCR）。macOS 走 Vision，这条为空。
        # 只有开启图片文字提取才注入，否则不看图的轮次不该为此付费。
        if cfg.get("image_ocr", True):
            ocr_text = str(msg.get("ocr_text") or "").strip()
            if ocr_text:
                note(f"[图片文字] {ocr_text[:600]}")

        for item in msg.get("stickers") or []:
            path = item.get("path") or ""
            key = item.get("key") or ""
            known = book.get(key) if key else None
            if known:
                label = known.get("name") or item.get("name") or "表情"
                # 描述必须挂在**这一条消息自己**的占位符上。
                # 实测（2026-11-26 21:14）描述被放在后面的「补充信息」段时，
                # 模型只盯着正文那行 "[表情包]"，又回了一句"又想让我们猜表情包"。
                # 内联之后它一眼就知道这张图表达什么，不会再要求对方解释。
                described = f"[表情包：{known['description']}]"
                text = str(msg.get("text") or "")
                if "[表情包" in text:
                    msg["text"] = _inline_sticker(text, described)
                else:
                    msg["text"] = (text + " " + described).strip()
                continue
            if not visual_ok:
                continue
            if not cfg.get("sticker_understanding", True) or not path:
                continue
            if path in seen or not room():
                continue
            seen.append(path)
            if on_media is not None:
                try:
                    on_media(msg, path, "sticker")
                except Exception:
                    pass
            data, media_type = vision.prepare(path, cfg.get("image_max_width", 1000))
            if not data:
                continue
            parts.append(vision.image_part(data, media_type))
            unknown.append((key, path, item.get("name") or ""))

        for entry in msg.get("media") or []:
            kind = entry.get("kind")
            path = entry.get("path") or ""

            if kind == "record":
                if not cfg.get("voice_understanding", True):
                    note("[语音] 未开启语音转写，只知有这条语音。")
                    continue
                if not path:
                    note("[语音] 没有拿到音频文件，无法转写。")
                    continue
                if speech is None or not speech.speech_supported(cfg):
                    note("[语音] 转写功能不可用。")
                    continue
                # analyze 会一并给出情绪、事件、语种——SenseVoice 本来就算，
                # 之前只取 text 等于白扔。这三个标签零额外开销。
                result, error = _analyze_voice(speech, cfg, path, root)
                text = result.get("text") or ""
                extras = _voice_extras(result)
                speaker = _speaker_of(voiceprints, cfg, path, root, log)
                entry["transcript"] = text
                entry["emotion"] = result.get("emotion") or ""
                entry["event"] = result.get("event") or ""
                entry["lang"] = result.get("lang") or ""
                entry["speaker"] = speaker
                if on_media is not None and path:
                    try:
                        on_media(msg, path, "record")
                    except Exception:
                        pass
                if text:
                    who = f"{speaker}：" if speaker else ""
                    note(f"[语音转写] {who}{text[:800]}{extras}")
                else:
                    if error and log:
                        log("[speech] 转写失败:", str(error)[:100])
                    note("[语音]" + (f"{speaker}说话，" if speaker else "") + "转写失败，内容未知。")

            elif kind == "video":
                if not cfg.get("video_understanding", True):
                    note("[视频] 未开启视频理解，只知有这条视频。")
                    continue
                if not visual_ok or not room():
                    continue
                frame, error = vision.video_frame(path, cfg.get("video_frame_position", 0.25))
                if frame:
                    parts.append(vision.image_part(frame["bytes"], "image/jpeg"))
                    note(f"[视频] 已抽取一帧作为画面参考（{frame['meta']}）。")
                else:
                    if error and log:
                        log("[video] 抽帧失败:", str(error)[:100])
                    note("[视频] 抽帧失败，只知有这条视频。")

            elif kind == "file":
                if not cfg.get("file_understanding", True):
                    continue
                name = entry.get("name") or "未命名"
                size = entry.get("size") or 0
                header = f"[文件] {name}（{_human_size(size)}）"
                if not cfg.get("doc_understanding", True):
                    note(header)
                    continue
                path = entry.get("path") or ""
                body, error = _document_text(path, cfg, log)
                scan_pdf = bool(
                    path.lower().endswith(".pdf")
                    and (not body or docread.looks_like_scan(body))
                )
                if body:
                    entry["doc_text"] = body
                    if on_media is not None:
                        try:
                            on_media(msg, path, "file")
                        except Exception:
                            pass
                    inline = docread.summarize_for_prompt(name, body)
                    note(f"{header}\n[文件正文]\n{inline}")
                elif error:
                    note(header + f"\n[读不了] {error}")
                else:
                    note(header)
                # 扫描件：文字层是空的，但封面通常就写着抬头、金额、甲乙方。
                # 渲染第一页当图看，比让模型对着一行文件名猜强得多。
                if scan_pdf and visual_ok and room():
                    data, why = docread.first_page_jpeg(
                        path, cfg.get("image_max_width", 1000)
                    )
                    if data:
                        parts.append(vision.image_part(data, "image/jpeg"))
                        note("[扫描件] 已渲染第 1 页作为画面参考。")
                    elif why and log:
                        log("[doc] 首页渲染失败:", why)

            elif kind == "share":
                if not cfg.get("file_understanding", True):
                    continue
                name = entry.get("name") or "未命名"
                url = entry.get("url") or ""
                note(f"[链接] {name}" + (f" {url}" if url else ""))

    if not cfg.get("sticker_learn", True):
        unknown.clear()
    return parts, notes, unknown


def _document_text(path, cfg, log=None):
    """抽文档正文，带 hash 缓存。失败返回 ('', 原因)，绝不抛异常。"""
    if not path or not os.path.isfile(path):
        return "", "拿不到本地文件"
    try:
        key = docread.digest(path)
        cache = None
        directory = str(cfg.get("doc_cache_dir") or "")
        if directory:
            cache = docread.DocCache(directory)
            cached = cache.get(key)
            if cached and cached.get("text"):
                return cached["text"], ""
        text, error = docread.read(path)
        if text and cache is not None:
            cache.put(key, name=os.path.basename(path), text=text, kind="doc")
        return text, error
    except Exception as error:  # 解析依赖缺失、文件损坏都不该打断回复
        if log:
            log("[doc] 读取失败:", str(error)[:100])
        return "", "解析异常"


WAIT_RECENT_SECONDS = 120


def _analyze_voice(speech, cfg, path, root):
    """兼容只有 transcribe() 的旧 speech 实现（测试替身可能没升级）。"""
    analyze = getattr(speech, "analyze", None)
    if callable(analyze):
        return analyze(cfg, path, root)
    text, error = speech.transcribe(cfg, path, root)
    return {"text": text}, error


def _voice_extras(result):
    """把情绪/事件拼成一句附注。平静、纯人声这种默认值就不啰嗦了。"""
    parts = []
    emotion = str(result.get("emotion") or "")
    if emotion and emotion != "NEUTRAL":
        label = result.get("emotion_label") or emotion
        parts.append("语气" + label)
    event = str(result.get("event") or "")
    if event and event not in ("Speech", ""):
        label = result.get("event_label") or event
        parts.append("有" + label + "声")
    if not parts:
        return ""
    return "（" + "，".join(parts) + "）"


def _speaker_of(voiceprints, cfg, path, root, log=None):
    """认出这条语音是谁说的。认不出就返回空串，不猜。"""
    if voiceprints is None:
        return ""
    try:
        # voiceprints 是 VoiceBook 实例：embed 在模块里，识别在实例上。
        # 这样传参不用把模块和库一起塞进来，测试也好替换。
        module = getattr(voiceprints, "module", None)
        embed = getattr(voiceprints, "embed", None)
        if callable(embed):
            vector = embed(cfg, path, root)
        elif module is not None:
            vector = module.embed(cfg, path, root)
        else:
            return ""
        threshold = float(cfg.get("voiceprint_threshold") or 0.68)
        name, score = voiceprints.identify(vector, threshold)
        if score >= threshold and name:
            return name
    except Exception as error:
        if log:
            log("[voiceprint] 识别失败:", str(error)[:80])
    return ""


def _from_cdn_dump(msg, cfg, log=None, wait=0.0, wait_recent=None):
    """按消息里的 <img> XML 找 hook 落盘的密文，返回待解密条目列表。

    每条 `{"decode": 可调用}`，真正的解密推迟到调用方决定用不用这张图时再做
    （关掉图片理解时就不该白解密）。

    wait > 0 时先等密文落盘（主动下载是异步的，实测要几十秒），再按长度校验。
    wait_recent 限定"多久以内的消息才值得等"，历史回放直接跳过等待。
    """
    xmls = messages_mod.image_xmls(msg.get("raw_message"))
    if not xmls:
        return []
    prune = getattr(wxcdn, "prune", None)
    if callable(prune):
        try:
            prune(cfg)
        except OSError:
            pass
    if wait and wait > 0:
        # 只给"刚到的图"等待：历史回放/很久以前的图不会再有新分片落盘，
        # 白等只会让补历史时整段卡住。
        age = 1e9
        try:
            age = time.time() - to_seconds(msg.get("time"), default=0.0)
        except (TypeError, ValueError):
            age = 1e9
        if age <= float(wait_recent or WAIT_RECENT_SECONDS):
            waiter = getattr(wxcdn, "wait_for_dump", None)
            if callable(waiter):
                # 每张图单独等：不同图的分片独立到达，不能要求"全都有"才继续，
                # 否则一张慢图会把同一轮里已经到齐的图一起拖住。
                for item in xmls:
                    urls = item.get("urls") or []
                    if not urls:
                        continue
                    try:
                        waiter(cfg, urls, timeout=wait,
                               aes_key=item.get("aeskey"),
                               expect_len=item.get("length") or 0)
                    except Exception:
                        pass
    found = []
    for item in xmls:
        candidates = wxcdn.find_dumps(cfg, item["urls"])
        usable = []
        for blob_path, meta in candidates:
            # 只信长度对得上的：meta 是最后写的，长度不符说明还在追加。
            try:
                size = os.path.getsize(blob_path)
            except OSError:
                continue
            if size <= 0 or size % 16 != 0:
                if log:
                    log("[cdn] 密文长度异常，跳过:", f"{size}B")
                continue
            if int((meta or {}).get("len") or 0) != size:
                continue
            usable.append(blob_path)
        if usable:
            found.append(_dump_entry(usable, item))
    return found


def _dump_entry(blob_paths, item):
    """一份密文可能有多个落盘版本（重复下载），按"新的优先"逐个尝试。

    全部都不完整时返回最后一次的失败原因，方便日志里看出到底卡在哪。
    """
    paths = list(blob_paths or [])

    def decode():
        error = "没有可用密文"
        for blob_path in paths:
            try:
                with open(blob_path, "rb") as handle:
                    blob = handle.read()
            except OSError as exc:
                error = f"读密文失败：{exc}"
                continue
            data, error = wxcdn.decode(blob, item.get("aeskey"), item.get("length") or 0)
            if not data:
                continue
            # 解出来是"像图片"不等于"完整图片"：分片还没写完时 meta 也可能对得上
            # 长度，这时拿到的是截断 JPEG，能开不能画，模型只会说"一大片灰"。
            check = getattr(wxcdn, "is_complete_image", None)
            if callable(check) and wxcdn.sniff(data) == "image" and not check(data):
                error = f"图片不完整（{len(data)} 字节，可能还在下载）"
                continue
            return data, ""
        return None, error

    return {"decode": decode, "path": paths[0] if paths else ""}


_STICKER_PLACEHOLDER = re.compile(r"\[表情包(?::[^\]]*)?\]")


def _inline_sticker(text, described):
    """把正文里的表情占位符换成带描述的版本。

    onebot 给的占位符有两种：「[表情]」和「[表情包:名字]」。描述只换第一处，
    一条消息里连发多个表情时，剩下的仍保留占位符（每个都塞长描述会撑爆 prompt）。
    """
    if _STICKER_PLACEHOLDER.search(text):
        return _STICKER_PLACEHOLDER.sub(described, text, count=1)
    if "[表情]" in text:
        return text.replace("[表情]", described, 1)
    return (text + " " + described).strip()


def _human_size(size):
    try:
        value = float(size or 0)
    except (TypeError, ValueError):
        return "大小未知"
    if value <= 0:
        return "大小未知"
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f}{unit}" if unit == "B" else f"{value:.1f}{unit}"
        value /= 1024
    return "大小未知"
