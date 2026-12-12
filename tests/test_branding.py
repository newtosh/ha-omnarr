"""Marketplace name and the local Home Assistant brand icon."""

from __future__ import annotations

import json
import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DISPLAY_NAME = "Omnarr for Home Assistant"
DISCLAIMER = (
    "> **Unofficial community integration** — not affiliated with or endorsed by "
    "[tamengual/omnarr](https://github.com/tamengual/omnarr)."
)


def _load(path: Path) -> dict:
    return json.loads(path.read_text())


def test_display_name_and_version() -> None:
    """HACS and the integration share the unofficial name; the domain stays omnarr."""
    hacs = _load(ROOT / "hacs.json")
    manifest = _load(ROOT / "custom_components/omnarr/manifest.json")
    version = manifest["version"]
    assert hacs["name"] == DISPLAY_NAME
    assert manifest["name"] == DISPLAY_NAME
    assert manifest["domain"] == "omnarr"
    assert version == "0.3.0"
    const = (ROOT / "custom_components/omnarr/const.py").read_text()
    assert f'VERSION = "{version}"' in const
    readme = (ROOT / "README.md").read_text()
    assert readme.splitlines()[2] == DISCLAIMER
    assert f"?v={version}" in readme
    assert "https://omnarr.example.com/omnarr" in readme
    # hassfest rejects URLs in translation strings, so the example has no scheme.
    for rel in (
        "custom_components/omnarr/strings.json",
        "custom_components/omnarr/translations/en.json",
    ):
        assert "omnarr.example.com/omnarr" in (ROOT / rel).read_text()


def _png_rgba(path: Path) -> tuple[int, int, bytes]:
    data = path.read_bytes()
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    pos = 8
    width = height = None
    idat = bytearray()
    while pos + 12 <= len(data):
        length = int.from_bytes(data[pos : pos + 4], "big")
        kind = data[pos + 4 : pos + 8]
        chunk = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            width, height, bit_depth, color_type = struct.unpack(">IIBB", chunk[:10])
            assert bit_depth == 8 and color_type == 6 and chunk[12] == 0
        elif kind == b"IDAT":
            idat += chunk
        elif kind == b"IEND":
            break
    assert width and height
    raw = zlib.decompress(bytes(idat))
    bpp = 4
    stride = width * bpp
    rows: list[bytearray] = []
    prev = bytearray(stride)
    index = 0
    for _ in range(height):
        filt = raw[index]
        index += 1
        row = bytearray(raw[index : index + stride])
        index += stride
        if filt:
            for x in range(stride):
                left = row[x - bpp] if x >= bpp else 0
                up = prev[x]
                upper_left = prev[x - bpp] if x >= bpp else 0
                if filt == 1:
                    pred = left
                elif filt == 2:
                    pred = up
                elif filt == 3:
                    pred = (left + up) // 2
                else:
                    assert filt == 4
                    estimate = left + up - upper_left
                    nearest = (
                        (left, abs(estimate - left)),
                        (up, abs(estimate - up)),
                        (upper_left, abs(estimate - upper_left)),
                    )
                    pred = min(nearest, key=lambda item: item[1])[0]
                row[x] = (row[x] + pred) & 255
        rows.append(row)
        prev = row
    assert index == len(raw)
    return width, height, b"".join(rows)


def test_brand_icon_dimensions() -> None:
    """HA Marketplace reads brand/icon.png at 256 and the @2x asset at 512."""
    brand = ROOT / "custom_components/omnarr/brand"
    for name, size in (("icon.png", 256), ("icon@2x.png", 512)):
        width, height, pixels = _png_rgba(brand / name)
        assert (width, height) == (size, size)
        assert pixels[3] == 0
        mid = (height // 2 * width + width // 2) * 4
        assert pixels[mid + 3] == 255
