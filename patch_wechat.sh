#!/bin/bash
# 给指定版本的微信打 Frida Gadget 补丁，输出到 ~/Applications/<name>.app
# 用法: ./patch_wechat.sh <已挂载的 WeChat.app 路径> <输出名>
#   例: ./patch_wechat.sh /tmp/wc415/WeChat.app WeChat-415
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
SRC="${1:?用法: patch_wechat.sh <WeChat.app 路径> <输出名>}"
NAME="${2:?缺少输出名}"
APP="$ROOT/staging/$NAME.app"
ENT=/tmp/ent.plist

# bundle id 决定沙盒容器目录。如果补丁版和原版用同一个 id，两个 app 会抢同一份
# 数据库、同一份登录态——表现为"打不开"或"登录后被顶掉"。
# 所以默认改成独立 id；已有部署想保留登录态时，传同一个 id 即可原地升级。
ORIGINAL_ID="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$SRC/Contents/Info.plist" 2>/dev/null || echo com.tencent.xinWeChat)"
NEW_ID="${WXBOT_BUNDLE_ID:-${ORIGINAL_ID}.bot}"

[ -d "$SRC" ] || { echo "找不到 $SRC"; exit 1; }
case "$NEW_ID" in
  "$ORIGINAL_ID") echo "[✗] bundle id 不能和原版相同（$ORIGINAL_ID），会共用同一个数据容器" >&2; exit 1 ;;
  *[!A-Za-z0-9.-]*|"") echo "[✗] bundle id 不合法: $NEW_ID" >&2; exit 1 ;;
esac

cat > "$ENT" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <!-- 必须保留沙盒：XPlayer / WeChatHelper / WeChatAppEx 等子进程带
         com.apple.security.inherit，只能从"沙盒父进程"继承。原版主程序是
         app-sandbox=true，这里漏掉就会让子进程在 libsystem_secinit 处
         SIGTRAP，表现为"登录后窗口消失、主进程还在"。 -->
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

echo "[1/5] 复制到 staging"
# 只清理自己负责的两个位置，避免变量为空时误删其他目录。
[ -x /usr/bin/stat ] || exit 1
mkdir -p "$ROOT/staging"
[ -e "$APP" ] && /bin/rm -rf -- "$APP"
ditto "$SRC" "$APP"

echo "[1/5] 改 bundle id：$ORIGINAL_ID → $NEW_ID"
/usr/libexec/PlistBuddy -c "Set :CFBundleIdentifier $NEW_ID" "$APP/Contents/Info.plist" \
  || { echo "      ✗ 写入 CFBundleIdentifier 失败"; exit 1; }
[ "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$APP/Contents/Info.plist")" = "$NEW_ID" ] \
  || { echo "      ✗ bundle id 校验失败"; exit 1; }

echo "[2/5] 放入 gadget 与配置（Resources，避免被当作未签名嵌套代码）"
cp "$ROOT/vendor/FridaGadget.dylib" "$APP/Contents/Resources/FridaGadget.dylib"
cp "$ROOT/wechat_chatter/frida-gadget/FridaGadget.config" "$APP/Contents/Resources/FridaGadget.config"
chmod +x "$APP/Contents/Resources/FridaGadget.dylib"

echo "[3/5] 注入 load command"
( cd "$APP/Contents/MacOS" && "$ROOT/vendor/insert_dylib/insert_dylib_bin" \
    --inplace --strip-codesig --all-yes \
    "@executable_path/../Resources/FridaGadget.dylib" WeChat >/dev/null )
otool -L "$APP/Contents/MacOS/WeChat" | grep -q FridaGadget \
  && echo "      ✓ load command 已写入" || { echo "      ✗ 注入失败"; exit 1; }

echo "[4/5] 由深到浅重签"
find "$APP/Contents" \( -name "*.framework" -o -name "*.dylib" -o -name "*.bundle" \
     -o -name "*.app" -o -name "*.appex" \) -print \
  | awk -F/ '{print NF"\t"$0}' | sort -rn | cut -f2- \
  | while IFS= read -r sub; do codesign -f -s - --timestamp=none "$sub" >/dev/null 2>&1 || true; done
codesign -f -s - --timestamp=none --entitlements "$ENT" --force "$APP" >/dev/null 2>&1

echo "[5/5] 校验并安装"
codesign --verify --deep --strict "$APP" || { echo "      ✗ 签名校验失败"; exit 1; }
[ -e "$HOME/Applications/$NAME.app" ] && /bin/rm -rf -- "$HOME/Applications/$NAME.app"
ditto "$APP" "$HOME/Applications/$NAME.app"
echo "      ✓ 已安装: ~/Applications/$NAME.app"
/usr/libexec/PlistBuddy -c "Print :CFBundleShortVersionString" "$HOME/Applications/$NAME.app/Contents/Info.plist" | sed 's/^/      版本: /'
/usr/libexec/PlistBuddy -c "Print :CFBundleVersion" "$HOME/Applications/$NAME.app/Contents/Info.plist" | sed 's/^/      构建: /'
echo "      bundle id: $NEW_ID（独立沙盒容器，不与原版微信共用）"
