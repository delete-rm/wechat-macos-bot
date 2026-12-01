"""一次性微信提醒：持久化、重启去重、按本机时间触发。

和 night.py 的区别：
  night.py   每天同一时间、固定文案由模型生成、按日期去重。
  这里       任意一次未来时间、调用方给文案、按任务 id 去重。

为什么先落盘再发：进程恰好在"发出去"和"记下来"之间崩掉时，先记后发会丢一条，
先发后记会重发一条。提醒场景里重发比漏发更烦人，所以采用 **至少一次**：
发送前标记 claimed，成功后记 delivered；claimed 超过 10 分钟仍未完成的任务
不再自动重试，界面上会保留状态供人工处理。

状态存 <state_dir>/schedules.json，只有目标、时间、文案和结果，不复制聊天记录。
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from contextlib import contextmanager

# Windows 没有 fcntl。提醒文件是本机多进程共享的（bot / GUI / 控制进程），
# 锁不能省；用 msvcrt.locking 提供同样的排他语义。导入失败时只降级成线程锁，
# 至少不让整个 bot 起不来。
try:  # POSIX
    import fcntl
except ImportError:  # Windows
    fcntl = None
    try:
        import msvcrt
    except ImportError:
        msvcrt = None
else:
    msvcrt = None

MAX_TARGETS = 5
MAX_TEXT = 2000
MAX_PENDING = 200
MAX_HORIZON_DAYS = 365
STALE_CLAIM_SECONDS = 600

# 这些状态都表示 onebot 已经接下了这条消息。R3 直发通常没有回声，不能把
# accepted / accepted-timeout 当成失败重试，否则同一句提醒会被发两遍。
SUCCESS_TARGET_STATES = frozenset({
    "ok",
    "confirmed",
    "accepted",
    "accepted-timeout",
    "outbox-delivered",
})
# 只有“通道还没就绪”可以重试。参数错误、鉴权失败、网络错误都不能靠等待
# 自己恢复，继续重试只会制造重复或持续失败。
RETRYABLE_TARGET_STATES = frozenset({"not-ready"})


class ScheduleError(ValueError):
    pass


def parse_when(value, now=None):
    """解析 ISO 本地时间或 HH:MM。

    返回 (epoch, 归一化说明)。HH:MM 表示"下一个该时刻"，已经过了就顺延到明天，
    这样用户说"20:30 提醒我"时不用额外解释日期。
    """
    now = time.time() if now is None else float(now)
    text = str(value or "").strip()
    if not text:
        raise ScheduleError("缺少提醒时间")
    match = re.match(r"^(\d{1,2}):(\d{2})$", text)
    if match:
        hour, minute = int(match.group(1)), int(match.group(2))
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ScheduleError("时间应为 0-23:00-59")
        local = time.localtime(now)
        target = time.mktime((
            local.tm_year, local.tm_mon, local.tm_mday, hour, minute, 0, 0, 0, -1
        ))
        if target <= now:
            target += 86400
        return target, time.strftime("%Y-%m-%d %H:%M", time.localtime(target))
    # datetime.fromisoformat 在 3.9 可用；不接受只写日期，提醒必须有具体时刻。
    try:
        from datetime import datetime

        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as error:
        raise ScheduleError("时间格式应为 2026-12-02 20:30 或 20:30") from error
    if parsed.tzinfo is not None:
        epoch = parsed.timestamp()
    else:
        epoch = time.mktime(parsed.timetuple())
    if epoch <= now:
        raise ScheduleError("提醒时间必须晚于现在")
    if epoch > now + MAX_HORIZON_DAYS * 86400:
        raise ScheduleError(f"提醒时间不能超过 {MAX_HORIZON_DAYS} 天")
    return epoch, time.strftime("%Y-%m-%d %H:%M", time.localtime(epoch))


def _clean_target(value):
    target = str(value or "").strip()
    if target.startswith(("group:", "user:")):
        target = target.split(":", 1)[1].strip()
    if not target:
        raise ScheduleError("目标不能为空")
    if len(target) > 128 or any(ch.isspace() for ch in target):
        raise ScheduleError("目标格式无效")
    if not (target.endswith("@chatroom") or target.startswith("wxid_")):
        raise ScheduleError("目标应为 wxid_ 开头或 xxx@chatroom")
    return target


class ScheduleBook:
    def __init__(self, path, clock=None):
        self.path = path
        self._clock = clock or time.time
        self._lock = threading.Lock()

    @contextmanager
    def _file_lock(self, exclusive=True):
        """Cross-process transaction lock for the JSON file.

        A thread lock alone is not enough: bot.py, the GUI and the control
        process each build their own ``ScheduleBook`` around the same file.
        Without an OS lock the last writer silently discards concurrent
        additions and status changes.
        """
        directory = os.path.dirname(self.path)
        if directory:
            os.makedirs(directory, mode=0o700, exist_ok=True)
        descriptor = os.open(self.path + ".lock", os.O_RDWR | os.O_CREAT, 0o600)
        try:
            if fcntl is not None:
                fcntl.flock(
                    descriptor,
                    fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH,
                )
            elif msvcrt is not None:
                # msvcrt 没有共享锁：统一取排他锁，语义只会更严，不会丢写。
                # 锁一个字节就够，调用方本来就是整文件读改写。空文件先补一个
                # 字节：某些 Windows 版本对超出 EOF 的区间锁会直接报错。
                if os.fstat(descriptor).st_size == 0:
                    os.write(descriptor, b"\0")
                os.lseek(descriptor, 0, os.SEEK_SET)
                msvcrt.locking(descriptor, msvcrt.LK_LOCK, 1)
            yield
        finally:
            try:
                if fcntl is not None:
                    fcntl.flock(descriptor, fcntl.LOCK_UN)
                elif msvcrt is not None:
                    os.lseek(descriptor, 0, os.SEEK_SET)
                    msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
            finally:
                os.close(descriptor)

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as handle:
                data = json.load(handle)
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as error:
            raise ScheduleError(f"提醒文件损坏，拒绝覆盖：{error}") from error
        if not isinstance(data, dict):
            raise ScheduleError("提醒文件格式无效，拒绝覆盖")
        items = data.get("items", [])
        if items is None:
            items = []
        if not isinstance(items, list):
            raise ScheduleError("提醒文件 items 字段无效，拒绝覆盖")
        return {"items": items}

    def _save(self, items):
        directory = os.path.dirname(self.path)
        if directory:
            os.makedirs(directory, mode=0o700, exist_ok=True)
        tmp = f"{self.path}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump({"items": items}, handle, ensure_ascii=False, indent=1)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, self.path)
        finally:
            try:
                os.unlink(tmp)
            except FileNotFoundError:
                pass

    def add(self, targets, text, when, source="control"):
        body = str(text or "").strip()
        if not body:
            raise ScheduleError("提醒内容不能为空")
        if len(body) > MAX_TEXT:
            raise ScheduleError(f"提醒内容超过 {MAX_TEXT} 字")
        if isinstance(targets, str):
            targets = [targets]
        cleaned = []
        for item in targets or []:
            target = _clean_target(item)
            if target not in cleaned:
                cleaned.append(target)
        if not cleaned:
            raise ScheduleError("至少需要一个目标")
        if len(cleaned) > MAX_TARGETS:
            raise ScheduleError(f"一次最多发给 {MAX_TARGETS} 个目标")
        due, label = parse_when(when, now=self._clock())
        item = {
            "id": uuid.uuid4().hex[:16],
            "targets": cleaned,
            "text": body,
            "due": due,
            "due_label": label,
            "status": "pending",
            "created": int(self._clock()),
            "updated": int(self._clock()),
            "source": str(source or "control")[:24],
            "delivered": {},
            "error": "",
        }
        with self._lock, self._file_lock():
            data = self._load()
            items = list(data.get("items") or [])
            pending = [row for row in items if row.get("status") in ("pending", "claimed")]
            if len(pending) >= MAX_PENDING:
                raise ScheduleError(f"待发送提醒已达 {MAX_PENDING} 条，请先清理")
            items.append(item)
            self._save(items[-500:])
        return item

    def list(self, include_done=True):
        with self._lock, self._file_lock(exclusive=False):
            items = list(self._load().get("items") or [])
        if not include_done:
            items = [row for row in items if row.get("status") in ("pending", "claimed")]
        items.sort(key=lambda row: row.get("due") or 0)
        return items

    def cancel(self, task_id):
        wanted = str(task_id or "").strip()
        if not wanted:
            raise ScheduleError("缺少任务 id")
        with self._lock, self._file_lock():
            items = list(self._load().get("items") or [])
            hit = None
            for row in items:
                if row.get("id") == wanted and row.get("status") in ("pending", "claimed"):
                    row["status"] = "cancelled"
                    row["updated"] = int(self._clock())
                    hit = row
                    break
            if hit is None:
                return False
            self._save(items)
        return True

    def due(self):
        """到期且尚未被任何进程占用的任务。"""
        now = self._clock()
        with self._lock, self._file_lock():
            items = list(self._load().get("items") or [])
            rows = []
            changed = False
            for row in items:
                if row.get("status") == "claimed":
                    if now - float(row.get("claimed_at") or 0) > STALE_CLAIM_SECONDS:
                        row["status"] = "failed"
                        row["error"] = "发送中断：进程重启或超时未完成"
                        row["updated"] = int(now)
                        changed = True
                    continue
                if row.get("status") != "pending":
                    continue
                ready = max(float(row.get("due") or 0), float(row.get("next_attempt") or 0))
                if ready <= now:
                    rows.append(dict(row))
            if changed:
                self._save(items)
        return rows

    def claim(self, task_id):
        """原子地把 pending 改成 claimed；多实例也只有一个能拿到。"""
        with self._lock, self._file_lock():
            items = list(self._load().get("items") or [])
            for row in items:
                if row.get("id") != task_id or row.get("status") != "pending":
                    continue
                row["status"] = "claimed"
                row["claimed_at"] = int(self._clock())
                row["updated"] = int(self._clock())
                self._save(items)
                return dict(row)
        return None

    def mark(self, task_id, status, *, target="", error=""):
        with self._lock, self._file_lock():
            items = list(self._load().get("items") or [])
            for row in items:
                if row.get("id") != task_id:
                    continue
                if target:
                    delivered = dict(row.get("delivered") or {})
                    delivered[target] = {
                        "state": status,
                        "at": int(self._clock()),
                        "error": str(error or "")[:160],
                    }
                    row["delivered"] = delivered
                else:
                    row["status"] = status
                    row["error"] = str(error or "")[:160]
                row["updated"] = int(self._clock())
                self._save(items)
                return dict(row)
        return None

    def target_states(self, task_id):
        """返回某个提醒的各目标送达状态，供重试前判断哪些还没完成。"""
        with self._lock, self._file_lock(exclusive=False):
            items = list(self._load().get("items") or [])
            for row in items:
                if row.get("id") != task_id:
                    continue
                delivered = row.get("delivered") or {}
                return {
                    str(target): str((delivered.get(target) or {}).get("state") or "")
                    for target in row.get("targets") or []
                }
        return {}

    def unfinished_targets(self, task_id):
        """还要继续投递的目标。

        已经成功的目标不再返回，永久失败的目标也不返回：前者会重复发送，
        后者重试也没有意义。未尝试和 not-ready 的目标保留顺序返回。
        """
        with self._lock, self._file_lock(exclusive=False):
            items = list(self._load().get("items") or [])
            for row in items:
                if row.get("id") != task_id:
                    continue
                delivered = row.get("delivered") or {}
                result = []
                for target in row.get("targets") or []:
                    state = str((delivered.get(target) or {}).get("state") or "")
                    if not state or state in RETRYABLE_TARGET_STATES:
                        result.append(target)
                return result
        return []

    def completed_targets(self, task_id):
        """已经成功送达的目标数量，供任务收尾时判断是否全部完成。"""
        states = self.target_states(task_id)
        return sum(1 for state in states.values() if state in SUCCESS_TARGET_STATES)

    def finish(self, task_id, error="", status=""):
        if not status:
            status = "failed" if error else "sent"
            # 有过成功目标、也有永久失败目标时，整体是部分送达，不能标成 sent
            # 让界面误以为所有目标都收到了。目标表里仍保留逐项结果。
            if error:
                states = self.target_states(task_id)
                if any(state in SUCCESS_TARGET_STATES for state in states.values()):
                    status = "partial"
        return self.mark(task_id, status, error=error)

    def retry(self, task_id, delay=60, error=""):
        """not-ready：放回 pending，稍后再试，不覆盖用户填写的 due。"""
        with self._lock, self._file_lock():
            items = list(self._load().get("items") or [])
            for row in items:
                if row.get("id") != task_id:
                    continue
                row["status"] = "pending"
                row["next_attempt"] = int(self._clock() + max(5, int(delay)))
                row["attempts"] = int(row.get("attempts") or 0) + 1
                row["error"] = str(error or "")[:160]
                row["updated"] = int(self._clock())
                self._save(items)
                return dict(row)
        return None

    def pending_count(self):
        return len(self.list(include_done=False))
