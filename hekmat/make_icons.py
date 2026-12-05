#!/usr/bin/env python3
"""Render HekmatDesk icons from hekmat/assets/*.svg into hekmat/overlay/.

hekmat/overlay/ mirrors repository paths; apply_branding.py copies it over the tree.
Needs rsvg-convert (brew install librsvg) and Pillow. Run on macOS (iconutil, Avenir Next font).
"""
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
A = ROOT / "hekmat" / "assets"
O = ROOT / "hekmat" / "overlay"


def svg(src, out, w=None, h=None):
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    args = ["rsvg-convert", str(src), "-o", str(out)]
    if w:
        args += ["-w", str(w)]
    if h:
        args += ["-h", str(h)]
    subprocess.run(args, check=True, cwd=A)
    return out


def padded(src_png, size, content):
    """Center src scaled to `content` px on a transparent size x size canvas (macOS icon grid)."""
    im = Image.open(src_png).convert("RGBA").resize((content, content), Image.LANCZOS)
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    off = (size - content) // 2
    canvas.paste(im, (off, off), im)
    return canvas


def main():
    if O.exists():
        shutil.rmtree(O)
    tmp = Path(tempfile.mkdtemp())
    big = svg(A / "icon.svg", tmp / "icon-1024.png", w=1024)
    full = Image.open(big).convert("RGBA")

    def png(rel, size, im=full):
        p = O / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        im.resize((size, size), Image.LANCZOS).save(p)

    # generic icons
    png("res/icon.png", 1024)
    png("res/32x32.png", 32)
    png("res/64x64.png", 64)
    png("res/128x128.png", 128)
    png("res/128x128@2x.png", 256)
    png("flutter/assets/icon.png", 256)
    for rel in ("res/logo.svg", "res/scalable.svg", "flutter/assets/icon.svg"):
        (O / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(A / "icon.svg", O / rel)

    # Windows .ico (app, installer, tray)
    ico_sizes = [(s, s) for s in (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)]
    for rel in ("res/icon.ico", "flutter/windows/runner/resources/app_icon.ico"):
        (O / rel).parent.mkdir(parents=True, exist_ok=True)
        full.save(O / rel, sizes=ico_sizes)
    full.save(O / "res/tray-icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48)])

    # macOS: padded app icon + icns, monochrome tray template images
    mac = padded(big, 1024, 824)
    mac.save(O / "res/mac-icon.png")
    iconset = tmp / "AppIcon.iconset"
    iconset.mkdir()
    for s in (16, 32, 128, 256, 512):
        mac.resize((s, s), Image.LANCZOS).save(iconset / f"icon_{s}x{s}.png")
        mac.resize((s * 2, s * 2), Image.LANCZOS).save(iconset / f"icon_{s}x{s}@2x.png")
    (O / "flutter/macos/Runner").mkdir(parents=True, exist_ok=True)
    subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o",
                    str(O / "flutter/macos/Runner/AppIcon.icns")], check=True)
    # mac-tray-dark-x2 is dark ink (for light menu bars), mac-tray-light-x2 is white ink
    svg(A / "glyph-black.svg", O / "res/mac-tray-dark-x2.png", w=60, h=60)
    svg(A / "glyph-white.svg", O / "res/mac-tray-light-x2.png", w=48, h=48)

    # Android
    fg = svg(A / "android-foreground.svg", tmp / "fg.png", w=432)
    fg_im = Image.open(fg).convert("RGBA")
    stat = Image.open(svg(A / "glyph-white.svg", tmp / "stat.png", w=96)).convert("RGBA")
    round_im = Image.open(svg(A / "icon-round.svg", tmp / "round.png", w=192)).convert("RGBA")
    for d, m in {"mdpi": 1, "hdpi": 1.5, "xhdpi": 2, "xxhdpi": 3, "xxxhdpi": 4}.items():
        base = f"flutter/android/app/src/main/res/mipmap-{d}/"
        png(base + "ic_launcher.png", int(48 * m))
        png(base + "ic_launcher_round.png", int(48 * m), round_im)
        png(base + "ic_launcher_foreground.png", int(108 * m), fg_im)
        png(base + "ic_stat_logo.png", int(24 * m), stat)
    bgxml = O / "flutter/android/app/src/main/res/values/ic_launcher_background.xml"
    bgxml.parent.mkdir(parents=True, exist_ok=True)
    bgxml.write_text('<?xml version="1.0" encoding="utf-8"?>\n<resources>\n'
                     '    <color name="ic_launcher_background">#1450B8</color>\n</resources>\n')

    # in-app logo (max 300x60 shown; render at 2x)
    for name in ("logo", "logo_light", "logo_dark"):
        src = A / ("logo_dark.svg" if name == "logo_dark" else "logo_light.svg")
        svg(src, O / f"flutter/assets/{name}.png", h=120)

    shutil.rmtree(tmp)
    print("icons written to", O)


if __name__ == "__main__":
    main()
