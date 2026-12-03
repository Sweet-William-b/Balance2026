"""Assemble Windows x64 offline artifacts from a reviewed checkout and local assets.

This tool never installs packages or downloads models. It creates a NEW directory.
The builder needs Git and a working CPython 3.10 x64 environment (with tkinter).
End users need neither Git, Python, pip, Flutter nor Internet access.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import zipfile

from release_common import OCR_MODELS, RUNTIME_MODULES, digest, missing_assets, verify_manifest

ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIRS = {'app-ui', 'engine', 'recognition-api', 'mobile_app', 'docs', 'tools'}
PACKAGING_FILES = ('Start-Web.cmd', 'Start-LAN.cmd', 'tools/release_common.py',
                   'tools/engine_cache.py',
                   'tools/runtime_probe.py', 'tools/offline_launcher.py',
                   'tools/build_offline_release.py', 'tools/verify_offline_release.py',
                   'tools/release_bootstrap.ps1',
                   'tools/test_offline_packaging.py',
                   'engine/balance-baseline/src/cpu_affinity.py',
                   'engine/balance-baseline/src/screen_tracker.py',
                   'engine/balance-baseline/src/image_io.py',
                   'engine/balance-baseline/tests/test_image_io.py',
                   'docs/offline-deployment.md')
CRT_FILES = ('msvcp140.dll', 'msvcp140_1.dll', 'msvcp140_2.dll',
             'msvcp140_atomic_wait.dll', 'msvcp140_codecvt_ids.dll',
             'vcruntime140.dll', 'vcruntime140_1.dll', 'vcruntime140_threads.dll',
             'concrt140.dll', 'vcomp140.dll')
MUTABLE_PARTS = {'.git', '.venv', '__pycache__', '.pytest_cache', '.dart_tool', 'build'}


def git(*args: str) -> str:
    return subprocess.check_output(['git', *args], cwd=ROOT, encoding='utf-8').strip()


def excluded(name: str) -> bool:
    p = Path(name)
    if any(item in MUTABLE_PARTS for item in p.parts):
        return True
    if p.parts[0] == 'video' or any(name.startswith(prefix) for prefix in (
            'app-ui/data/', 'app-ui/runs/', 'app-ui/.cache/', 'engine/.cache/',
            'engine/outputs/', 'engine/balance-baseline/models/',
            'recognition-api/.cache/', 'tools/ffmpeg/', 'release/',
            'mobile_app/tools/fixtures/')):
        return True
    return p.suffix.lower() in ('.db', '.log', '.pyc', '.pyo', '.apk') or name.endswith(('.db-wal', '.db-shm'))


def source_files() -> list[str]:
    names = subprocess.check_output(['git', 'ls-files', '--cached', '-z'],
                                    cwd=ROOT).decode('utf-8').split('\0')
    # Include our not-yet-committed packaging work for a marked preview build,
    # never arbitrary untracked notes, local settings, tokens or user files.
    names.extend(PACKAGING_FILES)
    return sorted(set(name for name in names if name and not excluded(name)
                      and (len(Path(name).parts) == 1 or Path(name).parts[0] in SOURCE_DIRS)
                      and (ROOT / name).is_file()))


def copy_tree(source: Path, target: Path) -> None:
    if not source.is_dir():
        raise ValueError(f'Missing directory: {source}')
    shutil.copytree(source, target, ignore=shutil.ignore_patterns(
        '__pycache__', '*.pyc', '*.pyo', '*.tar', '.git', '.cache', '*.lock'))


def assemble_python(destination: Path, crt: Path) -> dict:
    base, prefix = Path(sys.base_prefix), Path(sys.prefix)
    if sys.version_info[:2] != (3, 10) or platform.machine().lower() not in ('amd64', 'x86_64'):
        raise ValueError('Build using CPython 3.10 x64, matching the installed native wheels')
    site = prefix / 'Lib/site-packages'
    if not (site / 'paddle').is_dir() or not (base / 'tcl').is_dir():
        raise ValueError('Builder must have project dependencies and the standard tkinter runtime')
    missing = [name for name in RUNTIME_MODULES if importlib.util.find_spec(name) is None]
    if missing:
        raise ValueError('Builder is missing bundled runtime dependencies: ' + ', '.join(missing))
    destination.mkdir()
    for p in base.iterdir():
        if p.is_file() and (p.suffix.lower() in ('.exe', '.dll') or p.name == 'LICENSE.txt'):
            shutil.copy2(p, destination / p.name)
    copy_tree(base / 'DLLs', destination / 'DLLs')
    shutil.copytree(base / 'Lib', destination / 'Lib', ignore=shutil.ignore_patterns(
        'site-packages', '__pycache__', 'test', 'tests', 'idlelib', 'ensurepip', '*.pyc'))
    copy_tree(site, destination / 'Lib/site-packages')
    copy_tree(base / 'tcl', destination / 'tcl')
    copied_crt = []
    for name in CRT_FILES:
        source = crt / name
        if source.is_file():
            shutil.copy2(source, destination / name)
            copied_crt.append(name)
    for name in ('msvcp140.dll', 'vcruntime140.dll', 'vcruntime140_1.dll'):
        if not (destination / name).is_file():
            raise ValueError(f'Missing app-local VC runtime {name}; set --crt-dir to an x64 redist directory')
    # Explicit relative paths isolate this interpreter from registry/PYTHONPATH/host venvs.
    (destination / 'python310._pth').write_text(
        '.\nDLLs\nLib\nLib/site-packages\n../app-ui\n../recognition-api\n'
        '../engine/balance-baseline\n../tools\nimport site\n', encoding='ascii')
    return {'version': sys.version.split()[0], 'architecture': 'x64', 'includes_tkinter': True,
            'app_local_vc_runtime': copied_crt,
            'dependencies': sorted(({'name': d.metadata['Name'], 'version': d.version}
                                    for d in importlib.metadata.distributions()), key=lambda x: x['name'].lower())}


def archive(root: Path) -> Path:
    failed = verify_manifest(root, full=True)
    if failed:
        raise ValueError(f'Package integrity failed before archiving: {failed[:10]}')
    # QA output or a used database must never become somebody else's initial installation.
    for folder in ('app-ui/data', 'app-ui/runs'):
        if any(p.is_file() for p in (root / folder).rglob('*')):
            raise ValueError(f'Refusing to publish used package data: {folder}')
    target = root.with_suffix('.zip')
    if target.exists():
        raise FileExistsError(target)
    print('Writing client ZIP ...', flush=True)
    manifest = json.loads((root / 'release-manifest.json').read_text('utf-8'))
    names = [item['path'] for item in manifest['files']] + ['release-manifest.json']
    apk = manifest['runtime']['apk']['path']
    # Explorer only extracts these short names. The bootstrap expands the
    # portable runtime into a short, writable directory before running Python.
    with tempfile.TemporaryDirectory(dir=target.parent) as scratch:
        payload = Path(scratch) / 'app.zip'
        with zipfile.ZipFile(payload, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for name in sorted(names):
                if name != apk:
                    z.write(root / name, name)
        build_info = {'sha256': digest(payload), 'apk': apk,
                      'apk_sha256': manifest['runtime']['apk']['sha256'],
                      'max_relative_path': max(map(len, names))}
        with zipfile.ZipFile(target, 'x') as z:
            z.write(payload, 'app.zip')
            z.write(root / apk, 'B26.apk', compress_type=zipfile.ZIP_DEFLATED)
            z.write(root / '部署说明.md', '部署说明.md')
            boot = (root / 'tools/release_bootstrap.ps1').read_text('utf-8-sig')
            z.writestr('boot.ps1', boot.encode('utf-8-sig'))
            z.writestr('build.json', json.dumps(build_info))
            for name, mode in (('启动.cmd', 'Web'), ('Start-Web.cmd', 'Web'), ('Start-LAN.cmd', 'LAN')):
                script = (
                    '@echo off\r\nsetlocal\r\n'
                    '"%SystemRoot%\\System32\\WindowsPowerShell\\v1.0\\powershell.exe" '
                    f'-NoProfile -ExecutionPolicy Bypass -File "%~dp0boot.ps1" {mode} %*\r\n'
                    'set "BALANCE_CODE=%ERRORLEVEL%"\r\n'
                    'if not "%BALANCE_CODE%"=="0" if not defined BALANCE_NO_PAUSE pause\r\n'
                    'exit /b %BALANCE_CODE%\r\n'
                )
                z.writestr(name, script)
    checksum = digest(target)
    target.with_suffix('.zip.sha256').write_text(f'{checksum}  {target.name}\n', encoding='ascii')
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--assets-root', type=Path, default=ROOT)
    parser.add_argument('--apk', type=Path)
    parser.add_argument('--apk-source-ref', help='Commit whose mobile_app tree produced this APK')
    parser.add_argument('--crt-dir', type=Path, default=Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32')
    parser.add_argument('--no-zip', action='store_true')
    parser.add_argument('--archive-only', type=Path)
    args = parser.parse_args()
    if args.archive_only:
        print(archive(args.archive_only.resolve()))
        return 0
    if os.name != 'nt':
        parser.error('Windows x64 builder required')
    if not args.output or not args.apk or not args.apk_source_ref:
        parser.error('--output, --apk and --apk-source-ref are required')
    out = args.output.resolve()
    if out.exists():
        raise FileExistsError(f'Output must be a new directory: {out}')
    if not args.apk.is_file():
        raise ValueError('Missing built Android APK')
    current_mobile = git('rev-parse', 'HEAD:mobile_app')
    if current_mobile != git('rev-parse', f'{args.apk_source_ref}:mobile_app') or git('diff', 'HEAD', '--', 'mobile_app'):
        raise ValueError('APK source ref does not match the current mobile_app tree')
    assets = args.assets_root.resolve()
    missing = missing_assets(assets)
    if missing:
        raise ValueError('Prepare offline assets on the builder before packaging: ' + ', '.join(missing))
    out.mkdir(parents=True)
    print('Copying reviewed source checkout ...', flush=True)
    for name in source_files():
        target = out / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, target)
    print('Assembling isolated CPython + native dependencies + tkinter ...', flush=True)
    runtime = assemble_python(out / 'python', args.crt_dir.resolve())
    print('Copying local offline models and ffmpeg ...', flush=True)
    copy_tree(assets / 'tools/ffmpeg', out / 'tools/ffmpeg')
    for name in OCR_MODELS:
        rel = Path('engine/.cache/paddlex/official_models') / name
        copy_tree(assets / rel, out / rel)
    rel = Path('engine/balance-baseline/models/faster-whisper-small')
    copy_tree(assets / rel, out / rel)
    (out / 'android').mkdir()
    apk = out / 'android/Balance2026-Android-test.apk'
    shutil.copy2(args.apk, apk)
    shutil.copy2(out / 'docs/offline-deployment.md', out / '部署说明.md')
    runtime['apk'] = {'path': apk.relative_to(out).as_posix(), 'sha256': digest(apk),
                      'source_mobile_tree': current_mobile, 'signing': 'internal-test/debug'}
    (out / 'python/installed-dependencies.json').write_text(json.dumps(runtime, ensure_ascii=False, indent=2), encoding='utf-8')
    print('Hashing package files ...', flush=True)
    files = [{'path': p.relative_to(out).as_posix(), 'bytes': p.stat().st_size, 'sha256': digest(p)}
             for p in sorted(out.rglob('*')) if p.is_file()]
    manifest = {'format': 1, 'built_at_utc': datetime.now(timezone.utc).isoformat(),
                'git_commit': git('rev-parse', 'HEAD'), 'git_branch': git('branch', '--show-current'),
                'checkout_has_changes': bool(git('status', '--porcelain')),
                'runtime': runtime, 'files': files,
                'target': 'Windows 10/11 x64, CPU; portable local installation',
                'user_data_included': False}
    (out / 'release-manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'Assembled {len(files)} files: {out}', flush=True)
    if not args.no_zip:
        print(archive(out), flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
