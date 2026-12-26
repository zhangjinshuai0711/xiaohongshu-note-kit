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

pages=()
for f in "$TARGET"/*.html; do
  [ -e "$f" ] || continue
  pages+=("$f")
done
if [ "${#pages[@]}" -eq 0 ]; then
  echo "目录里没有 html 文件：$TARGET"
  exit 1
fi

# 保留单页和无 Node 环境的 Chrome 命令行入口。批量任务一旦启动，失败时不重复渲染。
if [ "${#pages[@]}" -gt 1 ] && [ -f "$DIR/render-batch.cjs" ] &&
   command -v node >/dev/null 2>&1 && node -e 'process.exit(parseInt(process.versions.node) >= 18 ? 0 : 1)'; then
  exec node "$DIR/render-batch.cjs" "$CHROME" "${pages[@]}"
fi

profile="$(mktemp -d "${TMPDIR:-/tmp}/xhs-render.XXXXXXXX")"
trap 'rm -rf "$profile"' EXIT
base="$(cd "$TARGET" && pwd)"
for f in "${pages[@]}"; do
  out="${f%.html}.png"
  file="$base/${f##*/}"
  file="${file//%/%25}"
  file="${file//#/%23}"
  file="${file//\?/%3F}"
  if ! "$CHROME" --headless=new --disable-gpu --hide-scrollbars \
    --force-device-scale-factor=1 --window-size=1080,1440 \
    --user-data-dir="$profile" --virtual-time-budget=3000 \
    --screenshot="$profile/page.png" "file://$file" >/dev/null 2>&1 ||
    [ ! -s "$profile/page.png" ] || [ -d "$out" ]; then
    echo "渲染失败：$f" >&2
    exit 1
  fi
  mv -f "$profile/page.png" "$out"
  echo "已生成 $out"
done
echo "完成，共 ${#pages[@]} 张。"
