"""跨平台进程探活。

坑：`os.kill(pid, 0)` 只在 POSIX 上是「发 0 号信号、不做任何事」。
Windows 上 `os.kill` 只实现成 `TerminateProcess`，信号值 0 就是
「退出码 0 强杀」。用它探活会把被检查的进程直接杀掉——守护状态一刷新，
守护进程就没了，界面上还会显示成「正在运行」。

所以 Windows 走 OpenProcess + GetExitCodeProcess，POSIX 才用信号 0。
"""

from __future__ import annotations

import sys

IS_WINDOWS = sys.platform.startswith("win")


def pid_alive(pid):
    """进程是否还活着。传入任何非法值都返回 False。"""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if IS_WINDOWS:
        return _windows_alive(pid)
    import os

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        # 进程在，只是不归当前用户；这仍然算活着。
        return True
    except OSError:
        return False
    return True


def _windows_alive(pid):
    import ctypes
    from ctypes import wintypes

    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    STILL_ACTIVE = 259
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)

    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return False
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return False
        return code.value == STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)
