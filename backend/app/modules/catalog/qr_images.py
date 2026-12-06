from io import BytesIO

import resvg_py
import segno
import zxingcpp
from PIL import Image


QR_IMAGE_STANDARD = "v8-h"
MIN_QR_VERSION = 8
QR_ERROR_LEVEL = "H"
QR_QUIET_ZONE = 4


class QrDecodeError(ValueError):
    def __init__(self, file_format: str):
        super().__init__(file_format)
        self.file_format = file_format


def encode_qr(url: str) -> dict[str, bytes]:
    try:
        qr = segno.make_qr(url, version=MIN_QR_VERSION, error=QR_ERROR_LEVEL, encoding="utf-8")
    except segno.DataOverflowError:
        qr = segno.make_qr(url, error=QR_ERROR_LEVEL, encoding="utf-8")
    images = {}
    for file_format in ("png", "svg"):
        buffer = BytesIO()
        qr.save(buffer, kind=file_format, scale=10, border=QR_QUIET_ZONE, dark="#000", light="#fff")
        images[file_format] = buffer.getvalue()
    return images


def verify_qr(file_format: str, image: bytes, expected_url: str) -> int:
    try:
        pixels = resvg_py.svg_to_bytes(svg_string=image.decode("utf-8"), skip_system_fonts=True) if file_format == "svg" else image
        with Image.open(BytesIO(pixels)) as bitmap:
            matches = zxingcpp.read_barcodes(bitmap.convert("L"), formats=zxingcpp.BarcodeFormat.QRCode)
    except (ValueError, OSError, RuntimeError) as error:
        raise QrDecodeError(file_format) from error
    if len(matches) != 1:
        raise QrDecodeError(file_format)
    match = matches[0]
    version = (match.extra or {}).get("Version", "")
    if (
        match.bytes != expected_url.encode("utf-8")
        or match.ec_level != QR_ERROR_LEVEL
        or not str(version).isdecimal()
        or int(version) < MIN_QR_VERSION
    ):
        raise QrDecodeError(file_format)
    return int(version)
