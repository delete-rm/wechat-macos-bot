"""按会话绑定音色：同一个 bot 在不同群/不同人那里用不同声音。

为什么需要：人设已经能按会话分（botlib/prompts.py），声音却不能，等于
"在相亲群收着说话、在游戏群贫嘴"这两件事只有一半成立——换个群还是同一个人
的嗓音，听起来就很假。

存储：<state_dir>/voice_profiles.json
    {"group:123@chatroom": {"voice_id": "clone_abc", "name": "低沉男声"}}

key 和台账、session、分群人设完全一致，GUI 直接拿会话列表来选，不用手抄
19 位群 id。文件按 mtime 监听，改完下一个请求就生效，不用重启 bot。

没有绑定就用全局 tts_voice；绑了但音色被删了，voiceout 会报错并退回文字，
不会静默换成别人的声音——发错声音比不发更难解释。
"""

from __future__ import annotations

import json
import os
import threading

from . import prompts as prompts_mod

MAX_ENTRIES = 500


def normalize_key(raw):
    return prompts_mod.normalize_key(raw)


class VoiceBook:
    def __init__(self, path):
        self.path = path
        # 可重入：save/remove 会在持锁状态下调 _refresh()，普通 Lock 会自锁。
        self._lock = threading.RLock()
        self._mtime = None
        self._data = {}

    def _refresh(self):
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
                raw = {}
            data = {}
            if isinstance(raw, dict):
                for key, value in raw.items():
                    if not isinstance(value, dict):
                        continue
                    voice_id = str(value.get("voice_id") or "").strip()
                    cast = value.get("cast")
                    has_cast = isinstance(cast, list) and bool(cast)
                    if not voice_id and not has_cast:
                        continue
                    data[str(key)] = {
                        "voice_id": voice_id,
                        "name": str(value.get("name") or "").strip(),
                        "cast": cast if has_cast else [],
                    }
            self._data = data
            self._mtime = mtime
            return self._data

    def items(self):
        return dict(self._refresh())

    def get(self, chat_key):
        key = normalize_key(chat_key)
        if not key:
            return None
        return self._refresh().get(key)

    def voice_for(self, chat_key, default=""):
        """返回这个会话该用的 voice_id：绑了用绑的，没绑用全局默认。"""
        entry = self.get(chat_key)
        if entry and entry.get("voice_id"):
            return entry["voice_id"]
        return default

    def cast_for(self, chat_key):
        """这个会话配置的"多音色阵容"。空列表 = 单音色。"""
        entry = self.get(chat_key) or {}
        cast = entry.get("cast") or []
        if not isinstance(cast, list):
            return []
        out = []
        for item in cast:
            if not isinstance(item, dict):
                continue
            voice_id = str(item.get("voice_id") or "").strip()
            if voice_id:
                out.append({"voice_id": voice_id, "name": str(item.get("name") or "")})
        return out

    def set_cast(self, chat_key, cast):
        """设置多音色阵容。cast 是 [{voice_id, name}]，空列表等于关掉。"""
        key = normalize_key(chat_key)
        if not key:
            raise ValueError("先选一个群或私聊")
        cleaned = []
        for item in cast or []:
            if not isinstance(item, dict):
                continue
            voice_id = str(item.get("voice_id") or "").strip()
            if not voice_id:
                continue
            cleaned.append({"voice_id": voice_id, "name": str(item.get("name") or "").strip()})
            if len(cleaned) >= 5:
                break
        with self._lock:
            data = dict(self._refresh())
            entry = dict(data.get(key) or {})
            if cleaned:
                entry["cast"] = cleaned
                # 阵容的第一位同时作为这个会话的默认音色。
                if not entry.get("voice_id"):
                    entry["voice_id"] = cleaned[0]["voice_id"]
                    entry["name"] = cleaned[0]["name"]
            else:
                entry.pop("cast", None)
            if not entry.get("voice_id"):
                raise ValueError("阵容至少要有一个人")
            data[key] = entry
            self._write(data)
            return entry

    def save(self, chat_key, voice_id, name=""):
        key = normalize_key(chat_key)
        if not key:
            raise ValueError("先选一个群或私聊")
        voice_id = str(voice_id or "").strip()
        if not voice_id:
            raise ValueError("voice_id 不能为空")
        with self._lock:
            data = dict(self._refresh())
            if key not in data and len(data) >= MAX_ENTRIES:
                raise ValueError("最多绑定 %d 个会话" % MAX_ENTRIES)
            data[key] = {"voice_id": voice_id, "name": str(name or "").strip()}
            self._write(data)
            return data[key]

    def remove(self, chat_key):
        key = normalize_key(chat_key)
        with self._lock:
            data = dict(self._refresh())
            existed = data.pop(key, None) is not None
            if existed:
                self._write(data)
            return existed

    def _write(self, data):
        directory = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(directory, mode=0o700, exist_ok=True)
        tmp = "%s.%d.tmp" % (self.path, os.getpid())
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2, sort_keys=True)
        os.replace(tmp, self.path)
        # 写完立刻刷新自己的缓存，避免同进程读到旧 mtime 的旧数据。
        try:
            self._mtime = os.path.getmtime(self.path)
        except OSError:
            self._mtime = None
        self._data = data
