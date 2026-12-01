#!/usr/bin/env bash
# macOS / Linux 一键安装：建虚拟环境、装依赖、生成配置、体检。
# 用法： ./install.sh [--no-venv]
set -uo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT" || exit 1

say()  { printf '%s\n' "$*"; }
ok()   { printf '  ok   %s\n' "$*"; }
bad()  { printf '  fail %s\n' "$*"; }
warn() { printf '  warn %s\n' "$*"; }

say ""
say "微信机器人安装"
say "----------------------------------------"

PY="python3"
if ! command -v "$PY" >/dev/null 2>&1; then
  bad "找不到 python3，先装 Python 3.10+（brew install python@3.12）"
  exit 1
fi
VERSION="$("$PY" -c 'import sys;print("%d.%d"%sys.version_info[:2])')"
ok "python3 $VERSION"

case "$VERSION" in
  3.9|3.10|3.11|3.12|3.13) ;;
  *) warn "python3 $VERSION 未验证，建议 3.10–3.12" ;;
esac

USE_VENV=1
[ "${1:-}" = "--no-venv" ] && USE_VENV=0
if [ "$USE_VENV" = "1" ] && [ ! -d .venv ]; then
  say "[*] 创建虚拟环境 .venv"
  "$PY" -m venv .venv || { bad "venv 创建失败"; exit 1; }
fi
if [ "$USE_VENV" = "1" ]; then
  # shellcheck disable=SC1091
  . .venv/bin/activate
  PY="python"
fi
ok "解释器 $("$PY" -c 'import sys;print(sys.executable)')"

say "[*] 安装依赖"
# 依赖清单只放在 requirements.txt 一处；这里再写一遍迟早和它漂移。
# Windows 的 wcferry 单独装，见 install.bat（它不进 requirements，
# 因为 macOS 装了也没用，还会拖慢安装）。
"$PY" -m pip install --quiet --upgrade pip >/dev/null 2>&1
"$PY" -m pip install --quiet -r requirements.txt \
  || { bad "pip 安装失败（网络？）"; exit 1; }
ok "Python 依赖"

if ! command -v ffmpeg >/dev/null 2>&1; then
  warn "没装 ffmpeg：语音/视频理解会降级（brew install ffmpeg）"
else
  ok "ffmpeg $(ffmpeg -version 2>/dev/null | head -1 | cut -d' ' -f3)"
fi

if [ ! -f bot_config.json ]; then
  say "[*] 生成 bot_config.json"
  cp bot_config.example.json bot_config.json && chmod 600 bot_config.json
  ok "bot_config.json（请填 api_base / api_key / model）"
else
  ok "bot_config.json 已存在，不动它"
fi

say ""
say "[*] 体检"
"$PY" botctl.py doctor
STATUS=$?
say ""
if [ "$STATUS" = "0" ]; then
  say "装好了。下一步："
  say "  $PY botctl.py start        # 启动"
  say "  ./wxbot-gui.sh             # 打开管理界面"
else
  say "还差几项，按上面的提示补齐后重跑 ./install.sh"
fi
exit "$STATUS"
