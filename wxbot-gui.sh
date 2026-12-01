#!/bin/bash
# 微信机器人管理界面：./wxbot-gui.sh [start|stop|restart|status|open]
set -uo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
PORT="${WXBOT_GUI_PORT:-36061}"
LOG="/tmp/wxbot-gui.log"
# PID 文件必须带仓库路径的哈希：只按端口命名时，同机两份副本会共用一个
# pidfile，在其中一份里 stop 会把另一份的界面杀掉。
ROOT_HASH="$(printf '%s' "$ROOT" | cksum | awk '{print $1}')"
PIDFILE="/tmp/wxbot-gui-${PORT}-${ROOT_HASH}.pid"
URL="http://127.0.0.1:${PORT}/"

# 装了 .venv 就必须用它：依赖都装在那边，用系统 python3 会缺 PIL/frida。
if [ -x "$ROOT/.venv/bin/python" ]; then
  PYTHON="$ROOT/.venv/bin/python"
else
  PYTHON="python3"
fi

running() {
  local pid
  pid="$(pid_from_file || true)"
  if [ -n "$pid" ] && curl -fsS --max-time 1 -o /dev/null "$URL" >/dev/null 2>&1; then
    return 0
  fi
  # 兼容升级前用 nohup 起的旧实例：没有 PID 文件，但 HTTP 已经能响应。
  curl -fsS --max-time 1 -o /dev/null "$URL" >/dev/null 2>&1
}

pid_from_file() {
  local pid
  [ -f "$PIDFILE" ] || return 1
  pid="$(tr -cd '0-9' < "$PIDFILE")"
  [ -n "$pid" ] || return 1
  kill -0 "$pid" 2>/dev/null || return 1
  printf '%s\n' "$pid"
}

# 用两次 fork + setsid 脱离当前终端会话。只用 nohup 不够：启动命令所在的
# 终端/任务结束时，macOS 仍可能把这个后台子进程一起回收，表现为 start 已经
# 报成功、几秒后端口又没了。
daemonize() {
  "$PYTHON" - "$ROOT" "$LOG" "$PORT" "$PIDFILE" <<'PY'
import os
import sys

root, log_path, port, pid_path = sys.argv[1:5]

if os.fork() > 0:
    os._exit(0)
os.setsid()
if os.fork() > 0:
    os._exit(0)

os.chdir(root)
os.environ["WXBOT_GUI_PORT"] = port

descriptor = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
os.dup2(descriptor, 1)
os.dup2(descriptor, 2)
os.close(descriptor)
descriptor = os.open(os.devnull, os.O_RDONLY)
os.dup2(descriptor, 0)
os.close(descriptor)

temporary = pid_path + ".tmp"
with open(temporary, "w", encoding="ascii") as handle:
    handle.write(str(os.getpid()) + "\n")
os.replace(temporary, pid_path)

os.execv(sys.executable, [sys.executable, "gui/server.py"])
PY
}

start() {
  if running; then
    echo "[✓] 管理界面已在运行：$URL"
  else
    rm -f "$PIDFILE"
    echo -n "[*] 启动管理界面 "
    daemonize || { echo "失败"; tail -n 20 "$LOG" 2>/dev/null; return 1; }
    for _ in $(seq 1 40); do
      if running && pid_from_file >/dev/null; then
        break
      fi
      sleep 0.25
    done
    if running && pid_from_file >/dev/null; then
      echo "完成"
    else
      echo "失败"
      echo "--- $LOG ---"
      tail -n 20 "$LOG" 2>/dev/null
      rm -f "$PIDFILE"
      return 1
    fi
  fi
  if command -v open >/dev/null; then open "$URL"; fi
}

stop() {
  local pid
  pid="$(pid_from_file || true)"
  if [ -n "$pid" ]; then
    kill "$pid" 2>/dev/null && echo "[*] 管理界面已停"
  elif curl -fsS --max-time 1 -o /dev/null "$URL" >/dev/null 2>&1; then
    # 旧版本没有 PID 文件；按命令行找本仓库的 GUI。必须带上 $ROOT，
    # 否则同机另一份副本的界面也会被一起杀掉。
    for pid in $(pgrep -f "gui/server.py" 2>/dev/null); do
      cmd="$(ps -o command= -p "$pid" 2>/dev/null || true)"
      cwd="$(lsof -a -p "$pid" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p' | head -1)"
      if printf '%s' "$cmd" | grep -Fq "$ROOT" || [ "$cwd" = "$ROOT" ]; then
        kill "$pid" 2>/dev/null && echo "[*] 管理界面已停 (pid=$pid)"
      fi
    done
  else
    echo "[*] 管理界面未运行"
  fi
  rm -f "$PIDFILE"
  # 旧版本按端口命名，升级后不会再被读到；顺手清掉，避免 /tmp 里堆一堆。
  [ -f "/tmp/wxbot-gui-${PORT}.pid" ] && rm -f "/tmp/wxbot-gui-${PORT}.pid"
  # 开了开机自启时，launchd 的 KeepAlive 会立刻把它拉回来，
  # 用户会以为「停不掉」。这里直接说清楚要关哪个开关。
  if [ -f "$HOME/Library/LaunchAgents/com.wxbot.gui.plist" ]; then
    echo "[!] 已开启开机自启（launchd 会重新拉起）。要彻底关掉请执行："
    echo "    python3 botctl.py autostart off"
  fi
}

status() {
  if running; then
    echo "GUI    : ✓ $URL"
  else
    echo "GUI    : ✗ 未运行"
  fi
}

case "${1:-start}" in
  start)  start ;;
  stop)   stop ;;
  restart)
    stop
    sleep 0.6
    start
    ;;
  status) status ;;
  open)   open "$URL" 2>/dev/null || echo "$URL" ;;
  *) echo "用法: $0 start|stop|restart|status|open"; exit 1 ;;
esac
