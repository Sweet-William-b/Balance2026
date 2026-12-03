"""One entry point for a relocated Windows package; never downloads dependencies."""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
from pathlib import Path
import runpy
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import webbrowser

sys.path.insert(0, str(Path(__file__).resolve().parent))
from release_common import missing_assets, verify_manifest
from engine_cache import prepare_engine

ROOT = Path(__file__).resolve().parents[1]


def configure(root: Path, data_dir: Path, engine: Path | None = None) -> None:
    engine = engine or root / 'engine'
    cache = root / '.cache/launcher'
    cache.mkdir(parents=True, exist_ok=True)
    # Preserve the real USERPROFILE: Windows' file picker uses shell folders there.
    os.environ.update(BALANCE_ENGINE=str(engine), BALANCE_DATA_DIR=str(data_dir),
                      BALANCE_TASK_WORKER='1',
                      PYTHONUTF8='1', PYTHONIOENCODING='utf-8', HF_HUB_OFFLINE='1',
                      TRANSFORMERS_OFFLINE='1', CUDA_VISIBLE_DEVICES='',
                      PADDLE_PDX_CACHE_HOME=str(engine / '.cache/paddlex'),
                      HF_HOME=str(engine / '.cache/huggingface'),
                      MODELSCOPE_CACHE=str(engine / '.cache/modelscope'),
                      XDG_CACHE_HOME=str(engine / '.cache'))
    os.environ['PATH'] = str(root / 'tools/ffmpeg') + os.pathsep + os.environ.get('PATH', '')
    for key in ('TEMP', 'TMP', 'TMPDIR'):
        os.environ[key] = str(cache)
    for name, key in (('tcl8.6', 'TCL_LIBRARY'), ('tk8.6', 'TK_LIBRARY')):
        if (root / 'python/tcl' / name).is_dir():
            os.environ[key] = str(root / 'python/tcl' / name)
    tempfile.tempdir = None


def preflight(root: Path, data_dir: Path, *, full: bool = False) -> None:
    missing = missing_assets(root)
    if missing:
        raise RuntimeError('离线资源缺失，请重新完整解压部署包或补齐以下文件：\n  ' + '\n  '.join(missing))
    failed = verify_manifest(root, full=full)
    if failed:
        raise RuntimeError('部署包文件不完整或已被修改，请重新解压：\n  ' + '\n  '.join(failed[:15]))
    for folder in (data_dir, root / 'app-ui/runs'):
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=folder):
            pass
    for tool in ('ffmpeg', 'ffprobe'):
        subprocess.run([str(root / f'tools/ffmpeg/{tool}.exe'), '-version'],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=15)
    for name in ('paddle', 'paddleocr', 'faster_whisper', 'cv2', 'yaml', 'pypdfium2', 'tkinter'):
        if importlib.util.find_spec(name) is None:
            raise RuntimeError(f'内置 Python 缺少依赖 {name}；请使用完整部署包')
    probe = subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', str(root / 'tools/runtime_probe.py'),
                            '--json', str(root / '.cache/launcher/runtime-check.json')],
                           capture_output=True, encoding='utf-8', errors='replace', timeout=180)
    if probe.returncode:
        report = root / '.cache/launcher/runtime-check.json'
        detail = json.loads(report.read_text('utf-8'))['errors'] if report.is_file() else probe.stderr[-2500:]
        raise RuntimeError(f'内置依赖无法加载：{detail}')


def port_busy(host: str, port: int) -> bool:
    with socket.socket() as probe:
        try:
            probe.bind((host, port))
            return False
        except OSError:
            return True


def browser_when_ready(port: int) -> None:
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for _ in range(80):
        try:
            with client.open(f'http://127.0.0.1:{port}/api/health', timeout=1) as response:
                if response.status == 200:
                    webbrowser.open(f'http://127.0.0.1:{port}/')
                    return
        except OSError:
            time.sleep(.25)


def main() -> int:
    parser = argparse.ArgumentParser(description='电子天平离线部署包：检查内置资源并启动网页服务')
    parser.add_argument('--port', '-Port', type=int, default=8770)
    parser.add_argument('--host', '-BindHost', choices=('127.0.0.1', '0.0.0.0'), default='127.0.0.1')
    parser.add_argument('--lan', action='store_true', help='允许同一局域网的手机连接')
    parser.add_argument('--no-open', action='store_true')
    parser.add_argument('-Open', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--check', action='store_true', help='只检查，不启动服务')
    parser.add_argument('--verify', action='store_true', help='逐文件校验 SHA-256')
    parser.add_argument('--data-dir', type=Path, default=ROOT / 'app-ui/data')
    parser.add_argument('--engine-cache', type=Path, help='中文解压路径所需的可写英文缓存目录')
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error('端口必须在 1～65535 之间')
    host = '0.0.0.0' if args.lan else args.host
    configure(ROOT, args.data_dir.resolve())
    print('正在检查内置 Python、依赖和离线模型，首次检查需要一点时间……', flush=True)
    preflight(ROOT, args.data_dir.resolve(), full=args.verify)
    engine = prepare_engine(ROOT, args.engine_cache)
    configure(ROOT, args.data_dir.resolve(), engine)
    print(f'识别引擎资源：{engine}', flush=True)
    print('离线运行环境检查通过。', flush=True)
    if args.check:
        return 0
    if port_busy(host, args.port):
        raise RuntimeError(f'端口 {args.port} 已被占用，请使用 --port {args.port + 1}，或先停止原服务')
    print(f'电脑访问：http://127.0.0.1:{args.port}/', flush=True)
    if host == '0.0.0.0':
        print(f'手机访问：http://电脑局域网IP:{args.port}/；请保持同一局域网。', flush=True)
    print(f'数据目录：{args.data_dir.resolve()}\n停止服务：在本窗口按 Ctrl+C。', flush=True)
    if not args.no_open:
        threading.Thread(target=browser_when_ready, args=(args.port,), daemon=True).start()
    app = ROOT / 'app-ui'
    sys.path.insert(0, str(app))
    os.chdir(app)
    sys.argv = [str(app / 'server.py'), '--host', host, '--port', str(args.port), '--init-ledger']
    runpy.run_path(str(app / 'server.py'), run_name='__main__')
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as exc:
        print(f'启动失败：{exc}', file=sys.stderr, flush=True)
        raise SystemExit(2)
