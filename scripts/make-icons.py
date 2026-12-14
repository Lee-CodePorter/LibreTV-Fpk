#!/usr/bin/env python3
"""从上游 LibreTV 官方 artwork 生成飞牛 FPK 需要的应用图标。

为什么不在仓库里直接放 PNG：
- 仓库保持纯文本，便于任何环境 clone / 提交（二进制走 MCP 或 git 都更麻烦）；
- 图标跟随上游品牌更新，上游换 logo 后自动生效，无需手工替换。

用法：
    python3 scripts/make-icons.py --source upstream/public/icons/icon-512.png --fpk-dir ./fpk

产物：
    fpk/ICON.PNG                        64x64   （fnOS 桌面小图标）
    fpk/ICON_256.PNG                    256x256 （fnOS 应用中心大图标）
    fpk/app/ui/images/icon_64.png       64x64
    fpk/app/ui/images/icon_256.png      256x256

需要 Pillow：`pip install pillow`。上游 artwork 缺失时会用内置兜底图标。
"""

from __future__ import annotations

import argparse
import os
import sys

SIZES = (64, 256)


def load_pillow():
    try:
        from PIL import Image, ImageDraw, ImageFont  # noqa: F401
    except ImportError:
        print("[make-icons] 需要 Pillow：pip install pillow", file=sys.stderr)
        raise SystemExit(1)
    from PIL import Image, ImageDraw, ImageFont

    return Image, ImageDraw, ImageFont


def fallback_artwork(size: int = 512):
    """上游图标缺失时的兜底：蓝青渐变圆角方块 + LTV 字样。"""
    Image, ImageDraw, ImageFont = load_pillow()
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    radius = int(size * 0.22)
    for y in range(size):
        t = y / max(1, size - 1)
        color = (
            int(18 + (6 - 18) * t),
            int(72 + (168 - 72) * t),
            int(196 + (214 - 196) * t),
            255,
        )
        draw.rectangle([0, y, size, y + 1], fill=color)
    # 圆角遮罩
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, fill=255)
    img.putalpha(mask)

    text = "LTV"
    try:
        font = ImageFont.load_default(size=int(size * 0.34))
    except TypeError:  # Pillow < 10.1 的 load_default 不接受 size
        font = ImageFont.load_default()
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    draw.text(((size - tw) / 2 - bbox[0], (size - th) / 2 - bbox[1]), text, font=font, fill=(255, 255, 255, 255))
    return img


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate fnOS fpk icons from upstream artwork")
    ap.add_argument("--source", default="", help="上游 artwork（通常是 public/icons/icon-512.png）")
    ap.add_argument("--fpk-dir", required=True, help="fpk 骨架目录")
    args = ap.parse_args()

    Image, _, _ = load_pillow()

    base = None
    if args.source and os.path.exists(args.source):
        try:
            base = Image.open(args.source).convert("RGBA")
            print(f"[make-icons] 使用上游 artwork：{args.source}（{base.width}x{base.height}）")
        except Exception as exc:  # noqa: BLE001
            print(f"[make-icons] 读取上游图标失败（{exc}），改用兜底图标", file=sys.stderr)
    else:
        print("[make-icons] 未找到上游 artwork，使用兜底图标", file=sys.stderr)

    if base is None:
        base = fallback_artwork()

    ui_dir = os.path.join(args.fpk_dir, "app", "ui", "images")
    os.makedirs(ui_dir, exist_ok=True)

    for size in SIZES:
        resized = base if base.width == size and base.height == size else base.resize((size, size), Image.LANCZOS)
        # fnOS 约定：根目录大图标用 ICON_256.PNG / ICON.PNG，桌面入口图标走 app/ui/images
        big = os.path.join(args.fpk_dir, f"ICON_{size}.PNG" if size == 256 else "ICON.PNG")
        resized.save(big, format="PNG", optimize=True)
        resized.save(os.path.join(ui_dir, f"icon_{size}.png"), format="PNG", optimize=True)
        print(f"[make-icons] {size}x{size} → {os.path.basename(big)} + app/ui/images/icon_{size}.png")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
