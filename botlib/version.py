"""版本号的唯一来源。

桥的健康接口、GUI 状态页、`botctl version`、打包产物都读这里。
以前三处各写各的（桥 0.5.0、插件 0.4.3、GUI 1.0），发版时永远对不上。
"""

from __future__ import annotations

import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VERSION_FILE = os.path.join(ROOT, "VERSION")


def read():
    try:
        with open(VERSION_FILE, encoding="utf-8") as handle:
            text = handle.read().strip()
    except OSError:
        return "0.0.0"
    return text or "0.0.0"


def __str__():
    return read()
