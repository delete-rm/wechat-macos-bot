"""分群组提示词：某个群/某个人单独的人设和额外规则。

为什么需要：一个号同时待在好几个群里，但群的氛围完全不同。
相亲群里它得收着，游戏群里可以贫嘴，工作群里一句话都不能乱说。
这些差异写进全局 persona，等于让所有群互相迁就，最后哪个群都不像。

存储：<state_dir>/group_prompts.json，key 和台账、session 用同一套
（群 = `group:xxx@chatroom`，私聊 = `user:wxid_xxx`），
不用再维护一份 id → 名字的映射，GUI 也直接拿会话列表来选。

字段只有两个，都留空就等于没配：
  persona  非空时**整段替换**全局人设，不是追加。
  extra    追加进 system 的一段要求，通常写"这个群的规矩"。

文件按 mtime 监听：GUI 保存后下一个请求就生效，不用重启 bot。
"""

from __future__ import annotations

import json
import os
import threading

# 单字段上限。人设写太长会挤掉历史，得不偿失。
MAX_FIELD = 2000


def normalize_key(raw):
    """把用户填的各种写法统一成会话 key。

    `123@chatroom` / `group:123@chatroom` → `group:123@chatroom`
    `wxid_abc` / `user:wxid_abc`         → `user:wxid_abc`
    """
    text = str(raw or "").strip()
    if not text:
        return ""
    if text.startswith("group:") or text.startswith("user:"):
        return text
    if text.endswith("@chatroom"):
        return "group:" + text
    return "user:" + text


def _clean(value):
    return str(value or "").strip()[:MAX_FIELD]


class PromptBook:
    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        self._mtime = None
        self._data = {}

    # ---------------------------------------------------------------- 读

    def _refresh(self):
        """文件变了就重新读，没变直接用缓存。

        GUI 保存后 bot 不用重启，靠的就是这里——每次取提示词都过一遍 mtime。
        """
        with self._lock:
            try:
                mtime = os.path.getmtime(self.path)
            except OSError:
                self._data = {}
                self._mtime = None
                return self._data
            if mtime == self._mtime:
                return self._data
            try:
                with open(self.path, encoding="utf-8") as handle:
                    raw = json.load(handle)
            except (OSError, ValueError):
                # 文件坏了不要连累聊天：当作没配，下次保存会覆盖。
                raw = {}
            if not isinstance(raw, dict):
                raw = {}
            cleaned = {}
            for key, item in raw.items():
                if not isinstance(item, dict):
                    continue
                entry = {
                    "persona": _clean(item.get("persona")),
                    "extra": _clean(item.get("extra")),
                }
                if entry["persona"] or entry["extra"]:
                    cleaned[normalize_key(key)] = entry
            self._data = cleaned
            self._mtime = mtime
            return self._data

    def get(self, chat_key):
        entry = self._refresh().get(normalize_key(chat_key))
        return dict(entry) if entry else {"persona": "", "extra": ""}

    def resolve(self, chat_key, default_persona):
        """返回 (这次要用的 persona, 追加规则)。没配就原样返回全局人设。"""
        entry = self.get(chat_key)
        persona = entry["persona"] or str(default_persona or "")
        return persona, entry["extra"]

    def items(self):
        return {key: dict(value) for key, value in self._refresh().items()}

    def count(self):
        return len(self._refresh())

    # ---------------------------------------------------------------- 写

    def save(self, chat_key, persona="", extra=""):
        key = normalize_key(chat_key)
        if not key:
            raise ValueError("会话 id 不能为空")
        # 超长直接报错，不静默截断。
        # 静默截断的代价是数据丢失：人设写到 2000 字符会被切在半句话上，
        # 而界面上看起来保存成功了，下次读出来就是残句。
        for label, value in (("人设", persona), ("追加规则", extra)):
            if len(str(value or "").strip()) > MAX_FIELD:
                raise ValueError(
                    f"{label}超过 {MAX_FIELD} 字符（当前 {len(str(value).strip())}），"
                    "请删减后再保存——截断会把句子切坏"
                )
        entry = {"persona": _clean(persona), "extra": _clean(extra)}
        with self._lock:
            data = self._read_file()
            if not entry["persona"] and not entry["extra"]:
                data.pop(key, None)
            else:
                data[key] = entry
            self._write_file(data)
        return self.get(key)

    def delete(self, chat_key):
        key = normalize_key(chat_key)
        with self._lock:
            data = self._read_file()
            existed = data.pop(key, None) is not None
            if existed:
                self._write_file(data)
        return existed

    def _read_file(self):
        """写之前先读磁盘现状，别覆盖掉别处刚写进去的内容。"""
        try:
            with open(self.path, encoding="utf-8") as handle:
                raw = json.load(handle)
        except (OSError, ValueError):
            return {}
        return raw if isinstance(raw, dict) else {}

    def _write_file(self, data):
        directory = os.path.dirname(self.path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        # 先写临时文件再 replace：中途崩了也不会留下半个 JSON。
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(tmp, self.path)
