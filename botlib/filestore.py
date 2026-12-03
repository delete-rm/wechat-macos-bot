"""本地状态文件的统一写入：原子替换 + 0600 权限。

为什么不用裸 `open(..., "w")`：

  1. 进程被杀/磁盘满时会留下半截 JSON，下次启动整份数据读不出来；
  2. 默认 umask 常是 022，写出来是 644，同机其他用户能读到聊天摘要、
     群规、路径这类隐私内容。

这里的写法是：先写同目录临时文件（0600），fsync 后 os.replace 覆盖，
目录本身 0700。POSIX 和 Windows 都能用；Windows 上 chmod 只是弱化 ACL，
不保证完全等价，但不会报错。
"""

from __future__ import annotations

import json
import os
import tempfile


def ensure_dir(path):
    if path:
        try:
            os.makedirs(path, mode=0o700, exist_ok=True)
        except OSError:
            return False
    return True


def _chmod(path, mode):
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def write_text(path, text, mode=0o600):
    """原子写文本。成功返回 True；失败不抛异常，由调用方决定怎么记日志。"""
    directory = os.path.dirname(os.path.abspath(path))
    if not ensure_dir(directory):
        return False
    descriptor = None
    temp = ""
    try:
        descriptor, temp = tempfile.mkstemp(
            prefix=".tmp-", suffix=".part", dir=directory
        )
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            descriptor = None
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        _chmod(temp, mode)
        os.replace(temp, path)
        return True
    except OSError:
        if descriptor is not None:
            try:
                os.close(descriptor)
            except OSError:
                pass
        if temp:
            try:
                os.unlink(temp)
            except OSError:
                pass
        return False


def write_json(path, data, *, indent=2, mode=0o600):
    try:
        body = json.dumps(data, ensure_ascii=False, indent=indent)
    except (TypeError, ValueError):
        return False
    return write_text(path, body + "\n", mode=mode)


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return default
    return data


def insecure(path, want="file"):
    """检查文件/目录是否被同组或其他用户可读写。返回 True 表示有风险。"""
    try:
        info = os.stat(path)
    except OSError:
        return False
    if not hasattr(os, "getuid") or info.st_uid != os.getuid():
        return False
    if want == "dir":
        return bool(info.st_mode & 0o077)
    return bool(info.st_mode & 0o066)
