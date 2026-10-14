"""Serialize OCR/geometry evidence without losing NumPy numeric types."""
import json
import numpy as np


def numpy_json_default(value):
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, np.ndarray):
        return value.tolist()
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def dumps(value, **kwargs):
    kwargs.setdefault("default", numpy_json_default)
    kwargs.setdefault("allow_nan", False)
    return json.dumps(value, **kwargs)
