"""读 onebot hook 落盘的图片密文，自己解密。

为什么需要这条路：微信客户端下载图片时，onebot 的 Frida hook 能拿到 CDN 回来的
密文分片（`sendDownloadChunks`），但 Go 侧只在自己构造 image 段时才会去拼接、
解密。图片消息在 hook 里被压成了「[图片]」文本，Go 的 `case "image"` 永远不触发，
于是这份数据白拿到了。

而微信本地缓存（ImageTemp）只留「机主点开过」的图，没点开的图只能拿到缩略图。
两边的交集就是这里补的洞：**只要客户端下载过这图的密文，bot 就能看到原图**。

密文格式：AES-128-ECB，key 就是消息 XML 里的 32 位十六进制 aeskey，
明文尾部有 PKCS#7 补齐（也可能被截断到 XML 的 length）。
"""

from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
import time

_SBOX = bytes.fromhex(
    "637c777bf26b6fc53001672bfed7ab76ca82c97dfa5947f0add4a2af9ca472c0"
    "b7fd9326363ff7cc34a5e5f171d8311504c723c31896059a071280e2eb27b275"
    "09832c1a1b6e5aa0523bd6b329e32f8453d100ed20fcb15b6acbbe394a4c58cf"
    "d0efaafb434d338545f9027f503c9fa851a3408f929d38f5bcb6da2110fff3d2"
    "cd0c13ec5f974417c4a77e3d645d197360814fdc222a908846eeb814de5e0bdb"
    "e0323a0a4906245cc2d3ac629195e479e7c8376d8dd54ea96c56f4ea657aae08"
    "ba78252e1ca6b4c6e8dd741f4bbd8b8a703eb5664803f60e613557b986c11d9e"
    "e1f8981169d98e949b1e87e9ce5528df8ca1890dbfe6426841992d0fb054bb16"
)
_INV_SBOX = bytearray(256)
for _i, _v in enumerate(_SBOX):
    _INV_SBOX[_v] = _i
_INV_SBOX = bytes(_INV_SBOX)

_RCON = (0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36)


def _xtime(value):
    value <<= 1
    if value & 0x100:
        value ^= 0x11B
    return value & 0xFF


def _gmul(a, b):
    result = 0
    while b:
        if b & 1:
            result ^= a
        a = _xtime(a)
        b >>= 1
    return result


def _expand_key(key):
    if len(key) != 16:
        raise ValueError("只支持 AES-128 的 16 字节 key")
    words = [list(key[i:i + 4]) for i in range(0, 16, 4)]
    for index in range(4, 44):
        temp = list(words[index - 1])
        if index % 4 == 0:
            temp = temp[1:] + temp[:1]
            temp = [_SBOX[b] for b in temp]
            temp[0] ^= _RCON[index // 4 - 1]
        words.append([words[index - 4][i] ^ temp[i] for i in range(4)])
    return words


def _add_round_key(state, words, rnd):
    for col in range(4):
        word = words[rnd * 4 + col]
        for row in range(4):
            state[4 * col + row] ^= word[row]


def _inv_shift_rows(state):
    # 第 r 行循环右移 r 位（state 下标 = 4*列 + 行）
    for row in range(1, 4):
        old = [state[4 * col + row] for col in range(4)]
        for col in range(4):
            state[4 * col + row] = old[(col - row) % 4]


def _inv_sub_bytes(state):
    for index in range(16):
        state[index] = _INV_SBOX[state[index]]


def _inv_mix_columns(state):
    for col in range(4):
        base = 4 * col
        a0, a1, a2, a3 = state[base:base + 4]
        state[base + 0] = _gmul(a0, 14) ^ _gmul(a1, 11) ^ _gmul(a2, 13) ^ _gmul(a3, 9)
        state[base + 1] = _gmul(a0, 9) ^ _gmul(a1, 14) ^ _gmul(a2, 11) ^ _gmul(a3, 13)
        state[base + 2] = _gmul(a0, 13) ^ _gmul(a1, 9) ^ _gmul(a2, 14) ^ _gmul(a3, 11)
        state[base + 3] = _gmul(a0, 11) ^ _gmul(a1, 13) ^ _gmul(a2, 9) ^ _gmul(a3, 14)


def _decrypt_block(block, words):
    state = list(block)
    _add_round_key(state, words, 10)
    for rnd in range(9, 0, -1):
        _inv_shift_rows(state)
        _inv_sub_bytes(state)
        _add_round_key(state, words, rnd)
        _inv_mix_columns(state)
    _inv_shift_rows(state)
    _inv_sub_bytes(state)
    _add_round_key(state, words, 0)
    return bytes(state)


def decrypt_ecb(data, key):
    """AES-128-ECB 解密；长度不是 16 的倍数时按整块处理，尾部丢弃。"""
    words = _expand_key(key)
    usable = len(data) - len(data) % 16
    if usable <= 0:
        return b""
    out = bytearray()
    for offset in range(0, usable, 16):
        out += _decrypt_block(data[offset:offset + 16], words)
    return bytes(out)


def _openssl():
    return shutil.which("openssl") or ""


def decrypt_ecb_fast(data, key):
    """优先用系统 openssl 解密（1MB 约 10ms），没有就退回纯 Python 实现。

    纯 Python 版只是兜底：实测 1MB 要 39 秒，放在消息主链路上会直接卡死机器人。
    """
    usable = len(data) - len(data) % 16
    if usable <= 0:
        return b""
    binary = _openssl()
    if binary:
        try:
            result = subprocess.run(
                [binary, "enc", "-d", "-aes-128-ecb", "-K", key.hex(), "-nopad"],
                input=bytes(data[:usable]),
                capture_output=True,
                timeout=20,
            )
            if result.returncode == 0 and len(result.stdout) == usable:
                return result.stdout
        except (OSError, subprocess.SubprocessError):
            pass
    return decrypt_ecb(data, key)


def _strip_padding(data):
    """去掉 PKCS#7 补齐；不是合法补齐就原样返回。"""
    if not data:
        return data
    pad = data[-1]
    if 1 <= pad <= 16 and len(data) >= pad and data[-pad:] == bytes([pad]) * pad:
        return data[:-pad]
    return data


def sniff(data):
    """认解出来的东西是什么：image / wxgf / hevc / 空。

    为什么要分开：微信原图经常是 wxgf 容器（里面是 HEVC 帧），甚至直接是裸
    HEVC 码流。它们都不是模型能吃的格式，得先过 ffmpeg；当成普通图片送给模型
    只会得到一段乱码。
    """
    head = bytes(data[:16] if data else b"")
    if not head:
        return ""
    if head[:4] == b"wxgf":
        return "wxgf"
    if head[:4] == b"RIFF":
        return "image" if b"WEBP" in head[8:12] else ""
    if head.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"GIF8", b"BM")):
        return "image"
    # HEVC 起始码后第一个 NAL 的 type 在 bit1-6：VPS=32、SPS=33。
    for index in range(min(len(head) - 5, 4096)):
        if head[index] or head[index + 1]:
            continue
        if head[index + 2] == 1:
            nal = head[index + 3]
        elif head[index + 2] == 0 and head[index + 3] == 1:
            nal = head[index + 4]
        else:
            continue
        if (nal >> 1) & 0x3F in (32, 33):
            return "hevc"
        break
    return ""


def looks_like_image(data):
    return bool(sniff(data))


def is_complete_image(data):
    """判断图片是不是"完整的"，而不只是"文件头像图片"。

    为什么需要：CDN 分片下载是异步的，如果 meta 在文件还没写全时就被读到，
    解密出来会是一张**截断的 JPEG**——PIL 能打开、能报尺寸，但 load() 时报
    "broken data stream"，实际渲染出来是整片灰。模型看到灰图只会回"一大片灰"。

    先试真解码（唯一可靠的判据：截断的 JPEG 尾部可能凑巧出现 FFD9 字节，
    只查标记会误判为完整），PIL 不在时退回标记检查。
    """
    if not data:
        return False
    try:
        import io

        from PIL import Image

        image = Image.open(io.BytesIO(data))
        image.load()          # 真正的解码：截断文件在这一步抛 OSError
        return True
    except ImportError:
        pass
    except Exception:
        return False
    if data.startswith(b"\xff\xd8\xff"):
        return b"\xff\xd9" in data[-64:]
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return b"IEND" in data[-32:]
    if data.startswith(b"GIF8"):
        return data.rstrip(b"\x00").endswith(b"\x3b")
    return False


def decode(blob, aes_key_hex, expect_len=0):
    """密文 → 明文图片字节。失败返回 (None, 原因)。

    顺序：解密 → 去补齐 → 认文件头。认不出来时再试「按 XML 的 length 截断」，
    因为有些图是整块加密但尾部塞了别的数据；还不行就报错让调用方回退缓存。
    """
    try:
        key = bytes.fromhex(str(aes_key_hex or "").strip())
    except ValueError:
        return None, "aeskey 不是合法十六进制"
    if len(key) != 16:
        return None, f"aeskey 长度不是 16 字节（{len(key)}）"
    if not blob:
        return None, "密文为空"

    plain = _strip_padding(decrypt_ecb_fast(blob, key))
    if sniff(plain):
        return plain, ""
    if expect_len and 0 < expect_len <= len(plain):
        trimmed = plain[:expect_len]
        if sniff(trimmed):
            return trimmed, ""
    return None, f"解密后不是图片（{len(plain)} 字节，头 {plain[:8].hex()}）"


def _dump_root(cfg):
    raw = str((cfg or {}).get("cdn_dump_dir") or "").strip()
    if raw:
        return raw
    # 和 script.js 里的 CDN_DUMP_DIR 保持一致。
    # 注意：Frida 脚本跑在微信进程内，受 App Sandbox 限制，只能写微信容器目录，
    # 写项目目录会被拒（2026-11-26 实证：.probe 从未生成）。所以优先用容器路径。
    # 补丁版不同 bundle id 对应不同容器（bH0432 / bot / …），写死一个会在
    # 换应用后静默读不到任何图（2026-11-29 实证：跑 WeChat-Bot.app 时为空）。
    # 补丁版 bundle id 可以自定义（.bot / .bot2 / …），逐个目录扫比列举后缀稳。
    root = os.path.expanduser("~/Library/Containers")
    try:
        names = os.listdir(root)
    except OSError:
        names = []
    for name in sorted(names):
        if not name.startswith("com.tencent.xinWeChat."):
            continue
        container = os.path.join(root, name, "Data", "Documents", "app_data", "cdn_dump")
        if os.path.isdir(container):
            return container
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(here, "onebot_release", "onebot", "cdn_dump")


# 与 script.js 的 APP_DATA_DIR / botlib.names.HOST_NAME_DIRS 对应。
# .bot 是当前在用的补丁版（WeChat-Bot.app）；其余只是历史遗留，放后面兜底。
_CONTAINER_SUFFIXES = (".bot", ".bH0432", "")


def read_dumps(cfg, max_age=3600):
    """读 hook 落盘的分片：[(创建时间, 明文密文 blob, cdn_url)]，新的在前。"""
    root = _dump_root(cfg)
    now = time.time()
    found = []
    for meta_path in glob.glob(os.path.join(root, "cdn_*.json")):
        try:
            with open(meta_path, "r", encoding="utf-8") as handle:
                meta = json.load(handle)
            created = float(meta.get("created") or 0) / 1000.0
            if not created or now - created > max_age:
                continue
            blob_path = meta_path[:-5] + ".bin"
            if not os.path.exists(blob_path):
                continue
            found.append((created, blob_path, str(meta.get("cdn_url") or ""), meta))
        except (OSError, ValueError):
            continue
    found.sort(key=lambda item: item[0], reverse=True)
    return found


def find_dump(cfg, urls, max_age=3600):
    """按 CDN URL 找对应分片，返回 (blob 路径, meta)。"""
    candidates = find_dumps(cfg, urls, max_age=max_age)
    if not candidates:
        return None, None
    return candidates[0]


def find_dumps(cfg, urls, max_age=3600):
    """同一个 URL 可能有多份落盘（重复下载），新的在前，全部返回。

    为什么要全部返回：文件名现在带下载会话时间戳，于是"最新那份"可能正好是
    一次不完整的下载（例如中途 CDN 切了连接），而上一份是完整的。只认最新
    那份会把能用的图丢掉，所以调用方需要能依次回退。
    """
    wanted = {str(url).strip() for url in urls or [] if str(url).strip()}
    if not wanted:
        return []
    hits = []
    for _created, blob_path, cdn_url, meta in read_dumps(cfg, max_age=max_age):
        if cdn_url in wanted:
            hits.append((blob_path, meta))
    return hits


def wait_for_dump(cfg, urls, timeout=45.0, poll=0.8, max_age=3600,
                  aes_key=None, expect_len=0):
    """等"能完整解码"的密文落盘。返回 (blob 路径, meta, 明文)；超时返回 (None, None, None)。

    为什么不能只看文件长度：分片是流式追加的，每写完一批就更新 meta.len，
    于是「文件大小 == meta.len」在半截状态下同样成立。实测就是这样拿到一张
    624KB 的截断 JPEG——PIL 能 open、能报 1280x1707，但 load() 报 broken
    data stream，渲染出来是整片纯色。模型只会回"一大片灰"。

    所以判据换成真解码：只有解密后能完整 load 的才算到齐。这样哪怕 CDN 分片
    之间隔了几十秒，也只会多等，不会用到半截文件。
    """
    deadline = time.time() + max(0.0, float(timeout))
    wanted = {str(u).strip() for u in urls or [] if str(u).strip()}
    if not wanted:
        return None, None, None
    checked = set()
    while True:
        for _created, blob_path, cdn_url, meta in read_dumps(cfg, max_age=max_age):
            if cdn_url not in wanted:
                continue
            try:
                size = os.path.getsize(blob_path)
            except OSError:
                continue
            key = (blob_path, size)
            if key in checked:
                continue          # 这一份已经验过是不完整的，等它继续长
            checked.add(key)
            try:
                with open(blob_path, "rb") as handle:
                    blob = handle.read()
            except OSError:
                continue
            data, _error = decode(blob, (meta or {}).get("aeskey") or aes_key, expect_len)
            if data and is_complete_image(data):
                return blob_path, meta, data
        if time.time() >= deadline:
            return None, None, None
        time.sleep(poll)


def prune(cfg, max_age=3600):
    """删掉落盘太久的密文，避免 img_tmp 越攒越大。"""
    root = _dump_root(cfg)
    now = time.time()
    for meta_path in glob.glob(os.path.join(root, "cdn_*.json")):
        try:
            if now - os.path.getmtime(meta_path) <= max_age:
                continue
            os.unlink(meta_path)
            blob_path = meta_path[:-5] + ".bin"
            if os.path.exists(blob_path):
                os.unlink(blob_path)
        except OSError:
            continue
