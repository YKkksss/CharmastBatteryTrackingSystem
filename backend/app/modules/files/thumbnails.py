from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps

from app.config import CosSettings
from app.modules.files.storage import materialize_blob


@lru_cache(maxsize=128)
def image_thumbnail(root: Path, key: str, size: int, *, backend: str, cos: CosSettings | None) -> bytes:
    with materialize_blob(root, key, size, backend=backend, cos=cos) as path, Image.open(path) as image:
        with ImageOps.exif_transpose(image).convert("RGBA") as cleaned:
            cleaned.thumbnail((160, 160), Image.Resampling.LANCZOS)
            cleaned.info.clear()
            output = BytesIO()
            cleaned.save(output, format="PNG")
            return output.getvalue()
