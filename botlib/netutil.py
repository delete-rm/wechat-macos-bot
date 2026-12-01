"""本机监听端口的跨平台细节。

POSIX 和 Windows 的 `SO_REUSEADDR` 语义完全不同：

  macOS/Linux  允许复用 TIME_WAIT 的地址，重启后不会因为端口没释放而失败。
  Windows      允许第二个进程绑定**同一个** 127.0.0.1:36060 并监听成功，
               两条连接被内核分给不同进程，谁也不报错。

后者在「想跑第二个实例」时看起来像能用，实际是消息随机落到某一个实例上，
排查起来非常费劲。Windows 上应该用 `SO_EXCLUSIVEADDRUSE`，端口被占就直接
报错——这才是用户能看懂的结果。
"""

from __future__ import annotations

import errno
import socket
import sys

IS_WINDOWS = sys.platform.startswith("win")


def reuse_address():
    """给 socketserver/http.server 用的 allow_reuse_address 值。"""
    return not IS_WINDOWS


class WindowsExclusiveBind:
    """把 Windows 的端口绑定改成独占。

    只设 `allow_reuse_address = False` 还不够：另一个进程只要自己开了
    SO_REUSEADDR,仍然能绑上来。SO_EXCLUSIVEADDRUSE 必须在 bind **之前**
    设置，而 socketserver 在 `__init__` 里就 bind 了，所以只能覆盖
    `server_bind`。POSIX 上保持原样，不影响 TIME_WAIT 复用。
    """

    def server_bind(self):
        if IS_WINDOWS:
            exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
            if exclusive is not None:
                try:
                    self.socket.setsockopt(socket.SOL_SOCKET, exclusive, 1)
                except OSError:
                    pass
        super().server_bind()


def bind_error(port, error):
    """把 bind 失败翻译成用户能照着做的提示。"""
    busy = (errno.EADDRINUSE, getattr(errno, "WSAEADDRINUSE", 10048), 10048)
    # errno 的数值随平台变：EADDRINUSE 在 macOS 是 48、Linux 是 98、
    # Windows 是 10048。测试和打包环境不一定在同一种系统上，所以不能只比数字，
    # 还要认错误文本，否则换平台就漏判。
    text = str(getattr(error, "strerror", "") or error).lower()
    in_use_text = "address already in use" in text or "only one usage" in text
    if isinstance(error, OSError) and (error.errno in busy or in_use_text):
        return (
            f"端口 {port} 已被占用：可能已经有一个实例在跑。"
            "先关掉旧进程（wxbot-gui.bat stop / 任务管理器），"
            "或用 WXBOT_PORT 换一个端口。"
        )
    return f"监听端口 {port} 失败：{error}"
