#!/usr/bin/env python3
"""工作流与打包脚本自检（CI 复用或本地手动跑）。

用法：
    python3 scripts/validate-workflow.py            # 校验 workflow YAML 结构
    python3 scripts/validate-workflow.py --strict   # 同时校验 fpk 骨架完整性

需要 PyYAML（`pip install pyyaml`）；缺少时跳过 YAML 部分并给出提示。
"""

from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORKFLOW = os.path.join(ROOT, ".github", "workflows", "build-fpk.yml")

REQUIRED_STEPS = [
    "解析上游版本",
    "判断该版本是否已构建",
    "Clone 上游源码",
    "应用飞牛适配补丁",
    "Next.js 生产构建",
    "生成应用图标",
    "打包 fpk",
    "发布 Release",
]

# 图标（ICON.PNG / ICON_256.PNG / app/ui/images/*）不入库，由 make-icons.py 在构建期生成
REQUIRED_FPK_FILES = [
    "manifest",
    "config/privilege",
    "config/resource",
    "cmd/main",
    "cmd/lib_config.sh",
    "cmd/install_callback",
    "cmd/config_callback",
    "cmd/upgrade_callback",
    "cmd/uninstall_init",
    "cmd/uninstall_callback",
    "cmd/install_init",
    "cmd/config_init",
    "cmd/upgrade_init",
    "wizard/install",
    "wizard/config",
    "wizard/upgrade",
    "app/ui/config",
    "app/server/start.mjs",
]

REQUIRED_SCRIPTS = [
    "scripts/build-fpk.py",
    "scripts/make-standalone.sh",
    "scripts/make-icons.py",
    "scripts/verify-fpk.py",
]


def check_yaml() -> bool:
    try:
        import yaml
    except ImportError:
        print("[validate] 未安装 PyYAML，跳过 YAML 结构校验（pip install pyyaml）")
        return True

    with open(WORKFLOW, encoding="utf-8") as f:
        doc = yaml.safe_load(f)

    build = doc["jobs"]["build"]
    steps = [s.get("name", "") for s in build["steps"]]
    missing = [s for s in REQUIRED_STEPS if s not in steps]
    if missing:
        print(f"[validate] workflow 缺少步骤：{missing}")
        return False

    triggers = doc.get("on") or doc.get(True)
    if not isinstance(triggers, dict):
        print("[validate] workflow 缺少 on 触发定义")
        return False
    for key in ("schedule", "workflow_dispatch"):
        if key not in triggers:
            print(f"[validate] workflow 缺少触发方式：{key}")
            return False

    print(f"[validate] workflow OK：{len(steps)} 个步骤，触发 {sorted(triggers)}")
    return True


def check_fpk() -> bool:
    fpk_dir = os.path.join(ROOT, "fpk")
    missing = [p for p in REQUIRED_FPK_FILES if not os.path.exists(os.path.join(fpk_dir, p))]
    if missing:
        print(f"[validate] fpk 骨架缺少文件：{missing}")
        return False

    missing_scripts = [p for p in REQUIRED_SCRIPTS if not os.path.exists(os.path.join(ROOT, p))]
    if missing_scripts:
        print(f"[validate] 缺少构建脚本：{missing_scripts}")
        return False

    manifest = open(os.path.join(fpk_dir, "manifest"), encoding="utf-8").read()
    for needle in ("appname", "platform                   = all", "desktop_applaunchname"):
        if needle not in manifest:
            print(f"[validate] manifest 缺少字段：{needle}")
            return False

    ui = open(os.path.join(fpk_dir, "app", "ui", "config"), encoding="utf-8").read()
    if "/app/libretv" not in ui:
        print("[validate] ui/config 未声明 /app/libretv 统一网关路径")
        return False

    print(f"[validate] fpk 骨架 OK：{len(REQUIRED_FPK_FILES)} 个关键文件 + {len(REQUIRED_SCRIPTS)} 个构建脚本")
    return True


def main() -> int:
    ok = check_yaml()
    if "--strict" in sys.argv:
        ok = check_fpk() and ok
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
