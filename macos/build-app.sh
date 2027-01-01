#!/bin/bash
# 构建「微信机器人.app」：只用系统自带的 swiftc，不依赖 Xcode 工程。
#
# 用法：
#   ./macos/build-app.sh             # 生成 macos/微信机器人.app
#   ./macos/build-app.sh --install   # 另外复制到 /Applications
#
# 产物是 ad-hoc 签名的本地 App。它不联网下载任何东西，也不会把仓库
# 打包进去——App 只负责找到仓库并启动 gui/server.py。
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC="$ROOT/macos/WeChatBotConsole"
OUT="$ROOT/macos/微信机器人.app"
VERSION="$(tr -d '[:space:]' < "$ROOT/VERSION" 2>/dev/null || echo 0.0.0)"

say() { printf '\033[32m▸\033[0m %s\n' "$*"; }
die() { printf '\033[31m✗\033[0m %s\n' "$*" >&2; exit 1; }

command -v swiftc >/dev/null 2>&1 || die "找不到 swiftc，请先安装 Xcode Command Line Tools：xcode-select --install"

say "编译 WeChatBotConsole（${VERSION}）"
STAGE="$(mktemp -d "${TMPDIR:-/tmp}/wxbot-console.XXXXXX")"
trap 'rm -rf "$STAGE"' EXIT

swiftc -O -whole-module-optimization \
  -target "$(swiftc -print-target-info | python3 -c 'import json,sys; i=json.load(sys.stdin)["target"]; print(i["triple"])')" \
  -framework Cocoa \
  "$SRC"/*.swift "$SRC"/Native/*.swift \
  -o "$STAGE/WeChatBotConsole"

APP="$STAGE/微信机器人.app"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$STAGE/WeChatBotConsole" "$APP/Contents/MacOS/WeChatBotConsole"
cp "$SRC/Info.plist" "$APP/Contents/Info.plist"
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $VERSION" "$APP/Contents/Info.plist" >/dev/null 2>&1 || true

if [ -f "$SRC/AppIcon.icns" ]; then
  cp "$SRC/AppIcon.icns" "$APP/Contents/Resources/AppIcon.icns"
fi

# 记录构建时的仓库路径：App 被拷到「应用程序」后，向上找 6 层也找不到仓库，
# 有了这一行就能自己找回来，用户不用第一次启动就被要求选文件夹。
printf '%s\n' "$ROOT" > "$APP/Contents/Resources/repo-path.txt"

printf 'APPL????' > "$APP/Contents/PkgInfo"
codesign --force --deep --sign - "$APP" >/dev/null 2>&1 || true

if [ -d "$OUT" ]; then
  rm -rf "$OUT"
fi
mv "$APP" "$OUT"
say "已生成 $OUT"

if [ "${1:-}" = "--install" ]; then
  DEST="/Applications/微信机器人.app"
  if [ -d "$DEST" ]; then rm -rf "$DEST"; fi
  cp -R "$OUT" "$DEST"
  say "已安装到 $DEST"
fi

cat <<EOF

打开方式：
  open "$OUT"

App 会复用正在运行、且代码与本仓库一致的控制台；
没有就自己起一个 gui/server.py，关闭窗口时只停掉它自己启动的那个进程。
装到「应用程序」后可直接双击：仓库路径写在 Contents/Resources/repo-path.txt。
EOF
