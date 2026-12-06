"""配置备份与回滚：改坏 bot_config.json 时能一键恢复。

为什么值得做：

  用户会手动编辑 JSON，一个逗号就能让 bot 起不来；而 GUI 保存时也会
  覆盖整份文件。没有版本历史时，唯一的修复方式是重填所有 key。

策略：

  - 每次保存前，把旧文件复制到 <state_dir>/backups/config-<时间>.json；
  - 最多保留 30 份，超出丢最老的；
  - 回滚前再备份一次当前文件，避免「回滚错了」不可挽回；
  - 只处理 bot_config.json，不碰聊天数据。
"""

from __future__ import annotations

import json
import os
import shutil
import time

MAX_BACKUPS = 30
# 目录名单独抽出来，tests/test_private_ignores.py 靠它确认 .gitignore 没漏。
DIR_NAME = "backups"


def _backup_dir(state_dir):
    path = os.path.join(str(state_dir or "."), DIR_NAME)
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path


def snapshot(config_path, state_dir, reason="save"):
    """保存前复制一份旧配置。文件不存在时什么都不做。"""
    if not os.path.isfile(config_path):
        return ""
    directory = _backup_dir(state_dir)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = os.path.join(directory, f"config-{stamp}-{reason}.json")
    try:
        shutil.copy2(config_path, target)
    except OSError:
        return ""
    _prune(directory)
    return target


def _prune(directory):
    try:
        files = sorted(
            (os.path.join(directory, name) for name in os.listdir(directory)
             if name.startswith("config-") and name.endswith(".json")),
            key=os.path.getmtime,
        )
    except OSError:
        return
    for path in files[:-MAX_BACKUPS]:
        try:
            os.unlink(path)
        except OSError:
            pass


def list_backups(state_dir):
    directory = _backup_dir(state_dir)
    rows = []
    try:
        names = os.listdir(directory)
    except OSError:
        return rows
    for name in names:
        if not name.startswith("config-") or not name.endswith(".json"):
            continue
        path = os.path.join(directory, name)
        try:
            stat = os.stat(path)
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
            keys = len(data) if isinstance(data, dict) else 0
        except (OSError, ValueError):
            continue
        rows.append({
            "name": name,
            "path": path,
            "size": stat.st_size,
            "mtime": stat.st_mtime,
            "label": time.strftime("%m-%d %H:%M:%S", time.localtime(stat.st_mtime)),
            "keys": keys,
        })
    rows.sort(key=lambda row: row["mtime"], reverse=True)
    return rows


def restore(config_path, state_dir, name):
    """把指定备份复制回配置路径。返回 (ok, detail)。"""
    if not name or os.path.basename(name) != name or not name.endswith(".json"):
        return False, "备份名不合法"
    source = os.path.join(_backup_dir(state_dir), name)
    if not os.path.isfile(source):
        return False, "备份不存在"
    try:
        with open(source, encoding="utf-8") as handle:
            data = json.load(handle)
        if not isinstance(data, dict):
            return False, "备份不是合法的配置对象"
    except (OSError, ValueError) as error:
        return False, f"备份损坏：{error}"
    # 回滚前先留一份当前状态，避免回滚本身不可逆。
    snapshot(config_path, state_dir, reason="before-restore")
    try:
        shutil.copy2(source, config_path)
    except OSError as error:
        return False, f"写入失败：{error}"
    return True, f"已恢复 {len(data)} 个配置项"

