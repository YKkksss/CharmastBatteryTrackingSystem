from io import BytesIO

import resvg_py
import segno
import zxingcpp
from PIL import Image


class QrDecodeError(ValueError):
    def __init__(self, file_format: str):
        super().__init__(file_format)
        self.file_format = file_format


def encode_qr(url: str) -> dict[str, bytes]:
    qr = segno.make_qr(url, error="m")
    images = {}
    for file_format in ("png", "svg"):
        buffer = BytesIO()
        qr.save(buffer, kind=file_format, scale=10, border=4, dark="#000", light="#fff")
        images[file_format] = buffer.getvalue()
    return images


def verify_qr(file_format: str, image: bytes, expected_url: str) -> None:
    try:
        pixels = resvg_py.svg_to_bytes(svg_string=image.decode("utf-8"), skip_system_fonts=True) if file_format == "svg" else image
        with Image.open(BytesIO(pixels)) as bitmap:
            matches = zxingcpp.read_barcodes(bitmap.convert("L"), formats=zxingcpp.BarcodeFormat.QRCode)
    except (ValueError, OSError, RuntimeError) as error:
        raise QrDecodeError(file_format) from error
    if len(matches) != 1 or matches[0].bytes != expected_url.encode("utf-8"):
        raise QrDecodeError(file_format)
