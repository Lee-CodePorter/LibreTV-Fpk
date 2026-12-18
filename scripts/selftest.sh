#!/usr/bin/env bash
# 端到端自测：把「已打过补丁的上游源码」走一遍构建 → 图标 → 组装 → 打包 → 校验。
#
# 用法：scripts/selftest.sh <已打补丁的源码目录> [工作目录]
#
# 需要 Node 22、npm、python3。CI 不调用本脚本（它自己按步骤跑），
# 这里是给本地/服务器复现整条链路用的。
set -euo pipefail

SRC_DIR="${1:?用法: selftest.sh <已打补丁的源码目录> [工作目录]}"
WORK="${2:-${TMPDIR:-/tmp}/libretv-selftest}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

export LANG="${LANG:-C.UTF-8}"
export LC_ALL="${LC_ALL:-C.UTF-8}"
export NEXT_PUBLIC_BASE_PATH="${NEXT_PUBLIC_BASE_PATH:-/app/libretv}"
export NEXT_TELEMETRY_DISABLED=1
export DOCKER_BUILD=1

APP_VERSION="${APP_VERSION:-$(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['version'])" "${SRC_DIR}/package.json")}"
UPSTREAM_TAG="${UPSTREAM_TAG:-v${APP_VERSION}}"

echo "==> 源码 ${SRC_DIR}（版本 ${APP_VERSION}）"
mkdir -p "${WORK}/out"

echo "==> 依赖安装"
( cd "${SRC_DIR}" && npm ci --no-audit --no-fund )

echo "==> 类型检查"
( cd "${SRC_DIR}" && npm run typecheck )

echo "==> 单元测试"
( cd "${SRC_DIR}" && npm test -- --testTimeout=15000 )

echo "==> 生产构建"
( cd "${SRC_DIR}" && npm run build )

echo "==> 生成应用图标（取上游 artwork）"
python3 "${HERE}/scripts/make-icons.py" \
    --source "${SRC_DIR}/public/icons/icon-512.png" \
    --fpk-dir "${HERE}/fpk"

echo "==> 组装 standalone"
bash "${HERE}/scripts/make-standalone.sh" "${SRC_DIR}" "${WORK}/out/libretv-standalone.tgz"

echo "==> 打包 fpk"
python3 "${HERE}/scripts/build-fpk.py" \
    --fpk-dir "${HERE}/fpk" \
    --standalone "${WORK}/out/libretv-standalone.tgz" \
    --app-version "${APP_VERSION}" \
    --upstream-tag "${UPSTREAM_TAG}" \
    --out "${WORK}/out/libretv-${APP_VERSION}-all.fpk"

echo "==> 校验 fpk"
python3 "${HERE}/scripts/verify-fpk.py" "${WORK}/out/libretv-${APP_VERSION}-all.fpk" "${APP_VERSION}"

ls -lh "${WORK}/out"
echo "==> 自测通过：${WORK}/out/libretv-${APP_VERSION}-all.fpk"
