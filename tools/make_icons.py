# -*- coding: utf-8 -*-
"""生成 Mouse-To-Key Mapping 的图标资源（app.ico / on.ico / off.ico）。"""
from __future__ import annotations

import os
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "assets")
os.makedirs(ASSETS, exist_ok=True)

S = 1024  # 超采样画布
FONT_CANDIDATES = [
    r"C:\Windows\Fonts\arialbd.ttf",
    r"C:\Windows\Fonts\segoeuib.ttf",
    r"C:\Windows\Fonts\msyhbd.ttc",
]


def load_font(px: int) -> ImageFont.FreeTypeFont:
    for path in FONT_CANDIDATES:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, px)
            except Exception:
                pass
    return ImageFont.load_default()


def draw_centered_text(img: Image.Image, text: str, font, y_offset: int = 0, fill=(255, 255, 255, 255)):
    tmp = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(tmp)
    bbox = d.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    x = (img.size[0] - tw) // 2 - bbox[0]
    y = (img.size[1] - th) // 2 - bbox[1] + y_offset
    d.text((x, y), text, font=font, fill=fill)
    img.alpha_composite(tmp)


def make_badge(color_top, color_bottom, ring=None) -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    grad = Image.new("RGBA", (S, S))
    gd = ImageDraw.Draw(grad)
    for y in range(S):
        t = y / (S - 1)
        r = int(color_top[0] + (color_bottom[0] - color_top[0]) * t)
        g = int(color_top[1] + (color_bottom[1] - color_top[1]) * t)
        b = int(color_top[2] + (color_bottom[2] - color_top[2]) * t)
        gd.line([(0, y), (S, y)], fill=(r, g, b, 255))
    mask = Image.new("L", (S, S), 0)
    md = ImageDraw.Draw(mask)
    margin = 36
    md.ellipse((margin, margin, S - margin, S - margin), fill=255)
    img.paste(grad, (0, 0), mask)
    if ring:
        rd = ImageDraw.Draw(img)
        rd.ellipse((margin, margin, S - margin, S - margin), outline=ring, width=34)
    draw_centered_text(img, "M", load_font(640), y_offset=-18)
    return img


def make_app_icon() -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    grad = Image.new("RGBA", (S, S))
    gd = ImageDraw.Draw(grad)
    # 深石板色到近黑色渐变
    top, bottom = (30, 41, 59), (8, 13, 24)
    for y in range(S):
        t = y / (S - 1)
        gd.line(
            [(0, y), (S, y)],
            fill=(
                int(top[0] + (bottom[0] - top[0]) * t),
                int(top[1] + (bottom[1] - top[1]) * t),
                int(top[2] + (bottom[2] - top[2]) * t),
                255,
            ),
        )
    mask = Image.new("L", (S, S), 0)
    md = ImageDraw.Draw(mask)
    md.rounded_rectangle((40, 40, S - 40, S - 40), radius=230, fill=255)
    img.paste(grad, (0, 0), mask)

    # 内描边
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((56, 56, S - 56, S - 56), radius=216, outline=(51, 65, 85, 255), width=10)

    draw_centered_text(img, "M", load_font(600), y_offset=-40)

    # 底部绿色状态条
    d.rounded_rectangle((330, 800, 694, 860), radius=30, fill=(34, 197, 94, 255))
    return img


def save_ico(img: Image.Image, path: str, sizes: list[tuple[int, int]]) -> None:
    img.save(path, format="ICO", sizes=sizes)


def main() -> None:
    app = make_app_icon()
    on = make_badge((52, 211, 153), (22, 163, 74), ring=(187, 247, 208, 255))
    off = make_badge((148, 163, 184), (71, 85, 105), ring=(226, 232, 240, 255))

    full_sizes = [(16, 16), (20, 20), (24, 24), (32, 32), (40, 40), (48, 48), (64, 64), (128, 128), (256, 256)]
    small_sizes = [(16, 16), (20, 20), (24, 24), (32, 32), (40, 40), (48, 48), (64, 64)]
    save_ico(app, os.path.join(ASSETS, "app.ico"), full_sizes)
    save_ico(on, os.path.join(ASSETS, "on.ico"), small_sizes)
    save_ico(off, os.path.join(ASSETS, "off.ico"), small_sizes)

    # 预览图（不参与打包，仅用于检查）
    preview = Image.new("RGBA", (820, 280), (241, 245, 249, 255))
    preview.alpha_composite(app.resize((240, 240), Image.Resampling.LANCZOS), (20, 20))
    preview.alpha_composite(on.resize((120, 120), Image.Resampling.LANCZOS), (300, 80))
    preview.alpha_composite(off.resize((120, 120), Image.Resampling.LANCZOS), (450, 80))
    preview.alpha_composite(on.resize((32, 32), Image.Resampling.LANCZOS), (620, 120))
    preview.alpha_composite(off.resize((32, 32), Image.Resampling.LANCZOS), (670, 120))
    preview.alpha_composite(on.resize((16, 16), Image.Resampling.LANCZOS), (730, 128))
    preview.alpha_composite(off.resize((16, 16), Image.Resampling.LANCZOS), (760, 128))
    preview.save(os.path.join(ASSETS, "icon_preview.png"))
    print("icons generated:", sorted(os.listdir(ASSETS)))


if __name__ == "__main__":
    main()