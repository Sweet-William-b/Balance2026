"""Verified local engine cache for native inference libraries requiring ASCII paths."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile

from release_common import digest, model_paths


def prepare_engine(root: Path, explicit_cache: Path | None = None) -> Path:
    if str(root).isascii():
        return root / 'engine'
    manifest = root / 'release-manifest.json'
    if manifest.is_file():
        entries = [item for item in json.loads(manifest.read_text('utf-8'))['files']
                   if item['path'].startswith('engine/')]
    else:
        code = root / 'engine/balance-baseline'
        paths = [p for p in code.rglob('*') if p.is_file() and p.suffix in ('.py', '.yaml')
                 and '__pycache__' not in p.parts and 'models' not in p.parts]
        paths.extend(model_paths(root))
        entries = [{'path': p.relative_to(root).as_posix(), 'bytes': p.stat().st_size,
                    'sha256': digest(p)} for p in sorted(set(paths))]
    required = {'engine/balance-baseline/main.py', 'engine/balance-baseline/config/default.yaml',
                *(p.relative_to(root).as_posix() for p in model_paths(root))}
    if not required.issubset({item['path'] for item in entries}):
        raise RuntimeError('发布清单缺少引擎或模型信息，请重新完整解压')
    key = hashlib.sha256(json.dumps([(x['path'], x['sha256']) for x in entries],
                                    sort_keys=True).encode()).hexdigest()[:24]
    user_key = hashlib.sha256(str(Path.home()).encode()).hexdigest()[:12]
    candidates = [explicit_cache] if explicit_cache else [
        Path(os.environ['LOCALAPPDATA']) / 'Balance2026/engine-cache' if os.environ.get('LOCALAPPDATA') else None,
        Path(os.environ.get('ProgramData', r'C:\ProgramData')) / 'Balance2026/engine-cache' / user_key,
        Path(root.anchor) / 'Balance2026-engine-cache' / user_key,
    ]
    base = None
    for candidate in candidates:
        if candidate is None or not str(candidate.resolve()).isascii():
            continue
        try:
            candidate = candidate.resolve()
            candidate.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryFile(dir=candidate):
                pass
            # MSIX/AppData virtualization may resolve a newly created folder to
            # a different physical path. Canonicalize AFTER the write probe.
            base = candidate.resolve()
            if not str(base).isascii():
                base = None
                continue
            break
        except OSError:
            continue
    if base is None:
        raise RuntimeError('当前模型需要英文路径；请解压至 D:\\Balance2026，或用 --engine-cache 指定可写英文目录')
    print(f'准备本地英文路径识别缓存（仅复制和校验，不下载）：{base / key}', flush=True)
    for item in entries:
        source, target = (root / item['path']).resolve(), (base / key / item['path']).resolve()
        if not source.is_relative_to(root.resolve()) or not target.is_relative_to(base):
            raise RuntimeError(f'引擎缓存路径超出受控目录：{item["path"]}')
        if target.is_file() and target.stat().st_size == item['bytes'] and digest(target) == item['sha256']:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(prefix='.balance-new-', dir=target.parent, delete=False) as stream:
            temporary = Path(stream.name)
        try:
            shutil.copyfile(source, temporary)
            if temporary.stat().st_size != item['bytes'] or digest(temporary) != item['sha256']:
                raise RuntimeError(f'引擎缓存校验失败：{item["path"]}')
            os.replace(temporary, target)
        finally:
            if temporary.exists():
                temporary.unlink()
    return base / key / 'engine'
