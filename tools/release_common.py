"""Shared, standard-library-only release checks. No network or installation."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

OCR_MODELS = ('PP-OCRv5_mobile_det', 'PP-OCRv5_mobile_rec', 'en_PP-OCRv3_mobile_rec')
WHISPER_FILES = ('model.bin', 'config.json', 'tokenizer.json', 'vocabulary.txt')
RUNTIME_MODULES = ('paddle', 'paddleocr', 'faster_whisper', 'cv2', 'yaml',
                   'pypdfium2', 'tkinter', 'segno')


def digest(path: Path) -> str:
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(chunk)
    return value.hexdigest()


def model_paths(root: Path) -> list[Path]:
    paths = []
    for name in OCR_MODELS:
        folder = root / 'engine/.cache/paddlex/official_models' / name
        paths.extend(folder / item for item in ('inference.json', 'inference.pdiparams', 'inference.yml'))
    paths.extend(root / 'engine/balance-baseline/models/faster-whisper-small' / item for item in WHISPER_FILES)
    return paths


def missing_assets(root: Path) -> list[str]:
    required = [root / 'app-ui/server.py', root / 'app-ui/ui/index.html',
                root / 'tools/ffmpeg/ffmpeg.exe', root / 'tools/ffmpeg/ffprobe.exe', *model_paths(root)]
    return [p.relative_to(root).as_posix() for p in required if not p.is_file() or p.stat().st_size == 0]


def verify_manifest(root: Path, *, full: bool = False) -> list[str]:
    manifest = root / 'release-manifest.json'
    if not manifest.is_file():
        return []  # Source checkouts have no release manifest.
    data = json.loads(manifest.read_text(encoding='utf-8'))
    failures = []
    critical_models = {p.relative_to(root).as_posix() for p in model_paths(root)}
    for item in data['files']:
        path = (root / item['path']).resolve()
        if not path.is_relative_to(root.resolve()):
            raise ValueError('Manifest path escapes package directory')
        if not path.is_file() or path.stat().st_size != item['bytes']:
            failures.append(item['path'])
        elif (full or item['path'] in critical_models) and digest(path) != item['sha256']:
            failures.append(item['path'])
    return failures
