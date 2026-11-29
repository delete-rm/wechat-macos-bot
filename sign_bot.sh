#!/bin/bash
# 校验 / 修复补丁版微信的签名与 entitlements。
#
# 用法:
#   ./sign_bot.sh check   只检查，不改文件
#   ./sign_bot.sh repair  原地重签（保留原版 app 的 entitlements）
#
# 为什么单独拆出来：
#   1. 只给主程序加 app-sandbox 不够。XPlayer / WeChatHelper / WeChatAppEx
#      这些子 app 依赖 com.apple.security.inherit，重签时如果把子 app 的
#      entitlements 抹掉，登录后窗口会在几秒内消失。
#   2. 用 `codesign -f -s -` 重签一个已经带签名的 app 时，旧 entitlements
#      不会自动保留，必须显式 --entitlements 传回去。
#   3. 这是发布前的固定检查项，不能只靠人工记。
set -uo pipefail

APP="${WXBOT_APP:-$HOME/Applications/WeChat-Bot.app}"
ACTION="${1:-check}"

[ -d "$APP" ] || { echo "找不到 $APP"; exit 1; }

# 主程序：不带 app-sandbox。
# 实测 2026-11-29：ad-hoc 重签后给主程序加 app-sandbox=true，会在启动约 14 秒后
# 主线程调 XTypeXPCClient（字体 XPC）时 SIGTRAP。去掉沙盒后同一份 app 稳定运行
# 2 分钟以上。原因是 ad-hoc 签名没有 Apple 的 application-identifier /
# application-groups，进了沙盒反而无法访问系统服务。
# 子 app 仍保留 inherit，它们能不能继承容器由主进程是否沙盒决定：
# 主进程不沙盒时，子 app 的 inherit 不生效，也不影响启动。
# 这是经过实测的取舍，不是漏配。
MAIN_ENT=$(mktemp /tmp/wxbot-main-ent.XXXXXX)
cat > "$MAIN_ENT" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>com.apple.security.cs.allow-jit</key>
    <true/>
    <key>com.apple.security.cs.allow-unsigned-executable-memory</key>
    <true/>
    <key>com.apple.security.cs.disable-library-validation</key>
    <true/>
</dict>
</plist>
PLIST

# 子 app：原版用的是 sandbox + allow-jit + inherit。这里照抄，不额外加东西。
CHILD_ENT=$(mktemp /tmp/wxbot-child-ent.XXXXXX)
cat > "$CHILD_ENT" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>com.apple.security.app-sandbox</key>
    <true/>
    <key>com.apple.security.cs.allow-jit</key>
    <true/>
    <key>com.apple.security.inherit</key>
    <true/>
</dict>
</plist>
PLIST

# appex：只保留沙盒（原版 appex 不带 inherit / jit）。
EXT_ENT=$(mktemp /tmp/wxbot-ext-ent.XXXXXX)
cat > "$EXT_ENT" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>com.apple.security.app-sandbox</key>
    <true/>
</dict>
</plist>
PLIST

cleanup() { rm -f "$MAIN_ENT" "$CHILD_ENT" "$EXT_ENT"; }
trap cleanup EXIT

ent_of() {
    # XML 形式（:-）比默认的 [Dict]/[Key] 文本稳定，跨 macOS 版本一致。
    codesign -d --entitlements :- "$1" 2>/dev/null || true
}

has_key() {
    ent_of "$1" | grep -q "<key>$2</key>"
}

# 需要带 inherit 的子 app / appex。按目录名匹配，不写死 bundle id，
# 这样换 bundle id 重新打补丁也能用。
child_apps() {
    find "$APP/Contents" -maxdepth 4 -type d -name "*.app" -o -maxdepth 4 -type d -name "*.appex" 2>/dev/null \
        | grep -E '/(XPlayer|WeChatHelper|WeChatAppEx)\.app$|\.appex$' || true
}

# appex 只需要 sandbox，不需要 inherit（原版就是这样）。
ext_apps() {
    find "$APP/Contents" -maxdepth 4 -type d -name "*.appex" 2>/dev/null || true
}

check_one() {
    local path="$1" label="$2" required="$3"
    local missing=""
    for key in $required; do
        has_key "$path" "$key" || missing="$missing $key"
    done
    if [ -n "$missing" ]; then
        echo "  ✗ $label 缺:$missing"
        return 1
    fi
    echo "  ✓ $label"
    return 0
}

do_check() {
    local failed=0
    echo "[检查] $APP"
    if codesign --verify --deep --strict "$APP" >/dev/null 2>&1; then
        echo "  ✓ codesign --verify --deep --strict"
    else
        echo "  ✗ codesign --verify --deep --strict 失败"
        failed=1
    fi
    check_one "$APP" "主程序" \
        "com.apple.security.cs.allow-jit com.apple.security.cs.allow-unsigned-executable-memory com.apple.security.cs.disable-library-validation" || failed=1
    while IFS= read -r sub; do
        [ -n "$sub" ] || continue
        case "$sub" in
          *.appex) check_one "$sub" "$(basename "$sub")" "com.apple.security.app-sandbox" || failed=1 ;;
          *) check_one "$sub" "$(basename "$sub")" \
                 "com.apple.security.app-sandbox com.apple.security.cs.allow-jit com.apple.security.inherit" || failed=1 ;;
        esac
    done < <(child_apps)
    if [ "$failed" -eq 0 ]; then
        echo "结果: 通过"
        return 0
    fi
    echo "结果: 不通过（用 ./sign_bot.sh repair 修复）"
    return 1
}

do_repair() {
    echo "[重签] $APP"
    # 先按真实路径停掉补丁版；原版不动。
    for pid in $(pgrep -x WeChat 2>/dev/null); do
        bin="$(lsof -nP -p "$pid" -a -d txt 2>/dev/null | tail -1 | awk '{print $NF}')"
        case "$bin" in
            "$APP"/*) kill "$pid" 2>/dev/null && echo "  已停补丁版 pid=$pid";;
        esac
    done
    sleep 2

    # 有些工具会把 app 锁成 uchg（防篡改）。锁着的文件 codesign 会报
    # "Operation not permitted"，看起来像权限问题。这里先解锁，修复后再恢复。
    LOCKED=0
    if ls -lO "$APP" 2>/dev/null | grep -q uchg; then
        LOCKED=1
        chflags -R nouchg "$APP" 2>/dev/null || true
        echo "  已临时解除 uchg 锁"
    fi

    echo "[1/3] 由深到浅重签 framework / dylib / bundle"
    find "$APP/Contents" \( -name "*.framework" -o -name "*.dylib" -o -name "*.bundle" \) -print \
        | awk -F/ '{print NF"\t"$0}' | sort -rn | cut -f2- \
        | while IFS= read -r sub; do
            codesign -f -s - --timestamp=none "$sub" >/dev/null 2>&1 || true
        done

    echo "[2/3] 子 app 带 inherit，主程序带沙盒"
    while IFS= read -r sub; do
        [ -n "$sub" ] || continue
        case "$sub" in
          *.appex) codesign -f -s - --timestamp=none --entitlements "$EXT_ENT" "$sub" \
                       || echo "  ! 重签失败 $sub" ;;
          *) codesign -f -s - --timestamp=none --entitlements "$CHILD_ENT" "$sub" \
                 || echo "  ! 重签失败 $sub" ;;
        esac
    done < <(child_apps)
    codesign -f -s - --timestamp=none --entitlements "$MAIN_ENT" --force "$APP" \
        || { echo "  ✗ 主程序重签失败"; return 1; }

    echo "[3/3] 校验"
    if [ "$LOCKED" -eq 1 ]; then
        chflags -R uchg "$APP" 2>/dev/null || true
        echo "  已恢复 uchg 锁"
    fi
    do_check
}

case "$ACTION" in
    check) do_check ;;
    repair) do_repair ;;
    *) echo "用法: $0 check|repair"; exit 2 ;;
esac
