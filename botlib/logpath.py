"""bot 日志文件位置。

写日志（bot.py）、日志面板（gui/server.py）、发送状态探针（gui/probe.py）
必须用同一条规则，否则界面会读到另一个文件，显示"没有日志"或者别人的日志。

优先级：

1. ``WXBOT_LOG``：显式指定，永远最高。
2. ``WXBOT_STATE_DIR``：隔离实例（界面测试、第二实例），日志跟着 state_dir 走，
   固定叫 ``bot.test.log``。
3. 默认实例：写 ``<root>/state/bot.log``。日志也是运行数据，不该和源码混放。
4. ``WXBOT_CONFIG``：换过配置的实例写 ``<root>/state/bot.test.log``。

日志目录不存在时顺手建出来；建不出来也不抛异常，交给写日志那边按 OSError
静默处理，不能让日志影响回复主流程。
"""

from __future__ import annotations

import os


def _same_path(left, right):
    try:
        return os.path.realpath(left) == os.path.realpath(right)
    except OSError:
        return os.path.abspath(left) == os.path.abspath(right)


def _ensure_parent(path):
    parent = os.path.dirname(os.path.abspath(path))
    if not parent or os.path.isdir(parent):
        return
    try:
        os.makedirs(parent, exist_ok=True)
    except OSError:
        pass


def log_path(root, config_path=None):
    override = os.environ.get("WXBOT_LOG")
    if override:
        _ensure_parent(override)
        return override

    state = os.environ.get("WXBOT_STATE_DIR")
    if state:
        path = os.path.join(state, "bot.test.log")
        _ensure_parent(path)
        return path

    name = "bot.log"
    override_cfg = config_path or os.environ.get("WXBOT_CONFIG") or ""
    if override_cfg:
        default_cfg = os.path.join(root, "bot_config.json")
        if not _same_path(override_cfg, default_cfg):
            name = "bot.test.log"
    path = os.path.join(root, "state", name)
    _ensure_parent(path)
    return path
