"""从微信本地通讯录（contact.db）导入真实名字。

为什么需要它：入站事件里 `sender.nickname` 就是 wxid 本身，引用消息能学到
名字，但只能学到"被引用过的那个人"。一个新群、一群没被引用过的人，在提示词
里就全是 `wxid_xxx`，模型答不出"我是谁"。

而微信本地本来就有完整的通讯录和**每个群的成员表**（含群昵称），只是要解密
SQLCipher。这部分能力已经写在 `onebot_release/onebot/script.js` 的
`getContactDirectory()` 里了：Hook CommonCrypto 抓 AES key，逐页解密
contact.db + WAL，再用 Frida 自带 SqliteDatabase 查表。缺的只是"谁来调它"。

Go 侧没有给它开路由，本机也没有 Go 工具链；所以这里走另一条路——脚本自己
在微信进程里调用它，把结果写成 JSON 落进容器（和 cdn_dump 同一个思路），
Python 这边读文件即可。见 `request_export()` 与 `load_export()`。

文件格式（由 script.js 的 contactAutoExport 写）：

    {"ok": true, "at": 1795…, "users": {...}, "groups": {...}}

注意只取名字，**不落任何密钥**：contact.db 的 AES key 在脚本内部用完即弃，
不写盘也不进日志。
"""

from __future__ import annotations

import json
import os
import time

# 补丁版容器名不固定（bH0432 / bot / 以后可能还有别的），所以按目录扫，
# 不写死后缀。原版 com.tencent.xinWeChat 不参与：脚本跑不到那边，
# 也不该往用户正式微信容器里写文件。
_CONTAINER_PREFIX = "com.tencent.xinWeChat."
_EXPORT_NAME = "contacts_export.json"
_MAX_AGE_SECONDS = 6 * 3600


def patch_app_data_dirs():
    """所有补丁版微信的 app_data 目录（不含原版）。

    只看真实存在的目录；顺序按 mtime 新的在前，这样刚启动的那个补丁版优先。
    """
    root = os.path.expanduser("~/Library/Containers")
    found = []
    try:
        names = os.listdir(root)
    except OSError:
        return []
    for name in names:
        if not name.startswith(_CONTAINER_PREFIX):
            continue
        # 扩展组件（WeChatFileProviderExtension / WeChatMacShare）不是主程序。
        base = os.path.join(root, name, "Data", "Documents", "app_data")
        if os.path.isdir(base):
            try:
                found.append((os.path.getmtime(base), base))
            except OSError:
                continue
    found.sort(reverse=True)
    return [path for _mtime, path in found]


def export_paths(extra_dirs=()):
    """所有可能存在导出文件的路径。

    macOS：脚本把文件写进微信容器的 app_data。
    Windows：没有容器，wcferry 桥直接把通讯录写到 bot 的 state_dir，所以
    调用方要把 state_dir 作为 extra_dirs 传进来。
    """
    paths = [os.path.join(base, _EXPORT_NAME) for base in patch_app_data_dirs()]
    for raw in extra_dirs or ():
        directory = os.path.expanduser(str(raw or "").strip())
        if directory:
            path = os.path.join(directory, _EXPORT_NAME)
            if path not in paths:
                paths.append(path)
    return paths


def load_export(max_age=_MAX_AGE_SECONDS, extra_dirs=()):
    """读脚本导出的通讯录。返回 (数据, 说明)。数据为 None 表示还没有。"""
    candidates = []
    for path in export_paths(extra_dirs):
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            continue
        if max_age and time.time() - mtime > max_age:
            continue
        candidates.append((mtime, path))
    return _pick_export(candidates)


def _pick_export(candidates):
    """从 [(mtime, path)] 里挑最新的一份能解析的。坏文件跳过，不报错。"""
    best = None
    for mtime, path in sorted(candidates, key=lambda item: item[0], reverse=True):
        try:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or not data.get("ok"):
            continue
        best = (data, path)
        break
    if best is None:
        return None, "还没有通讯录导出（微信需登录并运行脚本）"
    return best[0], best[1]


def _clean(value, wxid=""):
    text = " ".join(str(value or "").split())
    if not text or text == wxid:
        return ""
    # 微信里没设置过名字的账号，nick_name 可能是 wxid 或空串。
    if text.startswith("wxid_"):
        return ""
    return text[:24]


def split_entries(data):
    """把导出的 users/groups 拆成可直接写进 NameBook 的 {wxid: 名字}。

    群成员用的是**群昵称**优先、通讯录昵称兜底：同一个人在 A 群叫「安.」、
    在 B 群可能叫「安安」，群聊场景应该用群里的那个。一个人只保留一个名字，
    这里按"先见到的群昵称"取胜，同一个人出现在多个群时不会互相覆盖成空。
    """
    users = {}
    for wxid, entry in (data.get("users") or {}).items():
        if not isinstance(entry, dict):
            continue
        name = (_clean(entry.get("remark"), wxid)
                or _clean(entry.get("nickname"), wxid)
                or _clean(entry.get("alias"), wxid))
        if name:
            users[str(wxid)] = name

    members = {}
    groups = data.get("groups") or {}
    for _gid, group in groups.items():
        if not isinstance(group, dict):
            continue
        for wxid, entry in (group.get("members") or {}).items():
            if not isinstance(entry, dict):
                continue
            name = _clean(entry.get("display") or entry.get("nickname"), wxid)
            if name and str(wxid) not in members:
                members[str(wxid)] = name
        # 群名本身也记一下：分群组提示词时要能看懂「4969…@chatroom」是谁。
        gid = str(_gid)
        gname = _clean(group.get("display") or group.get("remark") or group.get("nickname"), gid)
        if gid.endswith("@chatroom") and gname:
            members.setdefault(gid, gname)

    # 群昵称优先（更贴近群里的称呼），通讯录补齐其余人。
    merged = dict(users)
    merged.update(members)
    return merged


def import_into(book, data=None):
    """把通讯录写进 NameBook。返回 (新增数, 总数, 来源说明)。

    不覆盖人工改过的名字：NameBook.learn 内部已经保证了 manual 优先。
    """
    if data is None:
        data, _source = load_export()
    if not data:
        return 0, 0, "没有可导入的通讯录"
    entries = split_entries(data)
    added = 0
    for wxid, name in entries.items():
        if book.learn(wxid, name, source="contact"):
            added += 1
    return added, len(entries), "通讯录"


def _hint_paths():
    return [os.path.join(base, "contacts_hint.json") for base in patch_app_data_dirs()]


def request_export(db_storage_dirs, timeout=25.0, poll=0.6):
    """写一个 request 文件，请脚本导出一份新通讯录，并等它落盘。

    为什么用文件而不是 RPC：onebot 独占 Gadget 会话（再 attach 会把它踢掉），
    而且 Go 侧没有暴露 getContactDirectory 的路由。文件是两边唯一的安全交汇点
    （和 cdn_dump / at_names.json 一致）。

    返回 (数据, 说明)。超时/没登录都返回 (None, 原因)，不抛异常。
    """
    dirs = [str(item).strip() for item in (db_storage_dirs or []) if str(item).strip()]
    if not dirs:
        return None, "没有可读的 db_storage 目录（先配置 wechat_files_dir）"
    request = int(time.time() * 1000)
    payload = json.dumps({"request": request, "db_storage": dirs, "ts": time.time()},
                         ensure_ascii=False)
    written = []
    for hint in _hint_paths():
        directory = os.path.dirname(hint)
        if not os.path.isdir(directory):
            continue
        # contactWriteTempDb 要往 <容器>/Documents/tmp 写临时明文库；Frida 不会 mkdir，
        # 这个目录不存在时解密会 fail_decrypt，看起来像"key 抓不到"。
        try:
            os.makedirs(os.path.join(os.path.dirname(directory), "tmp"), exist_ok=True)
        except OSError:
            pass
        try:
            tmp = hint + ".tmp"
            with open(tmp, "w", encoding="utf-8") as handle:
                handle.write(payload)
            os.replace(tmp, hint)
            written.append(directory)
        except OSError:
            continue
    if not written:
        return None, "补丁版微信容器不存在，脚本没法落盘"

    deadline = time.time() + max(1.0, float(timeout))
    while time.time() < deadline:
        data, source = load_export()
        if data and float(data.get("at") or 0) / 1000.0 >= request / 1000.0 - 1:
            return data, source
        time.sleep(max(0.1, poll))
    return None, "等待通讯录导出超时（微信未登录，或脚本还没抓到 DB key）"
