"""Size checks for user backgrounds and downloaded profile and song assets."""

from contextlib import closing, contextmanager
from io import BytesIO

from PIL import Image

BACKGROUND_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".heic", ".heif"}
MAX_BACKGROUND_BYTES = 5 * 1024**2
MAX_ADMIN_BACKGROUND_BYTES = 10 * 1024**2
MAX_BACKGROUND_PIXELS = 40_000_000
MAX_ASSET_BYTES = 8 * 1024**2
MAX_ASSET_PIXELS = 8_000_000


def read_asset(response, *, max_bytes=MAX_ASSET_BYTES) -> bytes:
    """Bound the actual response even for chunked and compressed transfers."""
    response.raise_for_status()
    with BytesIO() as content:
        for chunk in response.iter_content(chunk_size=64 * 1024):
            if content.tell() + len(chunk) > max_bytes:
                raise ValueError("Image download exceeds the byte limit")
            content.write(chunk)
        return content.getvalue()


@contextmanager
def open_image(source, *, max_pixels=MAX_ASSET_PIXELS):
    try:
        with closing(Image.open(source)) as image:
            if min(image.size) < 1 or image.width * image.height > max_pixels:
                raise ValueError("Image dimensions exceed the pixel limit")
            yield image
    except Image.DecompressionBombError as exc:
        raise ValueError("Image dimensions exceed the pixel limit") from exc


@contextmanager
def open_background(data):
    try:
        from pillow_heif import register_heif_opener
    except ImportError:
        pass
    else:
        register_heif_opener()
    with BytesIO(data) as buffer, open_image(buffer, max_pixels=MAX_BACKGROUND_PIXELS) as image:
        image.load()
        yield image
