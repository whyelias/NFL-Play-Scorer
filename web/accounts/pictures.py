"""Uploaded pictures, for profiles and plays. An upload is never stored or shown as it
came: it's opened, made smaller and saved again, which drops anything hidden in the file and
the location phones add to photos."""
from __future__ import annotations

import threading
from io import BytesIO
from typing import NamedTuple

from PIL import Image, ImageOps

SIZE = 256  # profile pictures
PLAY_SIZE = 1600
FORMATS = ("JPEG", "PNG", "WEBP", "GIF")
_slot = threading.Lock()  # one at a time: a big photo needs a lot of memory


class BadPicture(ValueError):
    pass


class Picture(NamedTuple):
    data: bytes  # WebP
    width: int
    height: int


def _open(upload, size: int) -> Image.Image:
    """The picture, turned the right way up. `size` is how many
    pixels are needed: JPEGs are opened reduced, so phone photos are fine."""
    with Image.open(upload, formats=FORMATS) as image:
        width, height = image.size
        if width * height > (60_000_000 if image.format == "JPEG" else 16_000_000):
            raise BadPicture("That picture has too many pixels. Try a smaller one.")
        image.draft("RGB", (size * 2, size * 2))
        return ImageOps.exif_transpose(image).convert("RGBA")


def _on_white(image: Image.Image) -> Image.Image:
    flat = Image.new("RGB", image.size, "white")
    flat.paste(image, mask=image.getchannel("A"))
    return flat


def _webp(image: Image.Image, **options) -> bytes:
    out = BytesIO()
    image.save(out, "WEBP", **options)
    return out.getvalue()


def _safely(work):
    with _slot:
        try:
            return work()
        except BadPicture:
            raise
        except Exception:  # damaged files fail in many different ways
            raise BadPicture("That file couldn't be read. Use a JPEG, PNG, WebP or GIF picture.") from None


def shrink(upload) -> bytes:
    """A square profile picture."""
    return _safely(lambda: _webp(_on_white(ImageOps.fit(_open(upload, SIZE), (SIZE, SIZE))), quality=82))


def fit_within(upload, size: int = PLAY_SIZE) -> Picture:
    """A whole picture for a play, no larger than `size` either way."""
    def work():
        image = _open(upload, size)
        image.thumbnail((size, size), Image.Resampling.LANCZOS)
        image = _on_white(image)
        # Drawings are smaller and sharper lossless, photos aren't.
        data = min(_webp(image, lossless=True), _webp(image, quality=88), key=len)
        return Picture(data, *image.size)
    return _safely(work)
