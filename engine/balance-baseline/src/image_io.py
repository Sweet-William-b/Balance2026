"""Unicode-safe evidence image writes on Windows; image pixels are unchanged."""
from pathlib import Path


def write_image(path, image):
    import cv2
    path = Path(path)
    ok, encoded = cv2.imencode(path.suffix, image)
    if not ok:
        raise OSError(f'Cannot encode evidence image: {path}')
    path.write_bytes(encoded.tobytes())
