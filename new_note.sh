#!/bin/bash
# 新建一篇笔记：复制三套模板到 notes/日期/ 目录
# 用法：bash new_note.sh
set -e

DIR="$(cd "$(dirname "$0")" && pwd)"
DATE="$(date +%Y-%m-%d)"
TARGET="$DIR/notes/$DATE"

if [ -d "$TARGET" ]; then
  echo "今天已经建过了：$TARGET"
  echo "直接改里面的 html，然后运行：bash render.sh notes/$DATE"
  exit 0
fi

mkdir -p "$TARGET"
cp "$DIR"/templates/*.html "$TARGET/"

echo "已创建 $TARGET"
echo "下一步："
echo "  1. 打开 $TARGET 里的 html，把中文文字换成你的内容"
echo "  2. 运行 bash render.sh notes/$DATE"
echo "  3. 把生成的 PNG 上传到小红书"
