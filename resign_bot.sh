#!/bin/bash
# 只给现有的 WeChat-Bot.app 补上缺失的沙盒 entitlement，不重新打补丁、不动原版。
# 症状：登录后窗口消失、主进程还在、子进程 XPlayer/WeChatHelper 在 libsystem_secinit SIGTRAP。
set -euo pipefail
APP="$HOME/Applications/WeChat-Bot.app"
[ -d "$APP" ] || { echo "找不到 $APP"; exit 1; }

echo "[1/3] 停掉补丁版（只按真实路径匹配，不碰原版）"
for pid in $(pgrep -x WeChat); do
  bin="$(lsof -nP -p "$pid" -a -d txt 2>/dev/null | tail -1 | awk '{print $NF}')"
  case "$bin" in
    *WeChat-Bot.app*) kill "$pid" && echo "  已停 $pid";;
  esac
done
sleep 3

ENT=/tmp/ent_bot.plist
cat > "$ENT" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>com.apple.security.app-sandbox</key>
    <true/>
    <key>com.apple.security.cs.disable-library-validation</key>
    <true/>
    <key>com.apple.security.cs.allow-jit</key>
    <true/>
    <key>com.apple.security.cs.allow-unsigned-executable-memory</key>
    <true/>
</dict>
</plist>
PLIST

echo "[2/3] 由深到浅重签（子 app 不带 entitlements，主程序带沙盒）"
find "$APP/Contents" \( -name "*.framework" -o -name "*.dylib" -o -name "*.bundle" \
     -o -name "*.app" -o -name "*.appex" \) -print \
  | awk -F/ '{print NF"\t"$0}' | sort -rn | cut -f2- \
  | while IFS= read -r sub; do codesign -f -s - --timestamp=none "$sub" >/dev/null 2>&1 || true; done
codesign -f -s - --timestamp=none --entitlements "$ENT" --force "$APP"

echo "[3/3] 校验"
codesign --verify --deep --strict "$APP" && echo "  ✓ 签名校验通过"
echo "--- 当前主程序 entitlements:"
codesign -d --entitlements - "$APP" 2>&1 | rg "app-sandbox|disable-library" || true
echo
echo "完成。现在运行: open -a \"$APP\""
