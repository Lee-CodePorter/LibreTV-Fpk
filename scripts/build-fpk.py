#!/usr/bin/env python3
"""把 LibreTV 的 Next.js standalone 产物打成飞牛 fnOS 原生 .fpk 应用包。

用法（CI 与本地通用）：

    python3 scripts/build-fpk.py \
        --fpk-dir ./fpk \
        --standalone ./out/libretv-standalone.tgz \
        --app-version 2.24.4 \
        --upstream-tag v2.24.4 \
        --out ./out/libretv-2.24.4-all.fpk

--fpk-dir        应用包骨架目录（manifest / cmd / config / wizard / ICON*.PNG / app）
--standalone     Next.js standalone 目录打成的 tar.gz（含 server.js、.next/、public/）
--app-version    写入 manifest 的版本号（通常取上游 package.json 的 version）
--upstream-tag   上游 Tag，仅用于生成 changelog 文案
--out            输出的 .fpk 路径
"""

from __future__ import annotations

import argparse
import io
import os
import re
import sys
import tarfile
import time


def add_bytes(tf: tarfile.TarFile, arcname: str, data: bytes, mode: int, mtime: int) -> None:
    ti = tarfile.TarInfo(name=arcname)
    ti.size = len(data)
    ti.mode = mode
    ti.mtime = mtime
    ti.uid = ti.gid = 0
    ti.uname = ti.gname = "root"
    ti.type = tarfile.REGTYPE
    tf.addfile(ti, io.BytesIO(data))


def add_dir(tf: tarfile.TarFile, arcname: str, mtime: int) -> None:
    ti = tarfile.TarInfo(name=arcname)
    ti.mode = 0o755
    ti.mtime = mtime
    ti.uid = ti.gid = 0
    ti.uname = ti.gname = "root"
    ti.type = tarfile.DIRTYPE
    tf.addfile(ti)


def read_lf(path: str) -> bytes:
    """读取文本并强制 LF：fnOS 的 bash 脚本带 CRLF 会直接 `$'\\r': command not found`。"""
    with open(path, "rb") as f:
        return f.read().replace(b"\r\n", b"\n")


def read_bin(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()


def render_manifest(raw: bytes, app_version: str, upstream_tag: str) -> bytes:
    """覆盖 version，并把 changelog 换成「基于上游该版本自动构建」的说明。"""
    text = raw.decode("utf-8")
    text = re.sub(r"(?m)^version\s*=.*$", f"version                    = {app_version}", text)
    changelog = (
        f"v{app_version}：由 GitHub Actions 自动构建。基于上游 LibreSpark/LibreTV "
        f"{upstream_tag or 'v' + app_version} 源码，重放飞牛统一网关子路径适配与稳定性修复补丁后，"
        f"以 Next.js standalone 产物封装为飞牛 fnOS 原生应用（x86_64 / ARM64 通用）。"
    )
    if re.search(r"(?m)^changelog\s*=", text):
        text = re.sub(r"(?m)^changelog\s*=.*$", "changelog                  = " + changelog, text)
    else:
        text = text.rstrip("\n") + "\n" + "changelog                  = " + changelog + "\n"
    return text.encode("utf-8")


def ensure_dir_factory(tf: tarfile.TarFile, seen: set[str]):
    def ensure_dir(d: str) -> None:
        cur = ""
        for part in d.strip("/").split("/"):
            if not part:
                continue
            cur = f"{cur}/{part}" if cur else part
            if cur not in seen:
                seen.add(cur)
                add_dir(tf, cur, int(time.time()))

    return ensure_dir


def build_app_tgz(fpk_dir: str, standalone_tar: str, now: int) -> bytes:
    """内层 app.tgz：ui/（桌面入口与图标）+ server/（standalone 产物 + 网关启动器）。"""
    buf = io.BytesIO()
    seen: set[str] = set()

    with tarfile.open(fileobj=buf, mode="w:gz", format=tarfile.PAX_FORMAT) as out_tf:
        ensure_dir = ensure_dir_factory(out_tf, seen)

        ensure_dir("ui/images")
        add_bytes(out_tf, "ui/config", read_lf(os.path.join(fpk_dir, "app", "ui", "config")), 0o644, now)
        for icon in ("icon_64.png", "icon_256.png"):
            src = os.path.join(fpk_dir, "app", "ui", "images", icon)
            if os.path.exists(src):
                add_bytes(out_tf, f"ui/images/{icon}", read_bin(src), 0o644, now)

        ensure_dir("server")
        add_bytes(
            out_tf,
            "server/start.mjs",
            read_lf(os.path.join(fpk_dir, "app", "server", "start.mjs")),
            0o755,
            now,
        )

        with tarfile.open(standalone_tar, "r:gz") as src_tf:
            for m in src_tf.getmembers():
                rel = m.name
                while rel.startswith("./"):
                    rel = rel[2:]
                rel = rel.lstrip("/").rstrip("/")
                if not rel:
                    continue
                # 运行期 .next/cache 会被 main 脚本软链接到用户选择的数据目录
                if rel == ".next/cache" or rel.startswith(".next/cache/"):
                    continue
                rel = rel.replace("\\", "/")
                arc = f"server/{rel}"
                if m.isdir():
                    ensure_dir(arc)
                elif m.isfile():
                    parent = os.path.dirname(arc)
                    if parent:
                        ensure_dir(parent)
                    fobj = src_tf.extractfile(m)
                    data = fobj.read() if fobj else b""
                    mode = 0o755 if (m.mode & 0o111) else 0o644
                    add_bytes(out_tf, arc, data, mode, int(m.mtime) or now)
                elif m.issym():
                    parent = os.path.dirname(arc)
                    if parent:
                        ensure_dir(parent)
                    ti = tarfile.TarInfo(name=arc)
                    ti.type = tarfile.SYMTYPE
                    ti.linkname = m.linkname
                    ti.mode = 0o777
                    ti.mtime = int(m.mtime) or now
                    ti.uid = ti.gid = 0
                    ti.uname = ti.gname = "root"
                    out_tf.addfile(ti)

    return buf.getvalue()


def build_fpk(fpk_dir: str, app_tgz: bytes, out_path: str, now: int, app_version: str, upstream_tag: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    tmp_path = out_path + ".tmp"

    with tarfile.open(tmp_path, "w:gz", format=tarfile.USTAR_FORMAT) as fpk:
        add_bytes(fpk, "app.tgz", app_tgz, 0o644, now)

        add_dir(fpk, "cmd", now)
        for fname in sorted(os.listdir(os.path.join(fpk_dir, "cmd"))):
            fpath = os.path.join(fpk_dir, "cmd", fname)
            if os.path.isfile(fpath):
                add_bytes(fpk, f"cmd/{fname}", read_lf(fpath), 0o755, now)

        add_dir(fpk, "config", now)
        for fname in sorted(os.listdir(os.path.join(fpk_dir, "config"))):
            fpath = os.path.join(fpk_dir, "config", fname)
            if os.path.isfile(fpath):
                add_bytes(fpk, f"config/{fname}", read_lf(fpath), 0o644, now)

        add_bytes(fpk, "ICON.PNG", read_bin(os.path.join(fpk_dir, "ICON.PNG")), 0o644, now)
        add_bytes(fpk, "ICON_256.PNG", read_bin(os.path.join(fpk_dir, "ICON_256.PNG")), 0o644, now)
        add_bytes(
            fpk,
            "manifest",
            render_manifest(read_lf(os.path.join(fpk_dir, "manifest")), app_version, upstream_tag),
            0o644,
            now,
        )

        add_dir(fpk, "wizard", now)
        for fname in sorted(os.listdir(os.path.join(fpk_dir, "wizard"))):
            fpath = os.path.join(fpk_dir, "wizard", fname)
            if os.path.isfile(fpath):
                add_bytes(fpk, f"wizard/{fname}", read_lf(fpath), 0o644, now)

    os.replace(tmp_path, out_path)


def main() -> int:
    ap = argparse.ArgumentParser(description="Build fnOS .fpk for LibreTV")
    ap.add_argument("--fpk-dir", required=True, help="应用包骨架目录")
    ap.add_argument("--standalone", required=True, help="Next.js standalone tar.gz")
    ap.add_argument("--out", required=True, help="输出 .fpk 路径")
    ap.add_argument("--app-version", default="", help="写入 manifest 的版本号")
    ap.add_argument("--upstream-tag", default="", help="上游 Tag，用于 changelog")
    args = ap.parse_args()

    for p in (args.fpk_dir, args.standalone):
        if not os.path.exists(p):
            print(f"[build-fpk] 缺少路径：{p}", file=sys.stderr)
            return 1

    version = args.app_version.strip() or "0.0.0"
    tag = args.upstream_tag.strip() or f"v{version}"
    now = int(time.time())

    print(f"[build-fpk] 版本 {version}（上游 {tag}）")
    app_tgz = build_app_tgz(args.fpk_dir, args.standalone, now)
    print(f"[build-fpk] 内层 app.tgz：{len(app_tgz):,} 字节")
    build_fpk(args.fpk_dir, app_tgz, args.out, now, version, tag)
    print(f"[build-fpk] 输出 {args.out}（{os.path.getsize(args.out):,} 字节）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
