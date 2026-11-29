"""wxid → 显示名。微信 4.x 的入站事件里没有昵称。

实测（2026-11-27 14:57）：onebot 推过来的 `sender.nickname` 字段值就是
`wxid_xxx` 本身，不是名字。于是模型看到的是

    - wxid_sample1: 我是谁

它确实没法回答"你是谁"——不是它不想答，是它手上只有一个 20 位的内部 id。
人设里那句"你只有一串乱码"就是这么来的。

微信里唯一能白拿到「wxid + 真名」的地方是**引用消息**的 XML：

    <refermsg>
      <chatusr>wxid_sample2</chatusr>
      <displayname>阿明</displayname>
    </refermsg>

这是被引用者本人的 wxid 和他当时在群里的显示名，由微信自己写好，不需要解密
contact.db，也不需要猜。群里只要有人引用过一次，这个人的名字就学到了。

所以这里做的事很小：**从引用里捡名字，存下来，下次拼 prompt 时替换掉 wxid。**

不做的三件事：

  1. 不调 `getContactDirectory`。脚本里有这个导出，但 Go 侧从来没有 route 调它，
     而且它要解密 contact.db——为一个"称呼"付这个代价不值得。
  2. 不猜。推不出来就显示 wxid，绝不编一个"小明"。
  3. 不覆盖。人工在 GUI 里改过的名字优先，自动学到的不会盖掉它。

存储：`<state_dir>/names.json`，`{wxid: {"name": ..., "src": "quote|manual", "ts": ...}}`
"""

from __future__ import annotations

import json
import os
import re
import threading
import time

# <refermsg> 里被引用者的身份。<displayname> 之后可能还有 content 等字段，
# 这里只取到 </refermsg> 之前最近的 displayname。
_REFERMSG = re.compile(r"<refermsg>(.*?)</refermsg>", re.S)
_CHATUSR = re.compile(r"<chatusr>(.*?)</chatusr>", re.S)
_DISPLAYNAME = re.compile(r"<displayname>(.*?)</displayname>", re.S)

# wxid 的形状：wxid_ 开头，或纯数字的旧 id。
# 刻意不收"纯字母"：微信昵称可以是 Neo、rm 这种英文名，
# 把它们当 wxid 会让人名被静默丢掉。
_WXID_LIKE = re.compile(r"^(wxid_[A-Za-z0-9_-]{1,60}|\d{5,20})$")

MAX_NAME_CHARS = 24


def looks_like_wxid(text):
    """这个字符串是不是内部 id 而不是人名。

    用来判断"onebot 给的 nickname 到底是不是名字"：如果 nickname 就是
    user_id 本身，那它没有携带任何信息，等于没给。
    """
    value = str(text or "").strip()
    if not value:
        return True
    return bool(_WXID_LIKE.match(value)) and not re.search(r"[\u4e00-\u9fff]", value)


def _clean_name(text):
    """昵称清洗：去首尾空白、压掉换行、限制长度。

    微信昵称可以带 emoji 和空格，这些要留着；但换行会把 prompt 的行结构打乱，
    必须压成空格。
    """
    value = re.sub(r"\s+", " ", str(text or "")).strip()
    if not value or looks_like_wxid(value):
        return ""
    return value[:MAX_NAME_CHARS]


def from_quote_xml(raw):
    """从引用消息 XML 里取 (wxid, 显示名)。不是引用或没名字时返回 None。"""
    match = _REFERMSG.search(str(raw or ""))
    if not match:
        return None
    block = match.group(1)
    who = _CHATUSR.search(block)
    name = _DISPLAYNAME.search(block)
    if not who or not name:
        return None
    wxid = who.group(1).strip()
    cleaned = _clean_name(name.group(1))
    if not wxid or not cleaned:
        return None
    return wxid, cleaned


class NameBook:
    """wxid → 显示名。线程安全，写失败不影响聊天。"""

    def __init__(self, state_dir):
        self.path = os.path.join(state_dir, "names.json")
        self._lock = threading.Lock()
        self._cache = None
        self._mtime = None

    # ---------------------------------------------------------------- 读

    def _load(self):
        # GUI 是另一个进程，直接改 names.json。按 mtime 判过期，
        # 这样界面里改完称呼，bot 下一条消息就用上，不用重启。
        try:
            mtime = os.path.getmtime(self.path)
        except OSError:
            mtime = None
        if self._cache is not None and mtime == self._mtime:
            return self._cache
        try:
            with open(self.path, encoding="utf-8") as handle:
                raw = json.load(handle)
            data = raw if isinstance(raw, dict) else {}
        except (OSError, ValueError):
            data = {}
        self._cache = data
        self._mtime = mtime
        return data

    def get(self, wxid):
        entry = self._load().get(str(wxid or ""))
        return str(entry.get("name") or "") if isinstance(entry, dict) else ""

    def resolve(self, wxid, fallback=""):
        """拿显示名。没学到就返回 fallback（通常是 wxid），绝不编。"""
        return self.get(wxid) or str(fallback or wxid or "")

    def display(self, wxid, fallback=""):
        """拼 prompt 用：有真名就 `真名(wxid)`，没有就只有 wxid。

        带上 wxid 是有意的——微信里可能重名，模型需要能区分两个人；
        反过来只有 wxid 时模型完全不知道在跟谁说话，这才是之前的问题。
        """
        name = self.get(wxid)
        if not name:
            return str(fallback or wxid or "")
        return f"{name}({wxid})"

    # ---------------------------------------------------------------- 写

    def learn(self, wxid, name, source="quote"):
        """学一个名字。返回 True 表示真的写入了。

        人工改过的（src=manual）不会被自动学到的盖掉：GUI 里能改，
        下一次引用消息又改回去的话，那个修改就没意义了。
        """
        wxid = str(wxid or "").strip()
        cleaned = _clean_name(name)
        if not wxid or not cleaned:
            return False
        with self._lock:
            data = self._load()
            entry = data.get(wxid)
            if isinstance(entry, dict):
                if entry.get("src") == "manual" and source != "manual":
                    return False
                if entry.get("name") == cleaned:
                    return False
            data[wxid] = {"name": cleaned, "src": source, "ts": int(time.time())}
            self._save_locked()
            return True

    def set_manual(self, wxid, name):
        return self.learn(wxid, name, source="manual")

    def forget(self, wxid):
        with self._lock:
            data = self._load()
            if data.pop(str(wxid or ""), None) is None:
                return False
            self._save_locked()
            return True

    def _save_locked(self):
        try:
            directory = os.path.dirname(self.path)
            if directory:
                os.makedirs(directory, exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(self._cache or {}, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
            os.replace(tmp, self.path)
            try:
                self._mtime = os.path.getmtime(self.path)
            except OSError:
                self._mtime = None
        except OSError:
            # 存不下就只在内存里生效，绝不因为一个称呼打断回复。
            pass

    def stats(self):
        data = self._load()
        return [
            {"wxid": key, "name": value.get("name") or "",
             "src": value.get("src") or "", "ts": value.get("ts") or 0}
            for key, value in data.items()
            if isinstance(value, dict)
        ]

    def plain_map(self):
        """{wxid: name}，只含真名。给 hook 侧拼 `@真名` 用。"""
        data = self._load()
        out = {}
        for key, value in data.items():
            if not isinstance(value, dict):
                continue
            name = _clean_name(value.get("name"))
            if name:
                out[str(key)] = name
        return out


# 微信跑在 App Sandbox 里，hook 只能读自己容器内的文件。所以名字表要落到
# 补丁版容器的 app_data/at_names.json；这里和 script.js 的 AT_NAME_DIRS 对应。
HOST_NAME_DIRS = (
    "~/Library/Containers/com.tencent.xinWeChat.bH0432/Data/Documents/app_data",
    "~/Library/Containers/com.tencent.xinWeChat.bot/Data/Documents/app_data",
    "~/Library/Containers/com.tencent.xinWeChat/Data/Documents/app_data",
)

# 证书是 ad-hoc 的补丁版可以从任意 bundle id 生成（patch_wechat.sh 默认 .bot，
# 但用户也可能用 .bot2）。写死后缀会让「换一个名字打补丁」变成图片/@ 全失效，
# 而且不报错。这里动态列出所有补丁版容器，再按常见后缀排序。
def live_container_dirs():
    root = os.path.expanduser("~/Library/Containers")
    found = []
    try:
        names = os.listdir(root)
    except OSError:
        return []
    for name in names:
        if not name.startswith("com.tencent.xinWeChat."):
            continue
        base = os.path.join(root, name, "Data", "Documents", "app_data")
        if os.path.isdir(base):
            found.append(base)
    # .bot 是当前默认；其余按名字排，保证每次顺序稳定。
    found.sort(key=lambda path: (".bot" not in path, path))
    return found


def default_name_dirs():
    """要写名字表的目标目录：动态发现的补丁版容器 + 历史固定路径兜底。

    固定路径是给「容器还没建出来」的场景兜底的（首次部署、刚重签名），
    存在就写、不存在就跳过，so 不增加噪音。
    """
    dirs = live_container_dirs()
    for raw in HOST_NAME_DIRS:
        path = os.path.expanduser(raw)
        if os.path.isdir(path) and path not in dirs:
            dirs.append(path)
    return dirs


def sync_to_hooks(book, extra_dirs=(), include_default=True):
    """把 {wxid: 真名} 写进所有存在的微信容器，供 hook 拼 `@真名`。

    写失败不算错误：有的容器是原版微信的，没权限也正常，跳过即可。
    返回真正写成功的路径列表。
    """
    payload = book.plain_map()
    if not payload:
        return []
    dirs = default_name_dirs() if include_default else []
    dirs += [str(item) for item in extra_dirs if str(item or "").strip()]
    written = []
    blob = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    for raw in dirs:
        directory = os.path.expanduser(str(raw or "").strip())
        if not directory or not os.path.isdir(directory):
            continue
        # hook 侧不能 mkdir（Frida 的 File 只有读写）。图片落盘目录必须先由这里
        # 建好，否则 triggerDownload 会失败、图片理解静默失效。
        for sub in ("img_tmp", "cdn_dump"):
            try:
                os.makedirs(os.path.join(directory, sub), exist_ok=True)
            except OSError:
                pass
        path = os.path.join(directory, "at_names.json")
        try:
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as handle:
                handle.write(blob)
            os.replace(tmp, path)
            written.append(path)
        except OSError:
            continue
    return written


def prepare_hook_dirs(extra_dirs=()):
    """把 hook 要写的目录先建好（hook 自己没有 mkdir 能力）。

    两个用途：图片明文（img_tmp）和 CDN 密文（cdn_dump）都只能由微信进程
    写进自己的容器；目录不存在时 triggerDownload 会直接失败，而且日志里
    只留一行"目录不可写"，很容易被忽略。
    """
    dirs = default_name_dirs()
    dirs += [str(item) for item in extra_dirs if str(item or "").strip()]
    created = []
    for raw in dirs:
        directory = os.path.expanduser(str(raw or "").strip())
        if not directory or not os.path.isdir(directory):
            continue
        for sub in ("img_tmp", "cdn_dump"):
            path = os.path.join(directory, sub)
            try:
                os.makedirs(path, exist_ok=True)
                created.append(path)
            except OSError:
                pass
    return created
