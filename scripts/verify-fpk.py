#!/usr/bin/env python3
"""校验生成的 .fpk 是否满足飞牛 fnOS 安装要求。

用法：
    python3 scripts/verify-fpk.py <fpk 路径> [期望版本号]

检查项：
- 外层必需文件（manifest / cmd / config / wizard / 图标 / app.tgz）齐全
- manifest 的 appname、version、platform 正确
- cmd/* 脚本为 LF 行尾且带可执行位（CRLF 会让 fnOS 执行时报 `$'\\r': command not found`）
- config/privilege、config/resource、wizard/* 是合法 JSON
- 内层 app.tgz 含 server/server.js、网关启动器 start.mjs 与桌面入口 ui/config
"""

from __future__ import annotations

import io
import json
import sys
import tarfile

OUTER_REQUIRED = [
    "manifest",
    "app.tgz",
    "ICON.PNG",
    "ICON_256.PNG",
    "config/privilege",
    "config/resource",
]
INNER_REQUIRED = [
    "server/server.js",
    "server/start.mjs",
    "server/public/icons/icon-192.png",
    "ui/config",
    "ui/images/icon_64.png",
    "ui/images/icon_256.png",
]


def fail(msg: str) -> None:
    print(f"[verify-fpk] 失败：{msg}", file=sys.stderr)
    raise SystemExit(1)


def main() -> int:
    if len(sys.argv) < 2:
        fail("用法: verify-fpk.py <fpk 路径> [期望版本号]")
    path = sys.argv[1]
    expect_version = sys.argv[2] if len(sys.argv) > 2 else ""

    with tarfile.open(path, "r:gz") as tf:
        members = {m.name: m for m in tf.getmembers()}
        for req in OUTER_REQUIRED:
            if req not in members:
                fail(f"外层缺少 {req}")

        manifest = tf.extractfile("manifest").read().decode("utf-8")
        if "appname                    = libretv" not in manifest:
            fail("manifest 的 appname 不是 libretv")
        if "platform                   = all" not in manifest:
            fail("manifest 的 platform 不是 all（x86_64 / ARM64 通用）")
        if expect_version:
            want = f"version                    = {expect_version}"
            if want not in manifest:
                fail(f"manifest 版本不含 {expect_version}")

        for name in ("config/privilege", "config/resource"):
            json.loads(tf.extractfile(name).read().decode("utf-8"))
        for name in ("wizard/install", "wizard/config", "wizard/upgrade"):
            if name in members:
                json.loads(tf.extractfile(name).read().decode("utf-8"))

        cmd_files = [n for n in members if n.startswith("cmd/") and members[n].isfile()]
        if not cmd_files:
            fail("cmd/ 下没有任何脚本")
        for name in cmd_files:
            m = members[name]
            if not (m.mode & 0o111):
                fail(f"{name} 缺少可执行位")
            body = tf.extractfile(name).read()
            if b"\r" in body:
                fail(f"{name} 含 CR，会被 fnOS 执行成语法错误")

        app_data = tf.extractfile("app.tgz").read()

    with tarfile.open(fileobj=io.BytesIO(app_data), mode="r:gz") as atf:
        inner = {m.name for m in atf.getmembers()}
        for req in INNER_REQUIRED:
            if req not in inner:
                fail(f"app.tgz 缺少 {req}")
        ui = atf.extractfile("ui/config").read().decode("utf-8")
        if "/app/libretv" not in ui:
            fail("ui/config 未声明统一网关路径 /app/libretv")
        start = atf.extractfile("server/start.mjs").read().decode("utf-8")
        if "SOCKET_PATH" not in start or "PORT: SOCKET_PATH" not in start:
            fail("server/start.mjs 未以 Unix Socket 方式启动（无 TCP 端口）")

    print(f"[verify-fpk] 通过：{path}（外层 {len(OUTER_REQUIRED)} 项 / cmd {len(cmd_files)} 个脚本 / 内层 {len(INNER_REQUIRED)} 项）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
