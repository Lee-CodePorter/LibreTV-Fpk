#!/usr/bin/env bash
# 把 Next.js standalone 产物组装成 build-fpk.py 需要的 tar.gz。
#
# 用法：scripts/make-standalone.sh <libretv 源码目录> <输出 tar.gz>
#
# standalone 目录只含 server.js 与运行时依赖，.next/static 与 public 需要
# 手动补齐（Next.js 官方 Dockerfile 也是这么做的）。
set -euo pipefail

SRC_DIR="${1:?用法: make-standalone.sh <libretv 源码目录> <输出 tar.gz>}"
OUT_TGZ="${2:?用法: make-standalone.sh <libretv 源码目录> <输出 tar.gz>}"

if [ ! -d "${SRC_DIR}/.next/standalone" ]; then
    echo "[make-standalone] 未找到 ${SRC_DIR}/.next/standalone，请先 DOCKER_BUILD=1 npm run build" >&2
    exit 1
fi

# 输出路径必须在 cd 之前解析成绝对路径：否则相对路径会落到源码目录里而不是调用者的工作目录
mkdir -p "$(dirname "${OUT_TGZ}")"
OUT_ABS="$(cd "$(dirname "${OUT_TGZ}")" && pwd)/$(basename "${OUT_TGZ}")"

cd "${SRC_DIR}"
rm -rf dist
mkdir -p dist

cp -a .next/standalone/. dist/
mkdir -p dist/.next
cp -a .next/static dist/.next/static
if [ -d public ]; then
    cp -a public dist/public
fi

tar -czf "${OUT_ABS}" -C dist .
echo "[make-standalone] 输出 ${OUT_ABS}（$(du -h "${OUT_ABS}" | cut -f1)）"
