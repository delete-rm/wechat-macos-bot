"""`file://` URI 与本地路径的互转。

OneBot 实现的图片段给的是 `file://` + 绝对路径，收发两侧都要解析，而且
Windows 和 macOS 的形态不一样：

    macOS    file:///Users/me/a.png   → /Users/me/a.png
    Windows  file:///C:/Users/a.png   → C:/Users/a.png
    UNC      file://server/share/a    → \\\\server\\share\\a

只砍掉 `file://` 的旧写法在 Windows 上会剩下 `/C:/...`，`os.path.exists`
永远为假——表现出来就是"图片理解在 Windows 上从来没生效"。
"""

from __future__ import annotations

import os
import re
import urllib.parse

PREFIX = "file://"
_DRIVE = re.compile(r"^[A-Za-z]:")


def file_uri_to_path(uri, sep=None):
    """`file://` URI → 本地路径。不是 file:// 开头时原样返回。"""
    text = str(uri or "")
    if not text.startswith(PREFIX):
        return text
    sep = os.sep if sep is None else sep
    rest = urllib.parse.unquote(text[len(PREFIX):])
    if not rest.startswith("/"):
        # `file://C:\x`：已经是盘符开头的本地路径，或 UNC 主机名
        if _DRIVE.match(rest) or sep == "/":
            return rest.replace("/", sep)
        return "\\\\" + rest.replace("/", "\\")
    # 盘符：/C:/x → C:/x
    if len(rest) >= 3 and rest[2] == ":" and rest[1].isalpha():
        rest = rest[1:]
    return rest.replace("/", sep)


def path_to_file_uri(path):
    """本地路径 → `file://` URI（给 OneBot 的 image/file 段用）。"""
    text = str(path or "").replace("\\", "/")
    if not text:
        return ""
    if text.startswith("/"):
        return PREFIX + urllib.parse.quote(text, safe="/:")
    return PREFIX + "/" + urllib.parse.quote(text, safe="/:")
