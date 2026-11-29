#!/bin/bash
# 微信机器人管理界面：./wxbot-gui.sh [start|stop|status|open]
set -uo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
PORT="${WXBOT_GUI_PORT:-36061}"
LOG="/tmp/wxbot-gui.log"
URL="http://127.0.0.1:${PORT}/"

running() {
  lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1
}

start() {
  if running; then
    echo "[✓] 管理界面已在运行：$URL"
  else
    echo -n "[*] 启动管理界面 "
    ( cd "$ROOT" && WXBOT_GUI_PORT="$PORT" nohup python3 gui/server.py > "$LOG" 2>&1 & )
    for _ in $(seq 1 20); do
      running && break
      sleep 0.25
    done
    if running; then echo "完成"; else
      echo "失败"
      echo "--- $LOG ---"
      tail -n 20 "$LOG" 2>/dev/null
      return 1
    fi
  fi
  if command -v open >/dev/null; then open "$URL"; fi
}

stop() {
  local pids
  pids="$(lsof -nP -tiTCP:"$PORT" -sTCP:LISTEN 2>/dev/null)"
  if [ -n "$pids" ]; then
    # shellcheck disable=SC2086
    kill $pids 2>/dev/null && echo "[*] 管理界面已停"
  else
    echo "[*] 管理界面未运行"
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
  status) status ;;
  open)   open "$URL" 2>/dev/null || echo "$URL" ;;
  *) echo "用法: $0 start|stop|status|open"; exit 1 ;;
esac
