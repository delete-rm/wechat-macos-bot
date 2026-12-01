"""从微信本地缓存里找已解密的图片。

为什么需要它：onebot 收到图片只发一段 `<img cdnbigimgurl="...">` XML，
既不下载也不解密；纯 Python 里没有那套密钥（V2 格式按文件派生，不是固定 key）。
但微信客户端自己会解密——只要在界面上看过这张图，明文就落在这里：

    cache/<年-月>/Message/<md5(会话id)>/ImageTemp/<local_id>_<ts>_mid_temp[_convert]

文件内容不是 JPEG/PNG，而是微信自己的 `wxgf` 容器（内部是 HEVC 帧），
需要解码才能给模型看。实测 ffmpeg 能直接读它，解出 810x1440 的真图。

这套路线的代价是：**只有你（机主）在客户端点开过的图才有明文**。
没点开的图这里找不到，得回退到 onebot 的缩略图或直接说"看不到"。
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tempfile

from .timeutil import to_seconds

WXGF_MAGIC = b"wxgf"

# local_id_时间戳_mid_temp 或 ..._mid_temp_convert
_TEMP_NAME = re.compile(r"^(\d+)_(\d+)_mid_temp(_convert)?$")
# local_id_时间戳_thumb.jpg（也可能 .png）
_THUMB_NAME = re.compile(r"^(\d+)_(\d+)_thumb(\.\w+)?$")


def is_wxgf(path):
    try:
        with open(path, "rb") as handle:
            return handle.read(4) == WXGF_MAGIC
    except OSError:
        return False


_PLAIN_MAGICS = (
    b"\xff\xd8\xff",  # jpeg
    b"\x89PNG\r\n\x1a\n",  # png
    b"GIF8",  # gif
    b"BM",  # bmp
    b"RIFF",  # webp（RIFF....WEBP）
)


def _is_plain_image(path):
    """按文件头判断是不是已经能直接读的图片。ImageTemp 里的名字不带扩展名。"""
    try:
        with open(path, "rb") as handle:
            head = handle.read(12)
    except OSError:
        return False
    if head[:4] == b"RIFF":
        return b"WEBP" in head[8:12]
    return any(head.startswith(magic) for magic in _PLAIN_MAGICS if magic != b"RIFF")


def image_ext(data):
    """按内容猜扩展名，写临时文件时用。猜错只会影响 MIME，不影响读取。"""
    head = bytes(data or b"")[:12]
    if head.startswith(b"\x89PNG"):
        return ".png"
    if head.startswith(b"GIF8"):
        return ".gif"
    if head[:4] == b"RIFF" and b"WEBP" in head[8:12]:
        return ".webp"
    if head.startswith(b"BM"):
        return ".bmp"
    return ".jpg"


def scan_temps(root):
    """扫出所有 ImageTemp 明文，返回 {local_id: [(路径, 时间戳, 是否已转码)]}。

    root 是 xwechat_files/<wxid_xxx>/ 这一层。扫全盘有点慢，所以调用方
    应该缓存结果、只在需要时按 local_id 反查。
    """
    found = {}
    base = os.path.join(root, "cache")
    if not os.path.isdir(base):
        return found
    for month in os.listdir(base):
        month_dir = os.path.join(base, month)
        if not os.path.isdir(month_dir):
            continue
        msg_dir = os.path.join(month_dir, "Message")
        if not os.path.isdir(msg_dir):
            continue
        for session_hash in os.listdir(msg_dir):
            temp_dir = os.path.join(msg_dir, session_hash, "ImageTemp")
            if not os.path.isdir(temp_dir):
                continue
            try:
                names = os.listdir(temp_dir)
            except OSError:
                continue
            for name in names:
                match = _TEMP_NAME.match(name)
                if not match:
                    continue
                local_id = int(match.group(1))
                entry = (
                    os.path.join(temp_dir, name),
                    int(match.group(2)),
                    bool(match.group(3)),
                )
                found.setdefault(local_id, []).append(entry)
    # 同 local_id 可能有多份（不同会话的 local_id 会撞），优先取已转码的。
    for local_id, items in found.items():
        items.sort(key=lambda item: (item[2], item[1]), reverse=True)
    return found


def find_image(root, chat_id, ts, window=180, exclude=None):
    """按「会话 + 时间」找这张图，返回 (路径, 是不是缩略图)；找不到返回 (None, False)。

    为什么不按 local_id：onebot 推给 bot 的事件里**没有** local_id，
    只有 message_id（server_id）和时间戳。而两条来源的文件名都是
    `<local_id>_<时间戳>_…`，目录都是 `md5(会话id)`。所以用 md5 定位
    会话目录、用时间戳在窗口内匹配，是唯一可行的路。

    window 默认 180s：缩略图/明文的文件名时间戳和消息事件时间实测中位数
    只差 1 秒，但首次下载或转码可能更久，留足余量。

    exclude 是已经用过的路径集合。实测 13.5% 的图在 180s 窗口内还有别的候选，
    靠"用完就排除"能保证同一轮里几条图片消息不会都指向同一张。

    两条来源（实测：Thumb 601 个 / ImageTemp 78 个，其中 574 张只有缩略图）：
      ImageTemp  只有机主在客户端点开过大图才有；是全尺寸真图
      Thumb      收到/发出就会写，覆盖率高得多；但普遍只有 120~600px
    所以先找 ImageTemp，找不到才退到 Thumb。第二项告诉调用方"这只是缩略图"，
    好让提示词说明细节可能糊，而不是让模型把模糊内容当确定信息。
    """
    if not root or not chat_id:
        return None, False
    digest = hashlib.md5(str(chat_id).encode("utf-8")).hexdigest()
    base = os.path.join(root, "cache")
    if not os.path.isdir(base):
        return None, False
    # 文件名里的时间戳是**毫秒**，而 events 里的 time 统一成了秒。这里两头都
    # 归一成秒再比，避免"新到的图被当成 47 年前的历史图"（少除一次就是这个结果）。
    try:
        target = to_seconds(ts, default=0.0)
    except (TypeError, ValueError):
        return None, False
    if not target:
        return None, False

    try:
        months = os.listdir(base)
    except OSError:
        return None, False

    best = None
    for month in months:
        session_dir = os.path.join(base, month, "Message", digest)
        hit = _closest(
            os.path.join(session_dir, "ImageTemp"), _TEMP_NAME, target, window, exclude
        )
        if hit and (best is None or hit[0] < best[0]):
            best = hit
        if best and best[0][0] == 0:
            return best[1], False
    if best:
        return best[1], False

    for month in months:
        session_dir = os.path.join(base, month, "Message", digest)
        hit = _closest(
            os.path.join(session_dir, "Thumb"), _THUMB_NAME, target, window, exclude
        )
        if hit and (best is None or hit[0] < best[0]):
            best = hit
    if not best:
        return None, False
    return best[1], True


def _closest(directory, pattern, target, window, exclude=None):
    """目录里时间戳最接近 target 的文件，返回 ((差值, 惩罚), 路径)；没有返回 None。"""
    try:
        names = os.listdir(directory)
    except OSError:
        return None
    best = None
    for name in names:
        match = pattern.match(name)
        if not match:
            continue
        path = os.path.join(directory, name)
        if exclude and path in exclude:
            continue
        # 文件名是毫秒时间戳，target 是秒 → 统一到秒再比。
        delta = to_seconds(match.group(2), default=0.0)
        delta = abs(delta - target)
        if delta > window:
            continue
        # 同一时间戳有 _convert 和无 _convert 两份时，优先已转码的。
        penalty = 0 if "_convert" in name or name.endswith((".jpg", ".jpeg", ".png")) else 1
        key = (delta, penalty)
        if best is None or key < best[0]:
            best = (key, path)
    return best


def decode_wxgf(path, timeout=30):
    """wxgf → jpeg bytes。失败返回 (None, 原因)。

    优先用项目里自带的 ffmpeg；找不到就用系统工具，再不行就报错。

    注意：ImageTemp 里有两种明文——wxgf 容器（HEVC）和直接是 JPEG/PNG 的，
    后者没有扩展名（名字统一是 `*_mid_temp`），所以只认扩展名会漏。按文件头判断。
    """
    if not os.path.exists(path):
        return None, "文件不存在"
    if not is_wxgf(path):
        if _is_plain_image(path):
            # 已经是普通图片了，直接返回，省一次转码。
            with open(path, "rb") as handle:
                return handle.read(), ""
        return None, "不是 wxgf 也不是已知图片格式"

    binary = _ffmpeg()
    if not binary:
        return None, "找不到 ffmpeg，无法解码 wxgf"
    data, error = _run_ffmpeg(binary, path, timeout)
    if data:
        return data, ""

    # 一半左右的 wxgf 在 HEVC 起点前多塞了一段 ICC 色彩配置块，ffmpeg 从文件头
    # 解会直接报 "Invalid data"。跳过前置元数据、从 VPS 起始码重新开始即可。
    # 实测 78 个真实文件：32 个直接可读，40 个靠这一步救回来，0 个失败。
    shifted = _from_vps(path)
    if shifted:
        work_dir, shifted_path = shifted
        try:
            data, fallback_error = _run_ffmpeg(binary, shifted_path, timeout)
            if data:
                return data, ""
            error = error or fallback_error
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)
    return None, (error or "解码失败")


def decode_bytes(data, timeout=30):
    """内存里的 wxgf/HEVC → jpeg bytes。

    和 decode_wxgf 的区别只是数据来源：CDN 密文解出来的是字节流，还没有落盘
    成 ImageTemp 那种文件。转码链路完全复用，包括"跳过 ICC 头部从 VPS 重来"
    这一步——实测一半以上的 wxgf 都带前置元数据。
    """
    if not data:
        return None, "数据为空"
    head = bytes(data[:4])
    if head != WXGF_MAGIC and _is_plain_bytes(data):
        return bytes(data), ""

    work_dir = tempfile.mkdtemp(prefix="wxgf-buf-")
    src = os.path.join(work_dir, "input.bin")
    try:
        with open(src, "wb") as handle:
            handle.write(data)
    except OSError as error:
        shutil.rmtree(work_dir, ignore_errors=True)
        return None, f"写入临时文件失败：{error}"

    try:
        binary = _ffmpeg()
        if not binary:
            return None, "找不到 ffmpeg，无法解码"
        out, error = _run_ffmpeg(binary, src, timeout)
        if out:
            return out, ""
        # 和 decode_wxgf 一样的兜底：从第一个 VPS/SPS 起始码重新裁一份。
        start = _find_hevc_start(data)
        if start > 0:
            shifted = os.path.join(work_dir, "slice.hevc")
            with open(shifted, "wb") as handle:
                handle.write(data[start:])
            out, fallback_error = _run_ffmpeg(binary, shifted, timeout)
            if out:
                return out, ""
            error = error or fallback_error
        return None, error or "解码失败"
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def _is_plain_bytes(data):
    head = bytes(data[:12] if data else b"")
    if head[:4] == b"RIFF":
        return b"WEBP" in head[8:12]
    return any(head.startswith(magic) for magic in _PLAIN_MAGICS if magic != b"RIFF")


def _run_ffmpeg(binary, path, timeout):
    work_dir = tempfile.mkdtemp(prefix="wxgf-")
    out = os.path.join(work_dir, "frame.jpg")
    try:
        result = subprocess.run(
            [binary, "-y", "-i", path, "-frames:v", "1", "-f", "image2", out],
            capture_output=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return None, "ffmpeg 解码超时"
    except OSError as error:
        return None, f"ffmpeg 无法执行：{error}"
    try:
        if not os.path.exists(out) or os.path.getsize(out) == 0:
            detail = (result.stderr or b"").decode("utf-8", "ignore").strip()
            return None, (detail[-160:] or "解码失败")
        with open(out, "rb") as handle:
            return handle.read(), ""
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def _from_vps(path):
    """从第一个 HEVC VPS/SPS NAL 起裁一份临时文件，返回 (目录, 路径)；找不到返回 None。

    HEVC NAL 头两字节里 nal_unit_type 在 bit 1-6，VPS=32、SPS=33。
    """
    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except OSError:
        return None
    start = _find_hevc_start(data)
    if start <= 0:
        return None
    work_dir = tempfile.mkdtemp(prefix="wxgf-head-")
    out = os.path.join(work_dir, "slice.hevc")
    try:
        with open(out, "wb") as handle:
            handle.write(data[start:])
    except OSError:
        shutil.rmtree(work_dir, ignore_errors=True)
        return None
    return work_dir, out


def _find_hevc_start(data):
    """找 00 00 01 / 00 00 00 01 后跟 VPS(32) 或 SPS(33) 的位置。"""
    limit = len(data) - 5
    for index in range(limit):
        if data[index] or data[index + 1]:
            continue
        if data[index + 2] == 1:
            nal = data[index + 3]
        elif data[index + 2] == 0 and data[index + 3] == 1:
            nal = data[index + 4]
        else:
            continue
        if (nal >> 1) & 0x3F in (32, 33):
            return index
    return -1


def _ffmpeg():
    """找 ffmpeg：项目自带优先，其次 PATH。"""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    candidates = [os.path.join(here, "vendor", "ffmpeg")]
    # 兼容旧的本机安装位置，但不把某个人的家目录写进开源代码。
    candidates.append(os.path.join(os.path.expanduser("~"), "tools", "ffmpeg", "ffmpeg"))
    for candidate in candidates:
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    for path in os.environ.get("PATH", "").split(os.pathsep):
        candidate = os.path.join(path, "ffmpeg")
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return ""


def session_hash_of(wxid_dir):
    """cache 下的目录名是 md5(会话 id)，这里只做归一化，方便调用方比对。"""
    return os.path.basename(os.path.normpath(str(wxid_dir or "")))
