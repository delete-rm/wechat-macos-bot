#!/bin/bash
# 微信 AI 机器人控制脚本
# 用法: ./wxbot.sh start|stop|restart|status|logs [组件]
set -uo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
# 依赖装在 .venv 里；装了就必须用那个解释器，否则会缺 PIL/frida。
if [ -x "$ROOT/.venv/bin/python" ]; then
  PYTHON="$ROOT/.venv/bin/python"
else
  PYTHON="python3"
fi
# 本机常见工具目录（如 ~/tools/ffmpeg）未必在非交互 PATH 里；补上后 onebot 语音转 SILK 和视频取帧才能找到 ffmpeg。
for _extra_bin in "$HOME/tools/ffmpeg" "/opt/homebrew/bin" "/usr/local/bin"; do
  if [ -d "$_extra_bin" ] && [[ ":$PATH:" != *":$_extra_bin:"* ]]; then
    export PATH="$_extra_bin:$PATH"
  fi
done
# 注入版微信的路径因来源不同而不一样（WeChat-Bot.app / WeChat-415.app / …），
# 写死一个名字会在换机器或重打包后静默失败：脚本只会去启动一个不存在的 app，
# 而真正在跑的是没注入 Gadget 的原版，于是"一切正常"但一条消息都不来。
# 所以逐个探测，取第一个确实带 FridaGadget 的。
pick_app() {
  local candidate
  for candidate in "${WXBOT_WECHAT_APP:-}" \
                   "$HOME/Applications/WeChat-421.app" \
                   "$HOME/Applications/WeChat-Bot.app" \
                   "$HOME/Applications/WeChat-Bot-bH0432.app" \
                   "$HOME/Applications/WeChat-BotX.app" \
                   "$HOME/Applications/WeChat-415.app" \
                   "$HOME/Applications/WeChat-Hook.app"; do
    [ -n "$candidate" ] || continue
    [ -d "$candidate" ] || continue
    otool -L "$candidate/Contents/MacOS/WeChat" 2>/dev/null | grep -q FridaGadget && {
      printf '%s\n' "$candidate"
      return 0
    }
  done
  return 1
}

# 候选 app 里可能同时存在好几个注入过的（历史上打包过很多次）。正在跑的那个
# 才是"当前补丁版"，否则 status 会把活着的实例报成未运行，stop 也停不掉它。
# 判据用 27042 的监听进程 + lsof -d txt 拿真实可执行路径——进程的 argv[0]
# 可能是相对路径 "./WeChat"，pgrep -f 靠它匹配不上。
app_from_dir() {
  local dir="$1"
  dir="${dir%/Contents/MacOS/WeChat}"
  printf '%s\n' "$dir"
}

pick_running_app() {
  local pid bin
  pid="$(lsof -nP -iTCP:27042 -sTCP:LISTEN -t 2>/dev/null | head -1)"
  [ -n "$pid" ] || return 1
  bin="$(lsof -nP -p "$pid" -a -d txt 2>/dev/null \
         | awk '$NF ~ /Contents\/MacOS\/WeChat$/ {print $NF}' | head -1)"
  [ -n "$bin" ] || return 1
  app_from_dir "$bin"
}

# 优先认"正在跑的那一个"：机器上可能有多个注入版共存，取错了 APP 会让
# status 报未运行、stop 停错进程、start 又起一个新实例（用户明确要双开，
# 但补丁版自己不该越跑越多）。
APP="$(pick_running_app || pick_app)" || {
  echo "[✗] 找不到带 Frida Gadget 的微信，请用 ./patch_wechat.sh 生成一个"
  exit 1
}
ONEBOT_DIR="$ROOT/onebot_release/onebot"

# onebot 的地址表（Message 字段布局 / R3 task / slot13 / 终结器等）逐构建逆向，
# 拿错版本不会报错，只会静默收不到或发不出去。所以按补丁版 .app 的
# CFBundleVersion 选 wechat_version 配置，而不是写死某一个。
#   270135 = 4.1.15.55 → 4_1_15_55_r3.json
#   270627 = 4.2.1.35  → 4_2_1_mac.json（Message 布局 v4_2_1，发送只走 R3）
wechat_conf_for_app() {
  local app="$1" build conf
  build="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleVersion' "$app/Contents/Info.plist" 2>/dev/null || true)"
  case "$build" in
    270135) conf="4_1_15_55_r3.json" ;;
    270627) conf="4_2_1_mac.json" ;;
    *) return 1 ;;
  esac
  if [ ! -f "$ROOT/onebot_release/wechat_version/$conf" ]; then
    echo "[✗] 缺少版本配置: onebot_release/wechat_version/$conf" >&2
    return 1
  fi
  printf '%s\n' "$ROOT/onebot_release/wechat_version/$conf"
}

if [ -n "${WXBOT_WECHAT_CONF:-}" ]; then
  CONF="$WXBOT_WECHAT_CONF"
else
  CONF="$(wechat_conf_for_app "$APP")" || {
    _app_build="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleVersion' "$APP/Contents/Info.plist" 2>/dev/null || echo '?')"
    echo "[✗] 补丁版微信 $(basename "$APP") build=${_app_build} 没有对应的 onebot 版本配置"
    echo "    已适配构建: 4.1.15 / 270135、4.2.1 / 270627。请用 gui/deploy.py 从受支持的微信重新生成补丁版，"
    echo "    或设 WXBOT_WECHAT_APP 指向受支持的补丁版 App。"
    exit 1
  }
fi
IMG_DIR="${WXBOT_IMG_DIR:-$ROOT/img_tmp}"

# 原版和补丁版可以同时在跑，两者的进程名都叫 WeChat、bundle 都叫 WeChat.app，
# 只有可执行文件路径不同。所以：
#   1) 判断"跑的是哪个"必须看 lsof 拿到的真实路径，不能看进程名；
#   2) 任何停止操作都必须按 PID 精确杀，绝不能用 `pkill -x WeChat`——
#      那会把用户自己登录着的原版微信一起杀掉（2026-11-25 踩过）。
bin_of() {
  lsof -nP -p "$1" -a -d txt 2>/dev/null \
    | awk '$NF ~ /Contents\/MacOS\/WeChat$/ {print $NF}' | head -1
}

pids_with_bin() {
  local pid bin
  for pid in $(pgrep -x WeChat 2>/dev/null); do
    bin="$(bin_of "$pid")"
    [ "$bin" = "$1" ] && printf '%s\n' "$pid"
  done
}

# 当前补丁版的 PID（可能为空）；没有就返回 1。
running_patched_pid() {
  local pid
  pid="$(pids_with_bin "$APP/Contents/MacOS/WeChat" | head -1)"
  [ -n "$pid" ] || return 1
  printf '%s\n' "$pid"
}

# 兼容旧调用：返回"当前在跑的那个微信"的真实路径（原版或补丁版都算）。
running_binary() {
  local pid
  pid="$(pgrep -x WeChat | head -1)"
  [ -n "$pid" ] || return 1
  bin_of "$pid"
}

ORIGINAL_APP="/Applications/WeChat.app"

reopen_original() {
  # 补丁版起不来时的兜底：至少让用户的微信能正常用。
  if [ -d "$ORIGINAL_APP" ]; then
    echo "[!] 补丁版没起来，恢复原版微信（收不到消息，但能正常聊天）"
    open -a "$ORIGINAL_APP" 2>/dev/null || true
  fi
}

start() {
  # 原版微信（用户日常用的）+ 补丁版（机器人用）可以并存，不用互相顶替。
  # 只看"补丁版是否在跑"，没有就起一个；绝不碰原版。
  local others
  if running_patched_pid >/dev/null; then
    echo "[✓] 补丁版微信已在运行 (pid=$(running_patched_pid))"
  else
    others="$(pgrep -x WeChat 2>/dev/null | wc -l | xargs)"
    [ "$others" -gt 0 ] && echo "[i] 检测到 $others 个其他微信实例，保留不动（只额外启动补丁版）"
    echo -n "[*] 启动补丁版微信 $(basename "$APP") "
    # 必须用 open -n 走 LaunchServices，不能 nohup ./WeChat。
    # 实测（2026-11-26）：nohup 直起能撑到 30 秒左右然后整进程消失，
    # open -n 起的稳定跑过 10 分钟。差别在 LaunchServices 注册和进程属性，
    # 这个 app 的 Frida Gadget 依赖它。
    # 不要传 --args：给微信塞未知参数可能改变它的启动分支。
    open -n "$APP" 2>/dev/null && echo -n "" || { echo "[✗] open 失败"; return 1; }
    for i in $(seq 1 20); do
      lsof -nP -iTCP:27042 -sTCP:LISTEN >/dev/null 2>&1 && break; sleep 1
    done
    echo "完成"
  fi
  lsof -nP -iTCP:27042 -sTCP:LISTEN >/dev/null 2>&1 \
    && echo "[✓] Gadget 27042" \
    || { echo "[✗] Gadget 未监听，看 /tmp/wechat415.log"; reopen_original; return 1; }

  # onebot 用一条 Frida 长连接绑在某个具体的微信进程上。补丁版一崩一重启，旧 onebot
  # 就变成僵尸：58080 还开着、HTTP 也回 200，但事件流和发送都是空的。
  # 判断依据不是"进程存在"，而是"它和当前补丁版之间还有没有活着的连接"。
  # 注意只看补丁版的 PID，别把原版微信的进程当成绑定对象。
  local wp_current ob_pid
  wp_current="$(running_patched_pid || true)"
  ob_pid="$(pgrep -f 'onebot -type=gadget' | head -1)"
  local ob_linked=0
  if [ -n "$ob_pid" ] && [ -n "$wp_current" ]; then
    lsof -nP -a -p "$ob_pid" -iTCP:27042 -sTCP:ESTABLISHED 2>/dev/null | grep -q ESTABLISHED \
      && ob_linked=1
  fi
  if [ "$ob_linked" -ne 1 ]; then
    if [ -n "$ob_pid" ]; then
      echo "[*] OneBot 与补丁版没有活连接（绑的是旧进程），重启它"
      # 按 PID 精确杀：pkill -f 会连带匹配到别的会话里同名的进程。
      for pid in $(pgrep -f 'onebot -type=gadget' 2>/dev/null); do
        kill "$pid" 2>/dev/null || true
      done
      # 等旧 onebot 真正退出后再拉新进程，避免 FridaGadget teardown 未完成就重连卡死锁。
      for _ in $(seq 1 10); do
        pgrep -f 'onebot -type=gadget' >/dev/null 2>&1 || break
        sleep 0.5
      done
      sleep 1
    fi
    echo -n "[*] 启动 OneBot "
    mkdir -p "$IMG_DIR"
    ( cd "$ONEBOT_DIR" && nohup ./onebot -type=gadget -wechat_conf "$CONF" \
        -image_path "${IMG_DIR%/}/" > /tmp/onebot_r3.log 2>&1 & )
    sleep 6; echo "完成"
  else
    echo "[✓] OneBot 已绑定当前微信，复用"
  fi
  pgrep -f "onebot -type=gadget" >/dev/null && echo "[✓] OneBot 58080" || { echo "[✗] OneBot 失败"; return 1; }

  if ! pgrep -f "bot.py" >/dev/null; then
    echo -n "[*] 启动 bot.py "
    ( cd "$ROOT" && nohup "$PYTHON" bot.py > /tmp/bot.out 2>&1 & )
    sleep 2; echo "完成"
  fi
  pgrep -f "bot.py" >/dev/null && echo "[✓] bot 36060" || { echo "[✗] bot 失败"; return 1; }
  echo
  echo "提示：发送通道需要 seed。若刚重启微信，请先在微信里手动发一条消息。"
}

stop() {
      for pid in $(pgrep -f "bot.py" 2>/dev/null); do
        kill "$pid" 2>/dev/null && echo "[*] bot 已停 (pid=$pid)"
      done
      for pid in $(pgrep -f "onebot -type=gadget" 2>/dev/null); do
        kill "$pid" 2>/dev/null && echo "[*] OneBot 已停 (pid=$pid)"
      done
  # 只停补丁版，别动用户自己的原版微信。
  local pid
  for pid in $(pids_with_bin "$APP/Contents/MacOS/WeChat"); do
    kill "$pid" 2>/dev/null && echo "[*] 补丁版微信已停 (pid=$pid)"
  done
}

status() {
  local patched original
  patched="$(running_patched_pid || true)"
  if [ -n "$patched" ]; then
    echo "补丁版 : ✓ $(basename "$APP") (pid=$patched)"
  else
    echo "补丁版 : ✗ 未运行"
  fi
  # 原版微信是用户自己的，有没有在跑都正常，只做展示。
  original="$(pids_with_bin "$ORIGINAL_APP/Contents/MacOS/WeChat" | head -1)"
  if [ -n "$original" ]; then
    echo "原版   : 运行中 (pid=$original) — 保留不动"
  else
    echo "原版   : 未运行"
  fi
  lsof -nP -iTCP:27042 -sTCP:LISTEN >/dev/null 2>&1 && echo "Gadget : ✓ 27042" || echo "Gadget : ✗"
  echo "配置   : $(basename "$CONF")"
  local ob_pid
  ob_pid="$(pgrep -f 'onebot -type=gadget' | head -1)"
  if [ -n "$ob_pid" ]; then
    if lsof -nP -a -p "$ob_pid" -iTCP:27042 -sTCP:ESTABLISHED 2>/dev/null | grep -q ESTABLISHED; then
      echo "OneBot : ✓ 58080 (已连 27042)"
    else
      echo "OneBot : ! 58080 (未连 27042，僵尸连接，运行 ./wxbot.sh start 重连)"
    fi
  else
    echo "OneBot : ✗"
  fi
  pgrep -f "bot.py" >/dev/null && echo "bot    : ✓ 36060" || echo "bot    : ✗"
  echo "模型   : $("$PYTHON" -c "import json;print(json.load(open('$ROOT/bot_config.json'))['model'])" 2>/dev/null)"
}

case "${1:-status}" in
  start)   start ;;
  stop)    stop ;;
  restart) stop; sleep 2; start ;;
  status)  status ;;
  logs)    tail -n 30 "${2:-/tmp/bot.out}" ;;
  *) echo "用法: $0 start|stop|restart|status|logs [文件]"; exit 1 ;;
esac
