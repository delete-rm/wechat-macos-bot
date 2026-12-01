"""守护进程：bot 挂了自动拉起，崩溃太频繁就停下来。

为什么需要它：bot 是常驻服务，但现实里会因为网关重启、微信更新、内存不足
而退出。没有守护时表现为「昨天还好好的，今早没回消息」，用户不会天天去看
进程列表。

策略（只在**异常退出**时重启）：
  * 正常退出（0 / SIGTERM）→ 不重启，尊重用户的 stop。
  * 异常退出 → 按退避重启：1s、2s、5s、15s、30s、60s、120s。
  * 连续 10 分钟内崩 5 次 → 熔断，停下来写清原因，
    避免「坏了→狂重启→写爆磁盘」这种次生灾难。

不碰微信本体：macOS 的补丁版和 Windows 的 wcferry 注入由各自链路管。
守护只负责 bot 这一层，越界操作比不操作更危险。
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

BACKOFF = (1, 2, 5, 15, 30, 60, 120)
WINDOW_SECONDS = 600
MAX_CRASHES = 5


def _sleep(seconds):
    """单独一层，测试里可整体替换，不必真的等两分钟。"""
    time.sleep(seconds)


def backoff_for(crash_count):
    """第 n 次崩溃后该等多久。纯函数，便于单测。"""
    if crash_count <= 0:
        return BACKOFF[0]
    return BACKOFF[min(crash_count - 1, len(BACKOFF) - 1)]


class Supervisor:
    def __init__(self, target, state_dir, log=print):
        self.target = list(target)
        self.state_dir = state_dir
        self.log = log
        self.crashes = []
        self.stopping = False
        self._child = None
        self.status_path = os.path.join(state_dir, "supervisor.json")
        # 退避倍率。测试线程里可以调小，不必真的等两分钟。
        self.backoff_scale = 1.0

    def _write_status(self, extra):
        payload = {
            "pid": os.getpid(),
            "child": self._child.pid if self._child else 0,
            "restarts": len(self.crashes),
            "updated": int(time.time()),
        }
        payload.update(extra)
        tmp = self.status_path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False)
            os.replace(tmp, self.status_path)
        except OSError:
            pass

    def _prune(self):
        now = time.time()
        self.crashes = [ts for ts in self.crashes if now - ts < WINDOW_SECONDS]

    def _spawn(self):
        self._child = subprocess.Popen(self.target, cwd=ROOT)
        self._write_status({"state": "running"})
        self.log("[守护] 已启动 PID %s" % self._child.pid)
        return self._child

    def run(self):
        for name in ("SIGTERM", "SIGINT"):
            handler = getattr(signal, name, None)
            if handler is not None:
                try:
                    signal.signal(handler, self._on_signal)
                except (ValueError, OSError):
                    pass
        while not self.stopping:
            child = self._spawn()
            code = child.wait()
            if self.stopping:
                self.log("[守护] 用户停止，不再拉起")
                self._write_status({"state": "stopped"})
                return 0
            if code == 0:
                self.log("[守护] bot 正常退出（0），不重启")
                self._write_status({"state": "exited", "code": 0})
                return 0
            self.crashes.append(time.time())
            self._prune()
            if len(self.crashes) >= MAX_CRASHES:
                self.log(
                    "[守护] %d 分钟内崩了 %d 次，熔断。检查日志后再手动 start。"
                    % (WINDOW_SECONDS // 60, len(self.crashes))
                )
                self._write_status({"state": "circuit-open", "code": code})
                return 1
            delay = backoff_for(len(self.crashes)) * self.backoff_scale
            self.log("[守护] bot 退出（%s），%ss 后重启" % (code, delay))
            self._write_status({"state": "backoff", "code": code, "delay": delay})
            deadline = time.time() + delay
            while time.time() < deadline and not self.stopping:
                _sleep(0.2)
        return 0

    def _on_signal(self, _signum, _frame):
        self.stopping = True
        child = self._child
        if child and child.poll() is None:
            try:
                child.terminate()
            except OSError:
                pass


def status(state_dir):
    """给 GUI / botctl 读的守护状态；守护进程已经不在时返回 None。"""
    from botlib import procutil

    path = os.path.join(state_dir, "supervisor.json")
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    # Windows 上不能拿 os.kill(pid, 0) 探活：那是 TerminateProcess，
    # 刷新一次状态就会把守护进程杀掉。
    if not procutil.pid_alive(data.get("pid")):
        return None
    return data


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    from botlib import console_io, instance

    console_io.utf8_stdio()
    cfg_path = os.environ.get("WXBOT_CONFIG") or os.path.join(ROOT, "bot_config.json")
    try:
        from botlib import config as config_mod

        cfg = config_mod.load(cfg_path)
    except (SystemExit, ValueError):
        cfg = {}
    directory = instance.state_dir(cfg)
    os.makedirs(directory, exist_ok=True)
    from botlib import pythonenv

    target = [pythonenv.interpreter(ROOT), os.path.join(ROOT, "bot.py")] + argv
    return Supervisor(target, directory).run()


if __name__ == "__main__":
    sys.exit(main())
