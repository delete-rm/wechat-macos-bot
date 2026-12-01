"""控制台/日志编码。

Windows 的默认代码页是 cp936（GBK）。直接 `print` 一个 emoji 会抛
UnicodeEncodeError，bot 在回复路径里打日志时就可能把主流程带崩；而 GUI 的
日志面板按 UTF-8 读文件，cp936 写出来的中文到界面上就是一堆问号。

所以三个入口（bot.py / gui/server.py / wcferry_bridge.py）启动时都把标准流
切到 UTF-8。已经在 UTF-8 环境里时这一步是空操作，不留副作用。
"""

from __future__ import annotations

import sys


def utf8_stdio():
    """把 stdout/stderr 切到 UTF-8，失败就静默放过。

    重定向到文件时 `reconfigure` 依然有效，而且正是我们要的：GUI 用 UTF-8
    读日志，双方编码必须一致。个别环境（例如被嵌进别的宿主）不支持
    reconfigure，退回 `errors="replace"` 也比抛异常强。
    """
    for stream in (sys.stdout, sys.stderr):
        target = getattr(stream, "reconfigure", None)
        if target is None:
            continue
        try:
            target(encoding="utf-8", errors="replace")
        except (ValueError, OSError, AttributeError):
            try:
                target(errors="replace")
            except (ValueError, OSError, AttributeError):
                pass
