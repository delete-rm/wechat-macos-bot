"""语义混合记忆检索（零依赖离线语义向量 + 可选 /embeddings API + RRF 融合）。

解决现有倒排索引“字面无重合词就搜不到”的痛点：
  例：聊天记录里是「老周腰间盘突出要卧床」，用户问「老周最近身体怎么样」——
  没有共同二元词，纯倒排召回率为 0；概念簇 + 字符 n-gram 哈希向量或
  OpenAI 兼容 /embeddings 向量可以稳定把它拉进候选，再和词面检索做
  Reciprocal Rank Fusion (RRF) 混合重排。

存储：<state_dir>/brain/semantic.sqlite（纯 stdlib sqlite3 + struct，无 numpy 依赖）。
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import os
import re
import sqlite3
import struct
import threading
import time
import urllib.error
import urllib.request

OFFLINE_DIM = 256
_CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+")
_WORD = re.compile(r"[a-z0-9_]{2,}")

# 高频日常概念簇：把同一语义域的不同日常表达映射到共享语义维度，
# 即使不配云端 embedding 模型，也能实现“换个说法照样召回”。
CONCEPT_CLUSTERS = {
    "health": (
        "身体", "健康", "生病", "医院", "看病", "复诊", "手术", "体检", "发烧",
        "感冒", "咳嗽", "头疼", "头痛", "腰疼", "腰痛", "腰间盘", "卧床", "吃药",
        "康复", "住院", "挂号", "牙疼", "失眠", "不舒服", "咋样", "好点没",
    ),
    "expense": (
        "报销", "发票", "打车", "打车费", "车费", "差旅", "费用", "退款", "退钱",
        "预算", "花费", "账单", "转账", "付款", "收款", "工资", "薪水", "发薪", "奖金",
    ),
    "housing": (
        "搬家", "搬走", "搬到", "搬去", "租房", "房租", "新家", "房子", "买房",
        "地址", "住哪", "住在", "小区", "合租", "退租", "房东", "装修", "水电",
    ),
    "work": (
        "工作", "上班", "加班", "公司", "项目", "需求", "上线", "发版", "发布",
        "排期", "周报", "汇报", "开会", "会议", "例会", "答辩", "面试", "入职",
        "离职", "跳槽", "offer", "试用期", "老板", "同事", "绩效", "出差",
    ),
    "food": (
        "吃饭", "聚餐", "饭局", "餐厅", "饭店", "外卖", "火锅", "烧烤", "咖啡",
        "奶茶", "订座", "请客", "早饭", "午饭", "晚饭", "夜宵", "好吃", "忌口", "过敏",
    ),
    "tech": (
        "bug", "崩溃", "报错", "异常", "修复", "补丁", "版本", "部署", "服务器",
        "接口", "数据库", "代码", "日志", "测试", "回归", "卡顿", "cpu", "内存",
        "微信", "机器人", "脚本", "插件",
    ),
    "travel": (
        "旅游", "旅行", "机票", "高铁", "火车", "酒店", "民宿", "签证", "护照",
        "机场", "航班", "出发", "回老家", "放假", "假期", "周末", "景区", "攻略",
    ),
    "contract": (
        "合同", "协议", "签约", "签字", "报价", "方案", "甲方", "乙方", "条款",
        "审批", "盖章", "交付", "验收", "尾款", "定金", "客户",
    ),
    "pet": (
        "猫", "狗", "宠物", "猫咪", "小猫", "小狗", "猫粮", "狗粮", "铲屎",
        "疫苗", "绝育", "驱虫", "宠物医院",
    ),
    "study": (
        "考试", "复习", "成绩", "挂科", "论文", "毕业", "导师", "学校", "考研",
        "留学", "作业", "课程", "刷题", "证书",
    ),
}


def _hash_bucket(token, dim=OFFLINE_DIM):
    digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
    val, sign_raw = struct.unpack("<II", digest)
    return val % dim, (1.0 if (sign_raw & 1) == 0 else -1.0)


def _normalize(vec):
    norm = math.sqrt(sum(v * v for v in vec))
    if norm <= 1e-12:
        return vec
    return [v / norm for v in vec]


def embed_offline(text, *, dim=OFFLINE_DIM):
    """纯离线 256 维语义向量：概念簇权重 + 中英文词/二元词随机投影。"""
    raw = str(text or "").strip().lower()
    if not raw:
        return [0.0] * dim
    vec = [0.0] * dim

    # 1. 概念簇信号（高权重，让同义词/上下位词聚在同一方向）
    for concept, keywords in CONCEPT_CLUSTERS.items():
        hits = 0
        for kw in keywords:
            if kw in raw:
                hits += 1
        if hits:
            weight = 2.6 * min(hits, 3)
            b1, s1 = _hash_bucket("concept:" + concept + ":a", dim)
            b2, s2 = _hash_bucket("concept:" + concept + ":b", dim)
            vec[b1] += s1 * weight
            vec[b2] += s2 * (weight * 0.7)

    # 2. 中文二元词 / 三元词 + 英文整词
    for run in _CJK.findall(raw):
        n = len(run)
        if n == 1:
            b, s = _hash_bucket("c1:" + run, dim)
            vec[b] += s * 0.6
        else:
            for i in range(n - 1):
                b, s = _hash_bucket("c2:" + run[i:i + 2], dim)
                vec[b] += s * 1.0
            for i in range(n - 2):
                b, s = _hash_bucket("c3:" + run[i:i + 3], dim)
                vec[b] += s * 0.7
    for word in _WORD.findall(raw):
        b, s = _hash_bucket("w:" + word, dim)
        vec[b] += s * 1.4

    return _normalize(vec)


def embed_remote(text, *, cfg, timeout=10.0):
    """可选：调用 OpenAI 兼容 /embeddings 接口；未配置或失败返回 None。"""
    model = str((cfg or {}).get("embedding_model") or "").strip()
    if not model:
        return None
    base = (
        str((cfg or {}).get("embedding_api_base") or "").strip()
        or str((cfg or {}).get("api_base") or "").strip()
    )
    if not base:
        return None
    api_key = (
        str((cfg or {}).get("embedding_api_key") or "").strip()
        or str((cfg or {}).get("api_key") or "").strip()
    )
    url = base.rstrip("/") + "/embeddings"
    payload = json.dumps({"model": model, "input": str(text or "")[:1500]}).encode("utf-8")
    req = urllib.request.Request(
        url,
        payload,
        {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", "ignore") or "{}")
        vec = data["data"][0]["embedding"]
        if isinstance(vec, list) and vec:
            return _normalize([float(x) for x in vec])
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError, IndexError, TypeError):
        return None
    return None


def embed(text, *, cfg=None):
    """优先云端 /embeddings（若配置了 embedding_model），否则走零依赖离线语义向量。"""
    if cfg and str(cfg.get("embedding_model") or "").strip():
        remote = embed_remote(text, cfg=cfg)
        if remote:
            return remote, str(cfg.get("embedding_model"))
    return embed_offline(text), "offline-v1"


def cosine(a, b):
    """计算两个同维向量的余弦相似度（输入已归一化时退化为点积）。"""
    if not a or not b or len(a) != len(b):
        return 0.0
    return sum(x * y for x, y in zip(a, b))


def _pack(vec):
    return struct.pack(f"<{len(vec)}f", *vec)


def _unpack(blob):
    if not blob or len(blob) % 4 != 0:
        return []
    return list(struct.unpack(f"<{len(blob) // 4}f", blob))


def hybrid_merge(lexical_items, semantic_items, *, key_fn=None, k=60, limit=8):
    """Reciprocal Rank Fusion (RRF) 混合重排：融合词面检索与语义向量检索结果。"""
    key_of = key_fn or (lambda item: item.get("id"))
    scores = {}
    items = {}
    for rank, item in enumerate(lexical_items or [], start=1):
        key = key_of(item)
        if key is None:
            continue
        scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank)
        items.setdefault(key, item)
    for rank, item in enumerate(semantic_items or [], start=1):
        key = key_of(item)
        if key is None:
            continue
        scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank)
        items.setdefault(key, item)
    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    out = []
    for key, rrf_score in ranked[:limit]:
        row = dict(items[key])
        row["rrf_score"] = round(rrf_score, 5)
        out.append(row)
    return out


class SemanticIndex:
    """轻量本地 SQLite 向量索引（与 Brain 互补，绝不拖慢入站消息主线程）。"""

    def __init__(self, db_path, *, max_rows=20000):
        self.db_path = db_path
        self.max_rows = max(500, int(max_rows))
        self._lock = threading.RLock()
        self._init_db()

    def _connect(self):
        directory = os.path.dirname(self.db_path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def _init_db(self):
        with self._lock, contextlib.closing(self._connect()) as conn, conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS vectors (
                    doc_id TEXT PRIMARY KEY,
                    chat_key TEXT NOT NULL DEFAULT '',
                    kind TEXT NOT NULL DEFAULT 'msg',
                    ts REAL NOT NULL DEFAULT 0,
                    model TEXT NOT NULL DEFAULT 'offline-v1',
                    dim INTEGER NOT NULL DEFAULT 256,
                    text TEXT NOT NULL DEFAULT '',
                    meta TEXT NOT NULL DEFAULT '{}',
                    vec BLOB NOT NULL
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_vec_chat_ts ON vectors(chat_key, ts DESC)")

    def upsert(self, doc_id, text, *, chat_key="", kind="msg", ts=0.0, meta=None, cfg=None):
        body = str(text or "").strip()
        if not doc_id or not body:
            return False
        vec, model = embed(body, cfg=cfg)
        blob = _pack(vec)
        now = float(ts or time.time())
        meta_json = json.dumps(meta or {}, ensure_ascii=False)
        with self._lock, contextlib.closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO vectors(doc_id, chat_key, kind, ts, model, dim, text, meta, vec)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(doc_id) DO UPDATE SET
                    chat_key=excluded.chat_key,
                    kind=excluded.kind,
                    ts=excluded.ts,
                    model=excluded.model,
                    dim=excluded.dim,
                    text=excluded.text,
                    meta=excluded.meta,
                    vec=excluded.vec
                """,
                (str(doc_id), str(chat_key or ""), str(kind or "msg"), now, model, len(vec), body[:800], meta_json, blob),
            )
            # 超过上限时裁剪最老的记录，保持磁盘和查询耗时可控。
            count = conn.execute("SELECT COUNT(*) FROM vectors").fetchone()[0]
            if count > self.max_rows:
                drop = count - self.max_rows
                conn.execute(
                    "DELETE FROM vectors WHERE doc_id IN (SELECT doc_id FROM vectors ORDER BY ts ASC LIMIT ?)",
                    (drop,),
                )
        return True

    def search(self, query, *, chat_key="", kind="", limit=6, min_score=0.22, scan_limit=3000, cfg=None):
        q_text = str(query or "").strip()
        if not q_text:
            return []
        q_vec, q_model = embed(q_text, cfg=cfg)
        q_dim = len(q_vec)
        sql = "SELECT doc_id, chat_key, kind, ts, text, meta, vec FROM vectors WHERE model=? AND dim=?"
        params = [q_model, q_dim]
        if chat_key:
            sql += " AND chat_key=?"
            params.append(str(chat_key))
        if kind:
            sql += " AND kind=?"
            params.append(str(kind))
        sql += " ORDER BY ts DESC LIMIT ?"
        params.append(int(scan_limit))

        with self._lock, contextlib.closing(self._connect()) as conn:
            rows = conn.execute(sql, params).fetchall()

        scored = []
        for doc_id, ckey, rkind, ts, text, meta_raw, blob in rows:
            score = cosine(q_vec, _unpack(blob))
            if score < min_score:
                continue
            try:
                meta = json.loads(meta_raw or "{}")
            except ValueError:
                meta = {}
            scored.append({
                "id": doc_id,
                "chat_key": ckey,
                "kind": rkind,
                "ts": ts,
                "text": text,
                "meta": meta,
                "score": round(score, 4),
            })
        scored.sort(key=lambda r: (r["score"], r["ts"]), reverse=True)
        return scored[:limit]

    def backfill_from_brain(self, brain, *, limit=1500, cfg=None):
        """从现有 Brain SQLite 增量回填历史聊天记录到语义向量库（跳过已索引条目）。"""
        if brain is None:
            return 0
        brain_db = getattr(brain, "db_path", "") or ""
        if not brain_db or not os.path.isfile(brain_db):
            return 0
        rows = []
        try:
            with contextlib.closing(sqlite3.connect(brain_db, timeout=5.0)) as bconn:
                rows = bconn.execute(
                    """
                    SELECT id, chat_key, sender, text, ts, message_id
                    FROM events
                    WHERE TRIM(COALESCE(text, '')) != ''
                    ORDER BY ts DESC
                    LIMIT ?
                    """,
                    (max(1, int(limit or 1500)),),
                ).fetchall()
        except sqlite3.Error:
            return 0
        if not rows:
            return 0

        with self._lock, contextlib.closing(self._connect()) as conn:
            existing = {
                r[0] for r in conn.execute("SELECT doc_id FROM vectors").fetchall()
            }
        added = 0
        for row_id, chat_key, sender, text, ts, msg_id in rows:
            doc_id = str(msg_id or f"brain:{row_id}")
            if doc_id in existing:
                continue
            body = str(text or "").strip()
            if len(body) < 3:
                continue
            if self.upsert(
                doc_id,
                body,
                chat_key=chat_key or "",
                ts=float(ts or 0),
                meta={"sender_name": str(sender or "")},
                cfg=cfg,
            ):
                existing.add(doc_id)
                added += 1
        return added
