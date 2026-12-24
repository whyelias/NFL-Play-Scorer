"""Profile pictures. An upload is never stored or shown as it came: it's opened,
cropped to a square and saved again, which drops anything hidden in the file and
the location phones add to photos."""
from __future__ import annotations

import threading
from io import BytesIO

from PIL import Image, ImageOps

SIZE = 256
FORMATS = ("JPEG", "PNG", "WEBP", "GIF")
_slot = threading.Lock()  # one at a time: a big photo needs a lot of memory


class BadPicture(ValueError):
    pass


def shrink(upload) -> bytes:
    with _slot:
        try:
            with Image.open(upload, formats=FORMATS) as image:
                width, height = image.size
                # JPEGs can be opened at a reduced size, so phone photos are fine.
                if width * height > (60_000_000 if image.format == "JPEG" else 16_000_000):
                    raise BadPicture("That picture has too many pixels. Try a smaller one.")
                image.draft("RGB", (SIZE * 2, SIZE * 2))
                image = ImageOps.exif_transpose(image).convert("RGBA")
                image = ImageOps.fit(image, (SIZE, SIZE))
                flat = Image.new("RGB", image.size, "white")
                flat.paste(image, mask=image.getchannel("A"))
                out = BytesIO()
                flat.save(out, "WEBP", quality=82)
                return out.getvalue()
        except BadPicture:
            raise
        except Exception:  # damaged files fail in many different ways
            raise BadPicture("That file couldn't be read. Use a JPEG, PNG, WebP or GIF picture.") from None
