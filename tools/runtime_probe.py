"""Executed by the packaged interpreter; used for startup and release QA."""
from __future__ import annotations

import argparse
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--json', type=Path)
    parser.add_argument('--asr-only', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    result = {'python': sys.version.split()[0], 'prefix': sys.prefix,
              'base_prefix': sys.base_prefix, 'sys_path': sys.path, 'checks': {}, 'errors': {}}
    # Match the production pipeline: Paddle/oneDNN and CTranslate2/OpenMP
    # intentionally run in different processes because their native DLLs conflict.
    modules = ('faster_whisper', 'ctranslate2') if args.asr_only else (
        'sqlite3', 'ssl', 'tkinter', 'cv2', 'numpy', 'paddle', 'paddleocr', 'pypdfium2', 'segno')
    for name in modules:
        try:
            if name == 'paddleocr':
                engine = Path(os.environ.get('BALANCE_ENGINE') or Path(__file__).resolve().parents[1] / 'engine')
                sys.path.insert(0, str(engine / 'balance-baseline'))
                try:
                    from src.offline_models import load_paddleocr
                    module = load_paddleocr()
                finally:
                    sys.path.pop(0)
            else:
                module = importlib.import_module(name)
            result['checks'][name] = str(getattr(module, '__file__', 'builtin'))
            if name == 'tkinter':
                # Tcl can be tested without opening a window or requiring user input.
                result['tcl_library'] = module.Tcl().eval('info library')
        except Exception as exc:
            result['errors'][name] = f'{type(exc).__name__}: {exc}'
    try:
        import psutil
        result['native_libraries'] = sorted({m.path for m in psutil.Process().memory_maps()
                                             if m.path.lower().endswith(('.dll', '.pyd'))})
    except Exception as exc:
        result['errors']['native_library_inventory'] = str(exc)
    result['native_extension_origins'] = sorted({str(m.__file__) for m in list(sys.modules.values())
        if m is not None and str(getattr(m, '__file__', '')).lower().endswith('.pyd')})
    if not args.asr_only:
        child = subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', __file__, '--asr-only'],
                               capture_output=True, encoding='utf-8', errors='replace', timeout=90)
        try:
            asr = json.loads(child.stdout.strip().splitlines()[-1])
            result['checks'].update(asr['checks'])
            result['errors'].update(asr['errors'])
            result['native_libraries'] = sorted(set(result.get('native_libraries', []) + asr.get('native_libraries', [])))
            result['native_extension_origins'] = sorted(set(result['native_extension_origins'] + asr.get('native_extension_origins', [])))
            result['asr_isolated'] = True
        except (ValueError, IndexError, KeyError):
            result['errors']['ASR_process'] = child.stderr[-1500:] or f'exit={child.returncode}'
    result['ok'] = not result['errors']
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=True), flush=True)
    return 0 if result['ok'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
