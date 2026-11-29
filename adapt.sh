#!/bin/bash
# 用 4.1.12.53 的 wechat.dylib 反推 4.1.15 的函数偏移
# 用法: ./adapt.sh /path/to/4.1.12.53/wechat.dylib
set -euo pipefail
cd "$(dirname "$0")"

OLD="${1:-}"
if [ -z "$OLD" ]; then
  echo "用法: ./adapt.sh <4.1.12.53 的 wechat.dylib>"
  echo "  该文件位于旧版微信的 WeChat.app/Contents/Resources/wechat.dylib"
  exit 1
fi
if [ ! -f "$OLD" ]; then
  echo "找不到文件: $OLD"
  exit 1
fi

NEW="version_bin/wechat-4.1.15-arm64.dylib"
OLDJSON="wechat_chatter/wechat_version/4_1_12_53_mac.json"
OUT="wechat_chatter/wechat_version/4_1_15_mac.json"

[ -f "$NEW" ] || { echo "缺少 $NEW，请先切出 arm64 切片"; exit 1; }

echo "== 旧版: $OLD"
echo "== 新版: $NEW"
echo "== 输出: $OUT"
echo

python3 wechat_chatter/tools/addrfind/addrfind.py "$OLD" "$OLDJSON" "$NEW" -o "$OUT" -v

echo
echo "== 校验输出 =="
python3 - "$OUT" <<'PY'
import json, sys
new = json.load(open(sys.argv[1]))
old = json.load(open('wechat_chatter/wechat_version/4_1_12_53_mac.json'))
missing = [k for k in old if k not in new]
print(f"字段数 {len(new)}，缺失 {len(missing)}")
if missing:
    print("缺失:", ", ".join(missing))
else:
    print("全部字段已解出")
PY
