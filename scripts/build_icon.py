"""Generate multi-size coral Studio Deck icon (assets/voice_memo.ico)."""

from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "voice_memo.ico"


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle(
        [16, 16, 240, 240],
        radius=60,
        fill=(15, 17, 22, 255),
        outline=(45, 50, 62, 255),
        width=10,
    )
    d.ellipse([58, 46, 198, 186], fill=(255, 90, 54, 44))
    d.rounded_rectangle([102, 58, 154, 144], radius=26, fill=(255, 90, 54, 255))
    d.arc([76, 82, 180, 174], start=0, end=180, fill=(242, 244, 248, 255), width=13)
    d.line([(128, 172), (128, 198)], fill=(242, 244, 248, 255), width=13)
    d.line([(98, 198), (158, 198)], fill=(242, 244, 248, 255), width=13)
    img.save(
        OUT,
        format="ICO",
        sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
    )
    print(f"Generated {OUT} ({OUT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
