#!/bin/bash
# 一键渲染：把指定目录下的 html 渲染成 1080x1440 的 PNG
# 用法：bash render.sh [目录]    默认渲染 templates/
set -e

DIR="$(cd "$(dirname "$0")" && pwd)"
TARGET="${1:-$DIR/templates}"

if [ ! -d "$TARGET" ]; then
  echo "找不到目录：$TARGET"
  exit 1
fi

# 找 Chrome
CHROME=""
for c in \
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
  "/Applications/Chromium.app/Contents/MacOS/Chromium" \
  "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"; do
  if [ -x "$c" ]; then CHROME="$c"; break; fi
done
if [ -z "$CHROME" ]; then
  for cmd in google-chrome google-chrome-stable chromium chromium-browser; do
    if command -v "$cmd" >/dev/null 2>&1; then CHROME="$(command -v "$cmd")"; break; fi
  done
fi
if [ -z "$CHROME" ]; then
  echo "没有找到 Chrome。请先安装 Chrome 或 Chromium 后重试。"
  exit 1
fi

COUNT=0
for f in "$TARGET"/*.html; do
  [ -e "$f" ] || continue
  name="$(basename "$f" .html)"
  out="$TARGET/$name.png"
  "$CHROME" --headless=new --disable-gpu --hide-scrollbars \
    --force-device-scale-factor=1 --window-size=1080,1440 \
    --user-data-dir="${TMPDIR:-/tmp}/xhs-render-profile" \
    --virtual-time-budget=3000 \
    --screenshot="$out" "file://$f" >/dev/null 2>&1
  echo "已生成 $out"
  COUNT=$((COUNT+1))
done

if [ "$COUNT" -eq 0 ]; then
  echo "目录里没有 html 文件：$TARGET"
  exit 1
fi
echo "完成，共 $COUNT 张。"
