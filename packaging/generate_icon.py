"""Generate a Windows executable/installer icon without binary assets in Git."""
from __future__ import annotations

import argparse
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="build/icons/voxlock.ico")
    args = parser.parse_args()
    from PIL import Image, ImageDraw

    path = Path(args.out)
    path.parent.mkdir(parents=True, exist_ok=True)
    s = 256
    image = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((12, 12, 244, 244), radius=60, fill="#141f2b")
    draw.rounded_rectangle((104, 51, 152, 156), radius=24, fill="#2fdaa0")
    draw.arc((75, 76, 181, 182), 0, 180, fill="#92ffdc", width=12)
    draw.line((75, 112, 75, 129), fill="#92ffdc", width=12)
    draw.line((181, 112, 181, 129), fill="#92ffdc", width=12)
    draw.line((128, 183, 128, 208), fill="#92ffdc", width=12)
    draw.rounded_rectangle((94, 210, 162, 222), radius=6, fill="#92ffdc")
    draw.line((48, 91, 48, 155), fill="#3b6878", width=6)
    draw.line((208, 91, 208, 155), fill="#3b6878", width=6)
    if path.suffix.lower() == ".icns":
        image.resize((1024, 1024), Image.Resampling.LANCZOS).save(path, format="ICNS")
    else:
        image.save(path, format="ICO", sizes=[(16, 16), (24, 24), (32, 32),
                                              (48, 48), (64, 64), (128, 128),
                                              (256, 256)])
    print("Created", path)


if __name__ == "__main__":
    main()
