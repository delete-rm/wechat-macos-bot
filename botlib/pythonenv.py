"""解释器选择：装了 .venv 就必须用它。

真实踩过的坑：`install.sh` 把 Pillow / frida 装进 `.venv`，而
`wxbot-gui.sh`、`wxbot.sh`、`botctl` 拉起子进程时用的是系统 `python3`。
用户照着文档装完、`doctor` 也过了，一启动却报 `No module named PIL`——
因为装的和跑的不是同一个解释器。

统一规则：仓库根目录有 `.venv` 就用它，没有才退回当前解释器。
"""

from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def venv_python(root=ROOT):
    """返回 .venv 里的解释器路径；不存在返回空串。"""
    if sys.platform.startswith("win"):
        candidate = os.path.join(root, ".venv", "Scripts", "python.exe")
    else:
        candidate = os.path.join(root, ".venv", "bin", "python")
    return candidate if os.path.exists(candidate) else ""


def interpreter(root=ROOT, windowless=False):
    """子进程该用哪个解释器。

    windowless 只在 Windows 有意义：GUI 自启时不弹黑框。
    """
    if windowless and sys.platform.startswith("win"):
        candidate = os.path.join(root, ".venv", "Scripts", "pythonw.exe")
        if os.path.exists(candidate):
            return candidate
    return venv_python(root) or sys.executable


def using_venv(root=ROOT):
    """当前进程是不是就跑在 .venv 里。"""
    target = venv_python(root)
    if not target:
        return False
    try:
        return os.path.samefile(target, sys.executable)
    except (OSError, ValueError):
        return os.path.realpath(target) == os.path.realpath(sys.executable)
