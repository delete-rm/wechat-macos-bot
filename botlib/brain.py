"""本地第二大脑：把聊天、图片、语音转写和撤回内容存成可检索的档案。

为什么单独做一层，而不是继续翻 transcript/*.jsonl：

1. 台账是逐会话追加的流水，回答「上个月谁说要搬家」只能全量扫盘；
2. 撤回只发生在内存里 15 分钟，过了就再也找不回原话，更别说原图；
3. OCR、语音转写、表情包描述散落在不同文件里，检索时对不上同一条消息。

这里用 SQLite 存一份**本机**索引：正文 + 二元词倒排 + 附件副本。
不发网络请求、不调用模型，检索本身几乎不花 token；只有命中后把几行摘录
注入 prompt，才产生微不足道的上下文成本。

隐私边界：所有内容都在 state_dir/brain 下，GUI 只监听 127.0.0.1，
媒体接口只按事件 id 取已登记的附件，不接受任意路径。
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import os
import re
import shutil
import sqlite3
import threading
import time

from .timeutil import to_seconds

_LOCK = threading.RLock()

_CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+")
_WORD = re.compile(r"[a-z0-9_]{2,}")
_SPACE = re.compile(r"\s+")

# 问句里的高频虚词。它们参与匹配只会把「搬家」这类真正的信息词稀释掉。
_STOP = {
    "我们", "你们", "他们", "她们", "这个", "那个", "什么", "怎么", "为什",
    "么样", "可以", "不是", "就是", "一个", "一下", "记得", "上次", "之前",
    "刚才", "说过", "说的", "这张", "那张", "图片", "照片", "语音", "聊天",
    "记录", "帮我", "找一", "你还", "还记", "得吗", "的吗", "了吗", "是不",
    "不是", "有没", "没有", "谁谁", "哪天", "时候", "现在", "然后", "所以",
}

RECALL_HINT = re.compile(
    r"(记得|上次|之前|那次|以前|我说过|我跟你说|找一?下|翻一?下|"
    r"聊天记录|撤回|原图|那张图|那个链接|谁说过|什么时候说|回忆)"
)

# 「上次那个合同」常被说成「那个合同定了吗」，没有「记得/上次」也在问旧事。
# 这里补一类触发：时间词 + 指示代词，或明确的「问过/说过」句式。
# 宁可多查一次本地库，也不要答成「不知道」。
RECALL_HINT_LOOSE = re.compile(
    r"(?:昨天|前天|上周|上个?月|去年|那天|当时|前几?天|刚才)"
    r".{0,12}(?:那个|那件|那次|那家|那人|说的|提的|聊的|那事儿)|"
    r"(?:那个|那件|那次|那事儿|那笔).{0,10}(?:怎么样|定了吗|成了吗|怎么说|结果|进展|后来)|"
    r"(?:你|我).{0,6}(?:问过|说过|提过|聊过)"
)

# 查询同义扩展：聊天里同一个意思有太多说法，逐一写进 _STOP 不现实。
# 这些词只用于召回，不修改原文；命中差的会被稀有度权重压下去。
_SYNONYMS = {
    "合同": ("协议", "签约"),
    "报销": ("发票", "费用"),
    "会议": ("开会", "例会"),
    "搬家": ("搬走", "新家", "租房"),
    "发版": ("上线", "发布", "版本"),
    "聚餐": ("吃饭", "饭局"),
    "工资": ("薪水", "发薪"),
}

IMAGE_REQUEST = re.compile(
    r"(把|发|找|翻).{0,8}(那张|这张|之前|上次|刚才|原来|撤回).{0,6}(图|图片|照片|原图)|"
    r"(再|重)发.{0,4}(图|图片|照片|原图)|"
    r"(那张|那张)(图|图片|照片|原图)"
)

_IMAGE_HINT = re.compile(r"(图|图片|照片|原图|截图)")


def tokens_for(text):
    """中文按单字 + 二元词，英文/数字按整词。返回 set。

    不引 jieba 之类的分词：聊天里全是新词、缩写和 emoji，词典分词反而更差；
    二元词对「搬家」「捂脸」这类查询已经足够精确，而且完全离线。
    """
    raw = str(text or "")
    lowered = raw.lower()
    out = set()
    for run in _CJK.findall(lowered):
        if len(run) == 1:
            out.add(run)
            continue
        for index in range(len(run)):
            out.add(run[index])
            if index + 1 < len(run):
                out.add(run[index:index + 2])
    for word in _WORD.findall(lowered):
        out.add(word)
    return out


def _query_tokens(text):
    raw = str(text or "")
    kept = [token for token in tokens_for(raw) if token not in _STOP]
    # 单字噪声太大（「的」「了」），只有整句确实只有一个字时才保留。
    if len(raw.strip()) > 1:
        kept = [token for token in kept if len(token) > 1]
    return kept


def expand_query(text):
    """在查询词上补同义词的二元组，提升「换了个说法」时的召回。"""
    tokens = list(_query_tokens(text))
    seen = set(tokens)
    for word, aliases in _SYNONYMS.items():
        if word in str(text or ""):
            for alias in aliases:
                for token in _query_tokens(alias):
                    if token not in seen:
                        seen.add(token)
                        tokens.append(token)
    return tokens[:32]


def wants_archive(text):
    body = str(text or "")
    return bool(RECALL_HINT.search(body) or RECALL_HINT_LOOSE.search(body))


def wants_image(text):
    return bool(IMAGE_REQUEST.search(str(text or ""))) and bool(_IMAGE_HINT.search(str(text or "")))


def _stamp(ts):
    try:
        return time.strftime("%m-%d %H:%M", time.localtime(float(ts)))
    except (TypeError, ValueError, OSError):
        return ""


def _ext_of(name, data):
    suffix = os.path.splitext(str(name or ""))[1].lower()
    if suffix in (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".heic"):
        return ".jpg" if suffix == ".jpeg" else suffix
    head = bytes((data or b"")[:12])
    if head.startswith(b"GIF8"):
        return ".gif"
    if head.startswith(b"\x89PNG"):
        return ".png"
    if head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        return ".webp"
    if head.startswith(b"\xff\xd8"):
        return ".jpg"
    return ".bin"


def _kind_of(path, fallback="file"):
    suffix = os.path.splitext(str(path or ""))[1].lower()
    if suffix in (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".heic"):
        return "image"
    if suffix in (".mp3", ".wav", ".silk", ".amr", ".m4a", ".ogg", ".aac"):
        return "record"
    if suffix in (".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm"):
        return "video"
    return fallback


def phash(data):
    """图片的 64 位 dHash（差异哈希），返回 16 位十六进制串。

    为什么不用 md5：md5 只认「字节完全一样」。同一张截图被微信压缩、
    转成 jpg、或换个群转发，字节就变了，md5 完全对不上。dHash 比较的是
    相邻像素的明暗关系，缩放、压缩、轻微调色都不影响，才能回答
    「这张图以前谁发过」。

    没装 Pillow 或不是图片时返回空串——宁可少一个能力，也不要让归档失败。
    """
    try:
        from PIL import Image
    except ImportError:
        return ""
    try:
        image = Image.open(io.BytesIO(data))
        # 8x8 灰度 + 横向差分，是最经典也最稳的一版；转灰度前先处理透明底，
        # 否则 png 的透明区会被当成黑色，跟同一张图的 jpg 版本对不上。
        if image.mode in ("RGBA", "LA", "P"):
            image = image.convert("RGBA")
            background = Image.new("RGB", image.size, (255, 255, 255))
            background.paste(image, mask=image.split()[-1])
            image = background
        grey = image.convert("L").resize((9, 8), Image.LANCZOS)
        pixels = list(grey.getdata())
    except Exception:
        return ""
    if len(pixels) != 72:
        return ""
    bits = 0
    for row in range(8):
        base = row * 9
        for col in range(8):
            bits = (bits << 1) | (1 if pixels[base + col] > pixels[base + col + 1] else 0)
    return "%016x" % bits


def hamming(left, right):
    """两个 16 位十六进制哈希的汉明距离；任一为空返回 64（等于完全不同）。"""
    try:
        value = int(str(left), 16) ^ int(str(right), 16)
    except (TypeError, ValueError):
        return 64
    return bin(value).count("1")


class Brain:
    def __init__(self, state_dir):
        self.root = os.path.join(str(state_dir or "."), "brain")
        self.db_path = os.path.join(self.root, "brain.db")
        self.blob_dir = os.path.join(self.root, "attachments")
        self._ready = False

    # ---------------------------------------------------------------- 基础

    def _connect(self):
        os.makedirs(self.blob_dir, exist_ok=True)
        conn = sqlite3.connect(self.db_path, timeout=5)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def ensure(self):
        if self._ready:
            return
        with _LOCK:
            if self._ready:
                return
            conn = self._connect()
            try:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS events (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        chat_key TEXT NOT NULL,
                        chat_name TEXT DEFAULT '',
                        chat_type TEXT DEFAULT '',
                        role TEXT DEFAULT 'user',
                        sender TEXT DEFAULT '',
                        sender_id TEXT DEFAULT '',
                        text TEXT DEFAULT '',
                        ts REAL DEFAULT 0,
                        message_id TEXT DEFAULT '',
                        recalled INTEGER DEFAULT 0,
                        recalled_at REAL DEFAULT 0,
                        recall_by TEXT DEFAULT '',
                        media_kind TEXT DEFAULT '',
                        media_path TEXT DEFAULT '',
                        image_key TEXT DEFAULT '',
                        meta TEXT DEFAULT ''
                    );
                    CREATE INDEX IF NOT EXISTS events_chat_ts ON events(chat_key, ts);
                    CREATE INDEX IF NOT EXISTS events_msg ON events(chat_key, message_id);
                    CREATE INDEX IF NOT EXISTS events_recalled ON events(recalled, ts);
                    CREATE TABLE IF NOT EXISTS tokens (
                        token TEXT NOT NULL,
                        event INTEGER NOT NULL,
                        PRIMARY KEY (token, event)
                    );
                    CREATE INDEX IF NOT EXISTS tokens_event ON tokens(event);
                    CREATE TABLE IF NOT EXISTS blobs (
                        key TEXT PRIMARY KEY,
                        path TEXT NOT NULL,
                        kind TEXT DEFAULT 'file',
                        bytes INTEGER DEFAULT 0,
                        at REAL DEFAULT 0,
                        phash TEXT DEFAULT ''
                    );
                    """
                )
                # 旧库没有 phash 列：直接 ALTER 加，SQLite 加列不重写表。
                columns = {
                    row[1] for row in conn.execute("PRAGMA table_info(blobs)").fetchall()
                }
                if "phash" not in columns:
                    conn.execute("ALTER TABLE blobs ADD COLUMN phash TEXT DEFAULT ''")
                conn.commit()
            finally:
                conn.close()
            self._ready = True

    def _index_tokens(self, conn, event_id, text):
        rows = [(token, event_id) for token in tokens_for(text)]
        if rows:
            conn.executemany(
                "INSERT OR IGNORE INTO tokens(token, event) VALUES (?, ?)", rows
            )

    # ---------------------------------------------------------------- 写入

    def index(self, chat_key, record):
        """把一条台账记录写进档案。重复消息按 (chat_key, message_id) 更新。"""
        try:
            self.ensure()
            text = str((record or {}).get("text") or "").strip()
            chat_key = str(chat_key or "").strip()
            if not chat_key or not text:
                return 0
            message_id = str(record.get("message_id") or "")
            ts = to_seconds(record.get("ts"))
            with _LOCK:
                conn = self._connect()
                try:
                    existing = None
                    if message_id:
                        existing = conn.execute(
                            "SELECT id FROM events WHERE chat_key=? AND message_id=? "
                            "ORDER BY id DESC LIMIT 1",
                            (chat_key, message_id),
                        ).fetchone()
                    if existing:
                        conn.execute(
                            "UPDATE events SET text=?, chat_name=COALESCE(NULLIF(?,''), chat_name), "
                            "sender=COALESCE(NULLIF(?,''), sender), sender_id=COALESCE(NULLIF(?,''), sender_id), "
                            "media_kind=COALESCE(NULLIF(?,''), media_kind), media_path=COALESCE(NULLIF(?,''), media_path) "
                            "WHERE id=?",
                            (
                                text,
                                str(record.get("chat_name") or ""),
                                str(record.get("sender") or ""),
                                str(record.get("sender_id") or ""),
                                str(record.get("media_kind") or ""),
                                str(record.get("media_path") or ""),
                                existing[0],
                            ),
                        )
                        conn.execute("DELETE FROM tokens WHERE event=?", (existing[0],))
                        self._index_tokens(conn, existing[0], text)
                        event_id = existing[0]
                    else:
                        cursor = conn.execute(
                            "INSERT INTO events(chat_key, chat_name, chat_type, role, sender, "
                            "sender_id, text, ts, message_id, media_kind, media_path) "
                            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                            (
                                chat_key,
                                str(record.get("chat_name") or ""),
                                str(record.get("chat_type") or ""),
                                str(record.get("role") or "user"),
                                str(record.get("sender") or ""),
                                str(record.get("sender_id") or ""),
                                text,
                                ts,
                                message_id,
                                str(record.get("media_kind") or ""),
                                str(record.get("media_path") or ""),
                            ),
                        )
                        event_id = int(cursor.lastrowid)
                        self._index_tokens(conn, event_id, text)
                    conn.commit()
                    return event_id
                finally:
                    conn.close()
        except Exception:
            # 档案是增强能力，任何异常都不能影响收发消息。
            return 0

    def enrich(self, chat_key, message_id, *, text=None, append_text=None,
               transcripts=None, media_kind=None):
        """消息发出去后再补语音转写 / 表情含义，让之后能被搜到。"""
        try:
            self.ensure()
            if not message_id:
                return False
            additions = []
            for value in transcripts or []:
                line = str(value or "").strip()
                if line:
                    additions.append("[语音转写] " + line)
            with _LOCK:
                conn = self._connect()
                try:
                    row = conn.execute(
                        "SELECT id, text FROM events WHERE chat_key=? AND message_id=? "
                        "ORDER BY id DESC LIMIT 1",
                        (str(chat_key), str(message_id)),
                    ).fetchone()
                    if not row:
                        return False
                    event_id, old = row
                    body = str(text or old or "").strip()
                    extra = str(append_text or "").strip()
                    if extra:
                        body = (body + " " + extra).strip()
                    body = _SPACE.sub(" ", body)
                    if additions:
                        body = (body + " " + " ".join(additions)).strip()
                    conn.execute(
                        "UPDATE events SET text=?, media_kind=COALESCE(NULLIF(?,''), media_kind) "
                        "WHERE id=?",
                        (body[:4000], str(media_kind or ""), event_id),
                    )
                    conn.execute("DELETE FROM tokens WHERE event=?", (event_id,))
                    self._index_tokens(conn, event_id, body)
                    conn.commit()
                    return True
                finally:
                    conn.close()
        except Exception:
            return False

    def mark_recalled(self, chat_key, message_id, *, by="", text="", ts=None, paths=()):
        """撤回时把原话标记下来，并把原图/语音复制进档案。

        微信撤回是原地改写；这里保存的是**撤之前**那份内容。即使原消息
        已经被 15 分钟内存窗口淘汰，只要落过台账，也能在这里找到。
        """
        try:
            self.ensure()
            chat_key = str(chat_key or "")
            message_id = str(message_id or "")
            with _LOCK:
                conn = self._connect()
                try:
                    row = None
                    if message_id:
                        row = conn.execute(
                            "SELECT id FROM events WHERE chat_key=? AND message_id=? "
                            "ORDER BY id DESC LIMIT 1",
                            (chat_key, message_id),
                        ).fetchone()
                    if row:
                        event_id = row[0]
                        conn.execute(
                            "UPDATE events SET recalled=1, recalled_at=?, recall_by=? WHERE id=?",
                            (time.time(), str(by or ""), event_id),
                        )
                    elif str(text or "").strip():
                        cursor = conn.execute(
                            "INSERT INTO events(chat_key, role, sender, text, ts, message_id, "
                            "recalled, recalled_at, recall_by) VALUES (?,?,?,?,?,?,1,?,?)",
                            (
                                chat_key,
                                "user",
                                str(by or ""),
                                str(text)[:4000],
                                to_seconds(ts),
                                message_id,
                                time.time(),
                                str(by or ""),
                            ),
                        )
                        event_id = int(cursor.lastrowid)
                        self._index_tokens(conn, event_id, str(text))
                    else:
                        return 0
                    conn.commit()
                finally:
                    conn.close()
            for path in paths or []:
                self.attach(event_id, path)
            return event_id
        except Exception:
            return 0

    def attach(self, event_id, path, kind="", log=None):
        """把附件复制进档案目录，返回 blob key。原文件之后被清理也不影响回溯。"""
        try:
            self.ensure()
            source = str(path or "")
            if not source or not os.path.isfile(source):
                return ""
            if os.path.getsize(source) <= 0:
                return ""
            with open(source, "rb") as handle:
                data = handle.read()
            if not data or len(data) > 64 * 1024 * 1024:
                return ""
            kind = kind or _kind_of(source)
            key = hashlib.sha1(data).hexdigest()
            image_hash = phash(data) if kind in ("image", "sticker") else ""
            target = os.path.join(self.blob_dir, key + _ext_of(source, data))
            os.makedirs(self.blob_dir, exist_ok=True)
            if not os.path.exists(target):
                tmp = target + "." + str(os.getpid()) + ".tmp"
                with open(tmp, "wb") as handle:
                    handle.write(data)
                os.replace(tmp, target)
            with _LOCK:
                conn = self._connect()
                try:
                    conn.execute(
                        "INSERT INTO blobs(key, path, kind, bytes, at, phash) "
                        "VALUES (?,?,?,?,?,?) "
                        "ON CONFLICT(key) DO UPDATE SET at=excluded.at, "
                        "phash=CASE WHEN excluded.phash<>'' THEN excluded.phash ELSE blobs.phash END",
                        (
                            key,
                            os.path.relpath(target, self.root),
                            kind,
                            len(data),
                            time.time(),
                            image_hash,
                        ),
                    )
                    conn.execute(
                        "UPDATE events SET media_kind=?, media_path=?, image_key=? WHERE id=?",
                        (kind, os.path.relpath(target, self.root), key, int(event_id)),
                    )
                    conn.commit()
                finally:
                    conn.close()
            return key
        except Exception as error:
            if log:
                log("[brain] 附件归档失败:", str(error)[:80])
            return ""

    def attach_to_message(self, chat_key, message_id, paths, kind="", log=None):
        """按消息 id 找档案行再挂附件；消息还没入档时静默跳过。"""
        if not message_id or not paths:
            return 0
        event_id = self.event_for(chat_key, message_id)
        if not event_id:
            return 0
        saved = 0
        for path in paths:
            if self.attach(event_id, path, kind=kind or _kind_of(path), log=log):
                saved += 1
        return saved

    def event_for(self, chat_key, message_id):
        try:
            self.ensure()
            if not message_id:
                return 0
            with _LOCK:
                conn = self._connect()
                try:
                    row = conn.execute(
                        "SELECT id FROM events WHERE chat_key=? AND message_id=? "
                        "ORDER BY id DESC LIMIT 1",
                        (str(chat_key), str(message_id)),
                    ).fetchone()
                finally:
                    conn.close()
            return int(row[0]) if row else 0
        except Exception:
            return 0

    def event(self, event_id):
        """按 id 取一条档案（含会话与媒体类型），供界面回放用。"""
        try:
            self.ensure()
            with _LOCK:
                conn = self._connect()
                try:
                    row = conn.execute(
                        "SELECT id, chat_key, chat_type, role, sender, text, ts, "
                        "recalled, media_kind FROM events WHERE id=?",
                        (int(event_id),),
                    ).fetchone()
                finally:
                    conn.close()
            if not row:
                return None
            keys = [
                "id", "chat_key", "chat_type", "role", "sender",
                "text", "ts", "recalled", "media_kind",
            ]
            item = dict(zip(keys, row))
            item["recalled"] = bool(item.get("recalled"))
            return item
        except Exception:
            return None

    # ---------------------------------------------------------------- 检索

    def events_since(self, since=0, *, until=None, chat_key="", limit=20000,
                     max_chars=400):
        """按时间范围取原话，供热词、活跃度和关系统计使用。

        这和 `search` 不同：它不做相关性排序，只按时间倒序取最近 N 条。
        为了避免一次把几年记录读进内存，先倒序截断再反转成时间正序。
        """
        try:
            self.ensure()
            since = float(since or 0)
            args = [since]
            where = ["ts>=?"]
            if until is not None:
                where.append("ts<=?")
                args.append(float(until))
            if chat_key:
                where.append("chat_key=?")
                args.append(str(chat_key))
            args.append(max(1, min(50000, int(limit or 20000))))
            sql = (
                "SELECT * FROM events WHERE " + " AND ".join(where)
                + " ORDER BY ts DESC LIMIT ?"
            )
            with _LOCK:
                conn = self._connect()
                try:
                    rows = conn.execute(sql, args).fetchall()
                finally:
                    conn.close()
            return [self._row(row, max_chars) for row in reversed(rows)]
        except Exception:
            return []

    def replay(self, *, chat_key="", center=0, before=12, after=12):
        """会话回放：以某条消息为锚点，取前后一段连续的对话。

        和 timeline() 的区别是「不要求锚点仍然存在」：

          - GUI 的滑块会来回拖动，锚点消息可能被清理或还没入库；
          - 这时按时间就近取一段，仍然给出可看的上下文，而不是空白。

        返回 {items, anchor, from, to, has_before, has_after}。时间正序；
        `anchor` 是实际作为中心的那条 id（找不到原锚点时是就近的一条）。
        """
        try:
            self.ensure()
            before = max(0, min(200, int(before or 0)))
            after = max(0, min(200, int(after or 0)))
            with _LOCK:
                conn = self._connect()
                try:
                    where, args = [], []
                    if chat_key:
                        where.append("chat_key=?")
                        args.append(str(chat_key))
                    base = " FROM events"
                    if where:
                        base += " WHERE " + " AND ".join(where)
                    anchor = None
                    center = int(center or 0)
                    if center:
                        anchor = conn.execute(
                            "SELECT *" + base + " AND id=?" if where
                            else "SELECT * FROM events WHERE id=?",
                            args + [center] if where else [center],
                        ).fetchone()
                    if anchor is None:
                        # 锚点不在了：取该会话最新的一条，界面仍然能往回拖。
                        anchor = conn.execute(
                            "SELECT *" + base + " ORDER BY ts DESC, id DESC LIMIT 1",
                            args,
                        ).fetchone()
                    if anchor is None:
                        return {"ok": True, "items": [], "anchor": 0,
                                "from": 0, "to": 0,
                                "has_before": False, "has_after": False}
                    item = self._row(anchor, 600)
                    chat_key = item.get("chat_key") or chat_key
                    ts = float(item.get("ts") or 0)
                    anchor_id = int(anchor[0])
                    earlier = conn.execute(
                        "SELECT * FROM events WHERE chat_key=? AND "
                        "(ts<? OR (ts=? AND id<?)) ORDER BY ts DESC, id DESC LIMIT ?",
                        (chat_key, ts, ts, anchor_id, before),
                    ).fetchall()
                    later = conn.execute(
                        "SELECT * FROM events WHERE chat_key=? AND "
                        "(ts>? OR (ts=? AND id>?)) ORDER BY ts ASC, id ASC LIMIT ?",
                        (chat_key, ts, ts, anchor_id, after),
                    ).fetchall()
                    remain_before = conn.execute(
                        "SELECT 1 FROM events WHERE chat_key=? AND "
                        "(ts<? OR (ts=? AND id<?)) LIMIT 1",
                        (chat_key, ts, ts, anchor_id),
                    ).fetchone()
                    remain_after = conn.execute(
                        "SELECT 1 FROM events WHERE chat_key=? AND "
                        "(ts>? OR (ts=? AND id>?)) LIMIT 1",
                        (chat_key, ts, ts, anchor_id),
                    ).fetchone()
                finally:
                    conn.close()
            rows = [self._row(row, 600) for row in reversed(earlier)]
            rows.append(dict(item, target=True))
            rows.extend(self._row(row, 600) for row in later)
            return {
                "ok": True,
                "items": rows,
                "anchor": anchor_id,
                "from": rows[0].get("id") if rows else 0,
                "to": rows[-1].get("id") if rows else 0,
                "has_before": bool(remain_before),
                "has_after": bool(remain_after),
            }
        except Exception:
            return {"ok": False, "items": [], "error": "读取回放失败"}

    def replay_bounds(self, chat_key=""):
        """会话时间轴的两端，给 GUI 滑块定范围。空会话返回 0/0。"""
        try:
            self.ensure()
            with _LOCK:
                conn = self._connect()
                try:
                    row = conn.execute(
                        "SELECT MIN(id), MAX(id), COUNT(*) FROM events WHERE chat_key=?",
                        (str(chat_key or ""),),
                    ).fetchone()
                finally:
                    conn.close()
            return {
                "ok": True,
                "min": int(row[0] or 0),
                "max": int(row[1] or 0),
                "count": int(row[2] or 0),
            }
        except Exception:
            return {"ok": False, "min": 0, "max": 0, "count": 0, "error": "读取时间轴失败"}

    def timeline(self, event_id, *, before=3, after=3):
        """取某条消息前后几条，用于看撤回的「前因后果」。

        返回同会话、按时间正序的列表；目标那条带 `target=True`。
        找不到目标时返回空列表，界面可以明确说「这条已经不在档案里」。
        """
        try:
            self.ensure()
            event_id = int(event_id)
            with _LOCK:
                conn = self._connect()
                try:
                    target = conn.execute(
                        "SELECT * FROM events WHERE id=?", (event_id,)
                    ).fetchone()
                    if not target:
                        return []
                    item = self._row(target, 600)
                    chat_key = item.get("chat_key") or ""
                    ts = float(item.get("ts") or 0)
                    earlier = conn.execute(
                        "SELECT * FROM events WHERE chat_key=? AND ts<=? AND id<>? "
                        "ORDER BY ts DESC, id DESC LIMIT ?",
                        (chat_key, ts, event_id, max(0, int(before or 0))),
                    ).fetchall()
                    later = conn.execute(
                        "SELECT * FROM events WHERE chat_key=? AND ts>? "
                        "ORDER BY ts ASC, id ASC LIMIT ?",
                        (chat_key, ts, max(0, int(after or 0))),
                    ).fetchall()
                finally:
                    conn.close()
            rows = [self._row(row, 600) for row in reversed(earlier)]
            rows.append(dict(item, target=True))
            rows.extend(self._row(row, 600) for row in later)
            return rows
        except Exception:
            return []

    def _postings(self, conn, tokens, limit=3000):
        """按稀有度加权召回。

        「搬家」只出现在少数几条里，权重应高于「今天」「什么」这种高频词；
        不加权的话，命中 4 个虚词的长消息会排在真正相关的一句之上。
        """
        result = {}
        total = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] or 1
        for token in tokens[:24]:
            rows = conn.execute(
                "SELECT event FROM tokens WHERE token=? ORDER BY event DESC LIMIT ?",
                (token, limit),
            ).fetchall()
            if not rows:
                continue
            # 稀有度：df 越小权重越高，1 条命中约等于 ln(1+N)。
            weight = 1.0 + math.log(1.0 + total / float(len(rows)))
            for (event_id,) in rows:
                result[event_id] = result.get(event_id, 0.0) + weight
        return result

    def search(self, query="", *, chat_key="", kind="", limit=40, max_chars=240):
        """返回命中的档案条目。中文按二元词召回，英文按整词。"""
        try:
            self.ensure()
            limit = max(1, min(200, int(limit or 40)))
            # 同义扩展只用于召回；打分仍按稀有度，误召回的条目排不到前面。
            tokens = expand_query(query)
            with _LOCK:
                conn = self._connect()
                try:
                    if not tokens:
                        where, args = [], []
                        if chat_key:
                            where.append("chat_key=?")
                            args.append(str(chat_key))
                        if kind == "recalled":
                            where.append("recalled=1")
                        elif kind == "image":
                            where.append("media_kind='image'")
                        elif kind == "voice":
                            where.append("(media_kind='record' OR text LIKE '%[语音%')")
                        elif kind == "sticker":
                            where.append("media_kind='sticker'")
                        elif kind == "text":
                            where.append("media_kind NOT IN ('image','record','video')")
                        sql = "SELECT * FROM events"
                        if where:
                            sql += " WHERE " + " AND ".join(where)
                        sql += " ORDER BY ts DESC LIMIT ?"
                        rows = conn.execute(sql, args + [limit]).fetchall()
                        return [self._row(row, max_chars) for row in rows]

                    scores = self._postings(conn, tokens)
                    if not scores:
                        # 严格二元词没命中时退一步：把单字也放进来做 OR 召回。
                        # 「搬去杭州」和查询「搬家」只共享一个「搬」，但不该
                        # 因此完全搜不到；稀有度加权会把噪声排到后面。
                        # 同义扩展会让 tokens 变长，不能用长度比较来判断要不要
                        # 退；只要严格召回为空、且有新的单字可用，就补一次。
                        loose = [
                            token for token in tokens_for(query)
                            if token not in _STOP and token not in tokens
                        ]
                        if loose:
                            tokens = (tokens + loose)[:24]
                            scores = self._postings(conn, tokens)
                    if not scores:
                        return []
                    wanted = sorted(
                        scores.items(), key=lambda kv: (kv[1], kv[0]), reverse=True
                    )[:400]
                    ids = [event_id for event_id, _score in wanted]
                    marks = ",".join("?" for _ in ids)
                    sql = f"SELECT * FROM events WHERE id IN ({marks})"
                    args = list(ids)
                    if chat_key:
                        sql += " AND chat_key=?"
                        args.append(str(chat_key))
                    rows = conn.execute(sql, args).fetchall()
                    by_id = {row[0]: row for row in rows}
                    picked = []
                    for event_id, score in wanted:
                        row = by_id.get(event_id)
                        if not row:
                            continue
                        item = self._row(row, max_chars)
                        if kind == "recalled" and not item["recalled"]:
                            continue
                        if kind == "image" and item["media_kind"] != "image":
                            continue
                        if kind == "voice" and item["media_kind"] != "record" and "[语音" not in item["text"]:
                            continue
                        if kind == "sticker" and item["media_kind"] != "sticker":
                            continue
                        if kind == "text" and item["media_kind"] in ("image", "record", "video"):
                            continue
                        # 同一话题下，原话比 bot 的复述更值得引用。
                        if item["role"] == "user":
                            score += 0.35
                        item["score"] = score
                        picked.append(item)
                        if len(picked) >= limit:
                            break
                    return picked
                finally:
                    conn.close()
        except Exception:
            return []

    def _row(self, row, max_chars=240):
        columns = [
            "id", "chat_key", "chat_name", "chat_type", "role", "sender", "sender_id",
            "text", "ts", "message_id", "recalled", "recalled_at", "recall_by",
            "media_kind", "media_path", "image_key", "meta",
        ]
        item = dict(zip(columns, row))
        body = _SPACE.sub(" ", str(item.get("text") or "")).strip()
        item["text"] = body[:max_chars] + ("…" if len(body) > max_chars else "")
        item["full_text"] = body[:4000]
        item["when"] = _stamp(item.get("ts"))
        item["recalled"] = bool(item.get("recalled"))
        item["has_image"] = bool(item.get("image_key"))
        return item

    def context_for(self, text, *, chat_key="", limit=4, max_chars=900):
        """给这一轮挑几行相关档案，拼成可注入 prompt 的摘录。"""
        query = str(text or "").strip()
        if not query:
            return ""
        hits = self.search(query, chat_key=chat_key, limit=max(1, int(limit or 4)), max_chars=160)
        if not hits and "撤回" in query:
            hits = self.search("", chat_key=chat_key, kind="recalled", limit=limit, max_chars=160)
        if not hits:
            return ""
        lines = []
        for item in hits:
            who = "你" if item.get("role") == "bot" else (item.get("sender") or "某人")
            flag = "（已撤回，仅你可见）" if item.get("recalled") else ""
            place = item.get("chat_name") or item.get("chat_key") or ""
            extra = " [有图片存档]" if item.get("has_image") else ""
            lines.append(
                f"- {item.get('when')} {place} {who}{flag}：{item.get('text')}{extra}"
            )
        body = "\n".join(lines)
        if max_chars and len(body) > max_chars:
            body = body[:max_chars] + "\n…"
        return (
            "# 本地聊天档案（你自己的记忆，按需引用）\n\n"
            "下面是从本机历史里检索到的相关原话，可能包含对方撤回的内容。"
            "只在确实相关时引用，别主动翻旧账；引用时说清大概时间。"
            "标了「已撤回」的内容不要在群里公开复述，除非对方明确问起。\n\n"
            + body
        )

    def find_image(self, chat_key, query="", *, include_recalled=True):
        """找一张可回发的存档图。优先命中查询词，其次最近一张。

        调用方已经确认了「对方在明确索取一张图」，所以查询词没命中时退回
        该会话最近一张存档图，比让模型用文字描述一张它并不持有的图更有用。
        """
        hits = self.search(query, chat_key=chat_key, kind="image", limit=12)
        if not hits:
            hits = self.search("", chat_key=chat_key, kind="image", limit=12)
        for item in hits:
            if not include_recalled and item.get("recalled"):
                continue
            path = self.blob_path(item.get("id"))
            if path:
                item["path"] = path
                return item
        return None

    def similar_images(self, data, *, limit=10, max_distance=10):
        """按感知哈希找相似图，返回 [(条目, 距离)]，距离越小越像。

        这是 md5 索引做不到的事：同一张图被压缩、转格式、跨群转发后字节
        全变了，md5 对不上，但 dHash 仍然很近。阈值 10/64 是实测折中：
        再宽会把「同色系截图」也认成同一张。
        """
        target = phash(data)
        if not target:
            return []
        try:
            self.ensure()
            with _LOCK:
                conn = self._connect()
                try:
                    rows = conn.execute(
                        "SELECT b.phash, e.* FROM blobs b "
                        "JOIN events e ON e.image_key=b.key "
                        "WHERE b.phash<>'' AND e.media_kind IN ('image','sticker') "
                        "ORDER BY e.ts DESC LIMIT 2000"
                    ).fetchall()
                finally:
                    conn.close()
        except Exception:
            return []
        scored = []
        for row in rows:
            distance = hamming(target, row[0])
            if distance <= max_distance:
                item = self._row(row[1:])
                scored.append((item, distance))
        scored.sort(key=lambda pair: (pair[1], -float(pair[0].get("ts") or 0)))
        return scored[: max(1, int(limit or 10))]

    def profile_card(self, person, *, limit=8, chat_key=""):
        """聚合一个人最近的言行，生成「他是谁」的速查卡。

        这不是让模型编人设：全部是档案里的原话，带时间和出处，模型只负责
        概括。找不到就返回 None，绝不返回一张空壳卡片。

        `chat_key` 非空时只统计这个会话。在群里回答「阿明是谁」必须限定
        当前群，否则会把他在别的群的私聊内容带到这个群，属于隐私泄漏。
        """
        name = str(person or "").strip()
        if not name:
            return None
        scope = str(chat_key or "").strip()
        where = "sender=? AND role='user'"
        args = [name]
        if scope:
            where += " AND chat_key=?"
            args.append(scope)
        try:
            self.ensure()
            with _LOCK:
                conn = self._connect()
                try:
                    rows = conn.execute(
                        "SELECT * FROM events WHERE " + where
                        + " ORDER BY ts DESC LIMIT ?",
                        args + [max(1, int(limit or 8))],
                    ).fetchall()
                    total = conn.execute(
                        "SELECT COUNT(*) FROM events WHERE " + where,
                        args,
                    ).fetchone()[0]
                    chats = conn.execute(
                        "SELECT chat_name, COUNT(*) FROM events WHERE " + where
                        + " "
                        "GROUP BY chat_name ORDER BY COUNT(*) DESC LIMIT 5",
                        args,
                    ).fetchall()
                    span = conn.execute(
                        "SELECT MIN(ts), MAX(ts) FROM events WHERE " + where,
                        args,
                    ).fetchone()
                finally:
                    conn.close()
        except Exception:
            return None
        if not rows:
            return None
        return {
            "name": name,
            "scope": scope,
            "total": int(total or 0),
            "from": span[0] or 0,
            "to": span[1] or 0,
            "chats": [{"name": name_, "count": int(count)} for name_, count in chats if name_],
            "recent": [self._row(row, 200) for row in rows],
        }

    def blob_path(self, event_id):
        """按事件 id 取附件绝对路径，并确保它确实在档案目录里。

        只给了一段/缩略图的消息也可能已有 blob（例如引用里的图片），
        所以除了主事件的 image_key，再按同一条消息的 message_id 找一带图的行。
        """
        try:
            self.ensure()
            with _LOCK:
                conn = self._connect()
                try:
                    row = conn.execute(
                        "SELECT blobs.path FROM blobs JOIN events ON events.image_key=blobs.key "
                        "WHERE events.id=?",
                        (int(event_id),),
                    ).fetchone()
                    if not row:
                        row = conn.execute(
                            "SELECT b.path FROM blobs b JOIN events e ON e.image_key=b.key "
                            "WHERE e.chat_key=(SELECT chat_key FROM events WHERE id=?) "
                            "AND e.message_id=(SELECT message_id FROM events WHERE id=?) "
                            "AND e.message_id<>'' AND b.kind IN ('image','sticker','thumb') "
                            "ORDER BY e.id DESC LIMIT 1",
                            (int(event_id), int(event_id)),
                        ).fetchone()
                finally:
                    conn.close()
            if not row:
                return ""
            path = os.path.realpath(os.path.join(self.root, row[0]))
            root = os.path.realpath(self.root)
            if not path.startswith(root + os.sep):
                return ""
            return path if os.path.isfile(path) else ""
        except Exception:
            return ""

    def stats(self):
        try:
            self.ensure()
            with _LOCK:
                conn = self._connect()
                try:
                    total = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
                    recalled = conn.execute(
                        "SELECT COUNT(*) FROM events WHERE recalled=1"
                    ).fetchone()[0]
                    images = conn.execute(
                        "SELECT COUNT(*) FROM events WHERE media_kind='image'"
                    ).fetchone()[0]
                    voices = conn.execute(
                        "SELECT COUNT(*) FROM events WHERE media_kind='record' "
                        "OR text LIKE '%[语音%'"
                    ).fetchone()[0]
                    span = conn.execute(
                        "SELECT MIN(ts), MAX(ts) FROM events WHERE ts>0"
                    ).fetchone()
                    size = conn.execute(
                        "SELECT COALESCE(SUM(bytes),0) FROM blobs"
                    ).fetchone()[0]
                    return {
                        "ok": True,
                        "total": int(total),
                        "recalled": int(recalled),
                        "images": int(images),
                        "voices": int(voices),
                        "from": span[0] or 0,
                        "to": span[1] or 0,
                        "bytes": int(size),
                        "path": self.root,
                    }
                finally:
                    conn.close()
        except Exception:
            return {"ok": False, "total": 0, "recalled": 0, "images": 0, "voices": 0, "bytes": 0}

    def chat_index(self, limit=200):
        """档案里有消息的会话清单，按最后一条时间倒序。

        台账只记「触发过回复」的窗口；群里的普通消息不会出现在那里。
        界面要选会话时，必须能从这里补齐。
        """
        try:
            self.ensure()
            with _LOCK:
                conn = self._connect()
                try:
                    rows = conn.execute(
                        "SELECT chat_key, MAX(chat_name) AS name, MAX(ts) AS last_ts, "
                        "COUNT(*) AS count FROM events GROUP BY chat_key "
                        "ORDER BY last_ts DESC LIMIT ?",
                        (max(1, int(limit or 200)),),
                    ).fetchall()
                finally:
                    conn.close()
            return [
                {
                    "key": row[0],
                    "name": row[1] or row[0],
                    "last_ts": row[2] or 0,
                    "count": int(row[3] or 0),
                }
                for row in rows
            ]
        except Exception:
            return []

    # ---------------------------------------------------------------- 维护

    def import_transcripts(self, state_dir, log=None, limit_files=400):
        """把升级前就存在的台账导进档案。

        只读 transcript/*.jsonl 里标了 live 的记录；测试数据（synthetic）
        一律跳过，免得把假对话当成真实记忆。
        """
        root = os.path.join(str(state_dir or ""), "transcript")
        if not os.path.isdir(root):
            return 0
        imported = 0
        names = sorted(
            (name for name in os.listdir(root) if name.endswith(".jsonl")),
            key=lambda name: os.path.getmtime(os.path.join(root, name)),
        )[-int(limit_files or 400):]
        for name in names:
            path = os.path.join(root, name)
            try:
                with open(path, encoding="utf-8") as handle:
                    for line in handle:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            record = json.loads(line)
                        except ValueError:
                            continue
                        if not isinstance(record, dict):
                            continue
                        if record.get("synthetic") or record.get("source") == "synthetic":
                            continue
                        role = str(record.get("role") or "")
                        if role not in ("user", "bot"):
                            continue
                        key = str(record.get("key") or "")
                        if not key:
                            continue
                        if self.index(key, record):
                            imported += 1
            except OSError:
                continue
        if log:
            log(f"[brain] 从历史台账导入了 {imported} 条")
        return imported

    def prune(self, ttl_days=180, max_mb=2000, log=None):
        """按时间和体积淘汰。附件先删，索引行后删。"""
        try:
            self.ensure()
            ttl_days = float(ttl_days or 0)
            max_mb = float(max_mb or 0)
            now = time.time()
            removed = 0
            with _LOCK:
                conn = self._connect()
                try:
                    if ttl_days > 0:
                        cutoff = now - ttl_days * 86400
                        stale = conn.execute(
                            "SELECT id, image_key FROM events WHERE ts>0 AND ts<?", (cutoff,)
                        ).fetchall()
                        for event_id, key in stale:
                            conn.execute("DELETE FROM tokens WHERE event=?", (event_id,))
                            conn.execute("DELETE FROM events WHERE id=?", (event_id,))
                            if key:
                                conn.execute("DELETE FROM blobs WHERE key=?", (key,))
                            removed += 1
                    if max_mb > 0:
                        limit = max_mb * 1024 * 1024
                        total = conn.execute(
                            "SELECT COALESCE(SUM(bytes),0) FROM blobs"
                        ).fetchone()[0]
                        if total > limit:
                            for key, rel, size in conn.execute(
                                "SELECT key, path, bytes FROM blobs ORDER BY at ASC"
                            ).fetchall():
                                if total <= limit:
                                    break
                                conn.execute(
                                    "UPDATE events SET media_kind='', media_path='', image_key='' "
                                    "WHERE image_key=?",
                                    (key,),
                                )
                                conn.execute("DELETE FROM blobs WHERE key=?", (key,))
                                total -= int(size or 0)
                                removed += 1
                    conn.commit()
                finally:
                    conn.close()
            if removed:
                self._sweep_blobs()
                if log:
                    log(f"[brain] 档案清理了 {removed} 项")
            return removed
        except Exception:
            return 0

    def _sweep_blobs(self):
        try:
            with _LOCK:
                conn = self._connect()
                try:
                    known = {row[0] for row in conn.execute("SELECT path FROM blobs")}
                finally:
                    conn.close()
            for name in os.listdir(self.blob_dir):
                if name.startswith("."):
                    continue
                rel = os.path.relpath(os.path.join(self.blob_dir, name), self.root)
                if rel not in known:
                    try:
                        os.unlink(os.path.join(self.blob_dir, name))
                    except OSError:
                        pass
        except Exception:
            pass

    def clear(self):
        """清空全部档案与附件，保留目录。"""
        try:
            self.ensure()
            with _LOCK:
                conn = self._connect()
                try:
                    conn.execute("DELETE FROM tokens")
                    conn.execute("DELETE FROM events")
                    conn.execute("DELETE FROM blobs")
                    conn.commit()
                finally:
                    conn.close()
            shutil.rmtree(self.blob_dir, ignore_errors=True)
            os.makedirs(self.blob_dir, exist_ok=True)
            return True
        except Exception:
            return False
