"""Draws the Fisch Macro app icon (1024 px PNG) and turns it into AppIcon.icns."""
import os
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw, ImageFilter

S = 1024


def draw():
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    # background: rounded square, deep blue at the top to teal at the bottom
    grad = Image.new("RGBA", (S, S))
    gd = ImageDraw.Draw(grad)
    for y in range(S):
        f = y / (S - 1)
        c = (int(18 + 10 * f), int(58 + 120 * f), int(120 + 60 * f), 255)
        gd.line([(0, y), (S, y)], fill=c)
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([40, 40, S - 40, S - 40], radius=220, fill=255)
    im.paste(grad, (0, 0), mask)
    d = ImageDraw.Draw(im)
    # soft light rings (water)
    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    gdr = ImageDraw.Draw(glow)
    for r, a in ((360, 40), (270, 30)):
        gdr.ellipse([S / 2 - r, 640 - r / 3, S / 2 + r, 640 + r / 3], outline=(255, 255, 255, a), width=10)
    im = Image.alpha_composite(im, glow.filter(ImageFilter.GaussianBlur(3)))
    d = ImageDraw.Draw(im)
    # fishing line + hook
    d.line([(560, 40), (560, 240)], fill=(235, 240, 245, 255), width=14)
    d.arc([470, 200, 590, 320], start=270 + 90, end=270 + 360 - 10, fill=(235, 240, 245, 255), width=16)
    # fish: body, tail, eye, fin - warm coral
    body = (255, 140, 90, 255)
    d.ellipse([250, 400, 700, 700], fill=body)
    d.polygon([(660, 550), (850, 420), (800, 550), (850, 690)], fill=body)
    d.polygon([(420, 410), (520, 330), (560, 420)], fill=(255, 170, 120, 255))
    d.ellipse([330, 500, 390, 560], fill=(255, 255, 255, 255))
    d.ellipse([348, 515, 378, 545], fill=(25, 35, 50, 255))
    d.arc([380, 450, 520, 650], start=300, end=60, fill=(230, 105, 65, 255), width=12)
    # little bubbles
    for x, y, r in ((230, 360, 22), (190, 290, 14), (250, 230, 10)):
        d.ellipse([x - r, y - r, x + r, y + r], outline=(255, 255, 255, 200), width=6)
    return im


def make_icns(png_path, icns_path):
    big = Image.open(png_path)
    with tempfile.TemporaryDirectory() as tmp:
        iset = os.path.join(tmp, "AppIcon.iconset")
        os.makedirs(iset)
        for size in (16, 32, 128, 256, 512):
            big.resize((size, size), Image.LANCZOS).save(os.path.join(iset, f"icon_{size}x{size}.png"))
            big.resize((size * 2, size * 2), Image.LANCZOS).save(os.path.join(iset, f"icon_{size}x{size}@2x.png"))
        subprocess.run(["iconutil", "-c", "icns", iset, "-o", icns_path], check=True)


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "."
    png = os.path.join(out, "icon.png")
    draw().save(png)
    make_icns(png, os.path.join(out, "AppIcon.icns"))
    print("icon written to", out)
