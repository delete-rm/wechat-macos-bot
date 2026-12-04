"""用量账本：记下每次模型调用的 token 和花费，并做每日预算保护。

为什么产品级 bot 必须要它：

  1. 群聊里每被 @ 一次就是一次真实扣费。没有账本时，用户只能月底看账单
     才知道「这个月怎么花了这么多」。
  2. 网关普遍不返回价格，只返回 token；价格必须由本地配置折算，才算得准。
  3. 一旦某个群被刷屏或提示词写炸，单日花费会翻十倍。需要一条硬闸：
     超过预算就拒绝再调模型，把这一轮降级成「今天额度已用完」，
     而不是继续烧钱。

存储：<state_dir>/usage.db（SQLite，本机，0600）。
每行是一次调用：ts / model / chat_key / prompt_tokens / completion_tokens /
cost / ms / ok。
只记数字，不记 prompt 内容。失败调用同样记一行（ok=0），这样能算失败率，
也能看出网关抖动是从几点开始的。

chat_key 只存会话标识（`group:xxx@chatroom` / `user:xxx`），不存聊天内容，
用来回答「哪个群最费钱」。

价格单位统一用「每百万 token 的货币单位」，币种只是展示文案，不做汇率换算。
"""

from __future__ import annotations

import os
import sqlite3
import threading
import time

_LOCK = threading.RLock()
MAX_ROWS = 200000


def _price_table(cfg):
    """从配置里读价格。允许按模型覆盖，缺省用全局单价。"""
    table = cfg.get("usage_prices") or {}
    if not isinstance(table, dict):
        table = {}
    return table


def price_for(cfg, model):
    """返回 (输入单价, 输出单价)，单位：每百万 token。"""
    table = _price_table(cfg)
    row = table.get(str(model or "")) or table.get("*") or {}
    if not isinstance(row, dict):
        row = {}
    try:
        inp = float(row.get("input", cfg.get("usage_input_price", 0) or 0))
    except (TypeError, ValueError):
        inp = 0.0
    try:
        out = float(row.get("output", cfg.get("usage_output_price", 0) or 0))
    except (TypeError, ValueError):
        out = 0.0
    return max(0.0, inp), max(0.0, out)


def cost_of(cfg, model, prompt_tokens, completion_tokens):
    inp, out = price_for(cfg, model)
    return (
        max(0, int(prompt_tokens or 0)) * inp
        + max(0, int(completion_tokens or 0)) * out
    ) / 1_000_000.0


class UsageBook:
    def __init__(self, path):
        self.path = str(path)
        self._ready = False

    def _connect(self):
        os.makedirs(os.path.dirname(self.path) or ".", mode=0o700, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=5)
        conn.execute("PRAGMA journal_mode=WAL")
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass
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
                    CREATE TABLE IF NOT EXISTS calls (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        ts REAL NOT NULL,
                        model TEXT DEFAULT '',
                        chat_key TEXT DEFAULT '',
                        prompt_tokens INTEGER DEFAULT 0,
                        completion_tokens INTEGER DEFAULT 0,
                        cost REAL DEFAULT 0,
                        ms REAL DEFAULT 0,
                        ok INTEGER DEFAULT 1
                    );
                    CREATE INDEX IF NOT EXISTS calls_ts ON calls(ts);
                    """
                )
                columns = {
                    row[1] for row in conn.execute("PRAGMA table_info(calls)").fetchall()
                }
                if "ms" not in columns:
                    conn.execute("ALTER TABLE calls ADD COLUMN ms REAL DEFAULT 0")
                if "ok" not in columns:
                    conn.execute("ALTER TABLE calls ADD COLUMN ok INTEGER DEFAULT 1")
                if "chat_key" not in columns:
                    conn.execute("ALTER TABLE calls ADD COLUMN chat_key TEXT DEFAULT ''")
                conn.commit()
            finally:
                conn.close()
            self._ready = True

    def record(self, cfg, usage, model="", *, now=None, ms=0, ok=True, chat_key=""):
        """记一次调用。usage 直接来自 OpenAI 兼容响应；失败调用传 ok=False。"""
        try:
            prompt = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
            completion = int(
                usage.get("completion_tokens") or usage.get("output_tokens") or 0
            )
        except (TypeError, ValueError):
            return 0.0
        if ok and prompt <= 0 and completion <= 0:
            return 0.0
        model = str(model or cfg.get("model") or "")[:80]
        chat_key = str(chat_key or "")[:120]
        cost = cost_of(cfg, model, prompt, completion)
        ts = time.time() if now is None else float(now)
        try:
            ms = max(0.0, float(ms or 0))
        except (TypeError, ValueError):
            ms = 0.0
        try:
            self.ensure()
            with _LOCK:
                conn = self._connect()
                try:
                    conn.execute(
                        "INSERT INTO calls(ts, model, chat_key, prompt_tokens, "
                        "completion_tokens, cost, ms, ok) VALUES (?,?,?,?,?,?,?,?)",
                        (ts, model, chat_key, prompt, completion, cost, ms,
                         1 if ok else 0),
                    )
                    conn.commit()
                finally:
                    conn.close()
        except Exception:
            return 0.0
        return cost

    def summary(self, *, since=None, until=None, chat_key=None):
        self.ensure()
        where = []
        args = []
        if since is not None:
            where.append("ts>=?")
            args.append(float(since))
        if until is not None:
            where.append("ts<=?")
            args.append(float(until))
        if chat_key is not None:
            where.append("chat_key=?")
            args.append(str(chat_key))
        sql = (
            "SELECT COUNT(*), COALESCE(SUM(prompt_tokens),0), "
            "COALESCE(SUM(completion_tokens),0), COALESCE(SUM(cost),0), "
            "COALESCE(SUM(CASE WHEN ok=0 THEN 1 ELSE 0 END),0), "
            "COALESCE(AVG(CASE WHEN ok=1 AND ms>0 THEN ms END),0) FROM calls"
        )
        if where:
            sql += " WHERE " + " AND ".join(where)
        with _LOCK:
            conn = self._connect()
            try:
                row = conn.execute(sql, args).fetchone() or (0, 0, 0, 0, 0, 0)
            finally:
                conn.close()
        return {
            "calls": int(row[0] or 0),
            "prompt_tokens": int(row[1] or 0),
            "completion_tokens": int(row[2] or 0),
            "cost": float(row[3] or 0),
            "failed": int(row[4] or 0),
            "avg_ms": float(row[5] or 0),
        }

    def by_model(self, *, since=None, limit=12):
        self.ensure()
        where = "WHERE ts>=?" if since is not None else ""
        args = [float(since)] if since is not None else []
        sql = (
            "SELECT model, COUNT(*), COALESCE(SUM(prompt_tokens),0), "
            "COALESCE(SUM(completion_tokens),0), COALESCE(SUM(cost),0), "
            "COALESCE(SUM(CASE WHEN ok=0 THEN 1 ELSE 0 END),0) "
            "FROM calls " + where + " GROUP BY model ORDER BY 5 DESC LIMIT ?"
        )
        args.append(max(1, int(limit or 12)))
        with _LOCK:
            conn = self._connect()
            try:
                rows = conn.execute(sql, args).fetchall()
            finally:
                conn.close()
        return [
            {
                "model": row[0] or "(未标注)",
                "calls": int(row[1] or 0),
                "prompt_tokens": int(row[2] or 0),
                "completion_tokens": int(row[3] or 0),
                "cost": float(row[4] or 0),
                "failed": int(row[5] or 0),
            }
            for row in rows
        ]

    def by_chat(self, *, since=None, limit=10):
        """按会话拆分花费。空 chat_key（后台任务）单独归为「后台任务」。"""
        self.ensure()
        where = "WHERE ts>=? AND chat_key<>''" if since is not None else "WHERE chat_key<>''"
        args = [float(since)] if since is not None else []
        sql = (
            "SELECT chat_key, COUNT(*), COALESCE(SUM(prompt_tokens),0), "
            "COALESCE(SUM(completion_tokens),0), COALESCE(SUM(cost),0) "
            "FROM calls " + where + " GROUP BY chat_key ORDER BY 5 DESC LIMIT ?"
        )
        args.append(max(1, int(limit or 10)))
        with _LOCK:
            conn = self._connect()
            try:
                rows = conn.execute(sql, args).fetchall()
            finally:
                conn.close()
        return [
            {
                "chat_key": row[0] or "",
                "calls": int(row[1] or 0),
                "prompt_tokens": int(row[2] or 0),
                "completion_tokens": int(row[3] or 0),
                "cost": float(row[4] or 0),
            }
            for row in rows
        ]

    def daily(self, days=14):
        self.ensure()
        start = time.mktime(
            (time.localtime().tm_year, time.localtime().tm_mon, time.localtime().tm_mday,
             0, 0, 0, 0, 0, -1)
        ) - max(1, int(days or 14)) * 86400
        with _LOCK:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT ts, prompt_tokens, completion_tokens, cost FROM calls WHERE ts>=?",
                    (start,),
                ).fetchall()
            finally:
                conn.close()
        buckets = {}
        for ts, prompt, completion, cost in rows:
            key = time.strftime("%Y-%m-%d", time.localtime(float(ts or 0)))
            item = buckets.setdefault(key, {
                "day": key, "calls": 0,
                "prompt_tokens": 0, "completion_tokens": 0, "cost": 0.0,
            })
            item["calls"] += 1
            item["prompt_tokens"] += int(prompt or 0)
            item["completion_tokens"] += int(completion or 0)
            item["cost"] += float(cost or 0)
        return sorted(buckets.values(), key=lambda row: row["day"])

    def prune(self, keep_days=400):
        cutoff = time.time() - max(30, int(keep_days or 400)) * 86400
        self.ensure()
        with _LOCK:
            conn = self._connect()
            try:
                conn.execute("DELETE FROM calls WHERE ts<?", (cutoff,))
                conn.execute(
                    "DELETE FROM calls WHERE id NOT IN "
                    "(SELECT id FROM calls ORDER BY id DESC LIMIT ?)",
                    (MAX_ROWS,),
                )
                conn.commit()
            finally:
                conn.close()


def day_start(now=None):
    now = time.time() if now is None else float(now)
    local = time.localtime(now)
    return time.mktime((
        local.tm_year, local.tm_mon, local.tm_mday, 0, 0, 0, 0, 0, -1,
    ))


def today_cost(book, *, now=None):
    start = day_start(now)
    return book.summary(since=start, until=(start + 86400))["cost"]


CSV_HEADER = "day,chat_key,model,calls,prompt_tokens,completion_tokens,cost,failed\n"


def csv_report(book, *, days=90, now=None):
    """按「天 + 会话 + 模型」聚合，导出 CSV 方便用 Excel 对账。

    不导出任何聊天内容，只有会话标识、模型名和数字。用 UTF-8 BOM 兼容
    Excel 直接双击打开中文群名。
    """
    days = max(1, min(365, int(days or 90)))
    start = day_start(now) - (days - 1) * 86400
    book.ensure()
    with _LOCK:
        conn = book._connect()
        try:
            rows = conn.execute(
                "SELECT ts, chat_key, model, prompt_tokens, completion_tokens, "
                "cost, ok FROM calls WHERE ts>=? ORDER BY ts ASC",
                (start,),
            ).fetchall()
        finally:
            conn.close()
    buckets = {}
    for ts, chat_key, model, prompt, completion, cost, ok in rows:
        day = time.strftime("%Y-%m-%d", time.localtime(float(ts or 0)))
        key = (day, str(chat_key or ""), str(model or ""))
        item = buckets.setdefault(key, {
            "calls": 0, "prompt_tokens": 0, "completion_tokens": 0,
            "cost": 0.0, "failed": 0,
        })
        item["calls"] += 1
        item["prompt_tokens"] += int(prompt or 0)
        item["completion_tokens"] += int(completion or 0)
        item["cost"] += float(cost or 0)
        if not ok:
            item["failed"] += 1

    def quote(value):
        text = str(value or "")
        if any(char in text for char in ',"\n'):
            return '"' + text.replace('"', '""') + '"'
        return text

    lines = ["\ufeff" + CSV_HEADER.rstrip("\n")]
    for (day, chat_key, model), item in sorted(buckets.items()):
        lines.append(",".join([
            quote(day), quote(chat_key), quote(model),
            str(item["calls"]), str(item["prompt_tokens"]),
            str(item["completion_tokens"]), f"{item['cost']:.6f}",
            str(item["failed"]),
        ]))
    return "\n".join(lines) + "\n"
