"""Initialize the pinned PaddleX runtime with local model files only."""

import importlib
from unittest.mock import patch


def load_paddleocr():
    from requests import ConnectionError, Session

    def deny_download(*args, **kwargs):
        raise ConnectionError("Balance2026 uses bundled OCR models")

    # PaddleX 3.3.10 builds its model-host list at import time, even with
    # cached weights. Reject those probes before they reach the network.
    # It retains an empty remote-host list and reads its local cache normally.
    with patch.object(Session, "request", deny_download):
        return importlib.import_module("paddleocr")
