"""GUI side of the shared DSH background-task queue.

The GUI only enqueues and inspects rows. Execution belongs to
``dsh-onebot-control/tasks.js`` so a browser request cannot start an agent.
Both processes use the same ``tasks.json``, ``tasks.lock`` and ``artifacts/``
layout under ``<state_dir>/.wechatbot-tasks``.
"""

from __future__ import annotations

import json
import os
import secrets
import time

MAX_TITLE = 80
MAX_INSTRUCTIONS = 24_000
MAX_TASKS = 500
MAX_LIST = 100
MAX_ARTIFACTS = 200
LOCK_WAIT_SECONDS = 4.0
LOCK_STALE_SECONDS = 15.0
ACTIVE_STATES = {"queued", "starting", "running", "waiting_input"}
FINAL_STATES = {"completed", "failed", "cancelled", "timed_out", "unknown", "not_started"}


class TaskError(ValueError):
    pass


class TaskNotFound(TaskError):
    pass


def _clean_line(value, label, limit):
    text = value.strip() if isinstance(value, str) else ""
    if not text:
        raise TaskError(f"{label}不能为空")
    if "\r" in text or "\n" in text:
        raise TaskError(f"{label}不能包含换行")
    if len(text) > limit:
        raise TaskError(f"{label}超过 {limit} 字上限")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        raise TaskError(f"{label}包含控制字符")
    return text


def _clean_multiline(value, label, limit):
    text = value.strip() if isinstance(value, str) else ""
    if not text:
        raise TaskError(f"{label}不能为空")
    if len(text) > limit:
        raise TaskError(f"{label}超过 {limit} 字上限")
    if any((ord(ch) < 32 and ch not in "\r\n\t") or ord(ch) == 127 for ch in text):
        raise TaskError(f"{label}包含不允许的控制字符")
    return text


def _validate_id(value):
    task_id = str(value or "").strip().lstrip("#")
    if len(task_id) != 8 or any(ch not in "0123456789abcdef" for ch in task_id):
        raise TaskError("任务编号无效")
    return task_id


def task_root(state):
    root = state if os.path.isabs(state) else os.path.abspath(state)
    return os.path.join(os.path.abspath(root), ".wechatbot-tasks")


def _ensure_store(root):
    os.makedirs(root, mode=0o700, exist_ok=True)
    if os.path.islink(root) or not os.path.isdir(root):
        raise TaskError("任务目录必须是普通目录")


class _Lock:
    def __init__(self, root):
        self.path = os.path.join(root, "tasks.lock")

    def __enter__(self):
        deadline = time.monotonic() + LOCK_WAIT_SECONDS
        while True:
            try:
                fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                try:
                    os.write(fd, json.dumps({"pid": os.getpid(), "at": int(time.time() * 1000)}).encode())
                finally:
                    os.close(fd)
                return self
            except FileExistsError:
                try:
                    age = time.time() - os.stat(self.path).st_mtime
                    if age > LOCK_STALE_SECONDS:
                        os.unlink(self.path)
                        continue
                except FileNotFoundError:
                    continue
                except OSError:
                    pass
                if time.monotonic() >= deadline:
                    raise TaskError("任务队列正被另一个进程使用，请稍后重试")
                time.sleep(0.04)

    def __exit__(self, exc_type, exc, tb):
        try:
            os.unlink(self.path)
        except OSError:
            pass
        return False


def _read_rows(root):
    path = os.path.join(root, "tasks.json")
    try:
        with open(path, encoding="utf-8") as handle:
            parsed = json.load(handle)
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as error:
        raise TaskError(f"任务队列读取失败：{error}")
    rows = parsed if isinstance(parsed, list) else parsed.get("items") if isinstance(parsed, dict) else None
    if not isinstance(rows, list):
        raise TaskError("任务队列格式无效")
    return [
        row for row in rows
        if isinstance(row, dict) and isinstance(row.get("id"), str)
        and len(row["id"]) == 8 and all(ch in "0123456789abcdef" for ch in row["id"])
    ]


def _write_rows(root, rows):
    path = os.path.join(root, "tasks.json")
    tmp = os.path.join(root, f"tasks.json.{os.getpid()}.{secrets.token_hex(8)}.tmp")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump({"version": 1, "items": rows[-MAX_TASKS:]}, handle, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass


def _mutate(root, change):
    _ensure_store(root)
    with _Lock(root):
        rows = _read_rows(root)
        result = change(rows)
        _write_rows(root, rows)
        return result


def _new_id(rows):
    used = {row.get("id") for row in rows}
    for _ in range(20):
        task_id = secrets.token_hex(4)
        if task_id not in used:
            return task_id
    raise TaskError("无法生成任务编号")


def _public(row, detail=False):
    item = {
        "id": row.get("id") or "",
        "title": str(row.get("title") or "")[:MAX_TITLE],
        "state": str(row.get("state") or "queued"),
        "ownerKind": str((row.get("owner") or {}).get("kind") or ""),
        "createdAt": int(row.get("createdAt") or 0),
        "updatedAt": int(row.get("updatedAt") or 0),
        "startedAt": int(row.get("startedAt") or 0),
        "finishedAt": int(row.get("finishedAt") or 0),
        "result": str(row.get("result") or "")[:4000],
        "error": str(row.get("error") or "")[:1600],
        "cancelRequested": row.get("cancelRequested") is True,
        "artifactCount": len(row.get("artifacts") or []),
        "logCount": len(row.get("logs") or []),
    }
    if not detail:
        return item
    item["instructions"] = str(row.get("instructions") or "")
    item["logs"] = list(row.get("logs") or [])[-80:]
    item["artifacts"] = [
        {"name": str(entry.get("name") or ""), "bytes": int(entry.get("bytes") or 0)}
        for entry in (row.get("artifacts") or [])[:MAX_ARTIFACTS]
        if isinstance(entry, dict)
    ]
    return item


def _artifact_files(root, task_id):
    directory = os.path.join(root, "artifacts", task_id)
    if os.path.islink(directory) or not os.path.isdir(directory):
        return []
    items = []

    def walk(current, prefix, depth):
        if depth > 8 or len(items) >= MAX_ARTIFACTS:
            return
        try:
            with os.scandir(current) as scan:
                entries = sorted(scan, key=lambda entry: entry.name)
        except OSError:
            return
        for entry in entries:
            if len(items) >= MAX_ARTIFACTS:
                return
            try:
                if entry.is_symlink():
                    continue
                relative = f"{prefix}/{entry.name}" if prefix else entry.name
                if entry.is_dir(follow_symlinks=False):
                    walk(entry.path, relative, depth + 1)
                elif entry.is_file(follow_symlinks=False):
                    stat = entry.stat(follow_symlinks=False)
                    if stat.st_nlink == 1:
                        items.append({"name": relative, "bytes": stat.st_size})
            except OSError:
                continue

    walk(directory, "", 0)
    return items


def list_tasks(state, include_all=True):
    root = task_root(state)
    rows = _read_rows(root) if os.path.isdir(root) else []
    if not include_all:
        rows = [row for row in rows if row.get("state") in ACTIVE_STATES]
    rows.sort(key=lambda row: int(row.get("createdAt") or 0), reverse=True)
    return [_public(row) for row in rows[:MAX_LIST]]


def detail(state, task_id):
    root = task_root(state)
    wanted = _validate_id(task_id)
    rows = _read_rows(root) if os.path.isdir(root) else []
    row = next((item for item in rows if item.get("id") == wanted), None)
    if row is None:
        raise TaskNotFound("找不到这项任务")
    # Read endpoints must stay side-effect free.  Overlay the current artifact
    # listing onto the response without mutating tasks.json; the executor owns
    # persistence so a GET can never take the queue lock or race a worker.
    files = _artifact_files(root, wanted)
    visible = dict(row)
    visible["artifacts"] = files
    return _public(visible, detail=True)


def _update_artifacts(rows, task_id, files):
    row = next((item for item in rows if item.get("id") == task_id), None)
    if row is not None:
        row["artifacts"] = files
    return row


def dispatch(state, title, instructions, owner_kind="gui", owner_session="gui"):
    if owner_kind != "gui" or owner_session != "gui":
        raise TaskError("GUI 只能以本地面板身份派发任务")
    clean_title = _clean_line(title, "标题", MAX_TITLE)
    clean_instructions = _clean_multiline(instructions, "任务要求", MAX_INSTRUCTIONS)
    root = task_root(state)

    def change(rows):
        now = int(time.time() * 1000)
        row = {
            "id": _new_id(rows),
            "title": clean_title,
            "instructions": clean_instructions,
            "state": "queued",
            "owner": {"kind": "gui", "sessionId": "gui"},
            "createdAt": now,
            "updatedAt": now,
            "startedAt": 0,
            "finishedAt": 0,
            "sessionId": "",
            "requestId": "",
            "afterSeq": -1,
            "result": "",
            "error": "",
            "logs": [],
            "artifacts": [],
            "cancelRequested": False,
            "notifiedAt": 0,
            "runnerPid": 0,
            "leaseUntil": 0,
        }
        rows.append(row)
        return dict(row)

    return _public(_mutate(root, change))


def cancel(state, task_id):
    root = task_root(state)
    wanted = _validate_id(task_id)

    def change(rows):
        row = next((item for item in rows if item.get("id") == wanted), None)
        if row is None:
            raise TaskNotFound("找不到这项任务")
        if row.get("state") in FINAL_STATES:
            raise TaskError("这项任务已经结束")
        row["cancelRequested"] = True
        row["updatedAt"] = int(time.time() * 1000)
        if row.get("state") == "queued":
            row["state"] = "cancelled"
            row["finishedAt"] = row["updatedAt"]
            row["error"] = "已取消"
        return dict(row)

    return _public(_mutate(root, change))


def summary(state):
    root = task_root(state)
    rows = _read_rows(root) if os.path.isdir(root) else []
    active = sum(1 for row in rows if row.get("state") in ACTIVE_STATES)
    rows.sort(key=lambda row: int(row.get("createdAt") or 0), reverse=True)
    return {
        "ok": True,
        "items": [_public(row) for row in rows[:MAX_LIST]],
        "active": active,
        "total": len(rows),
        "root": root,
    }
