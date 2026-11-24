"""Run a video corpus serially, preserving logs, evidence and timing summaries.

Use the same machine, environment and options for reference and changed engines.
Candidate count is NOT an accuracy score; compare source frames independently.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import yaml


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--videos', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--engine', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--model-cache', type=Path)
    parser.add_argument('--asr-model', type=Path)
    parser.add_argument('--skip-asr', action='store_true')
    parser.add_argument('--include', action='append', help='Exact filename; repeat to select a subset')
    args = parser.parse_args()
    videos = sorted(args.videos.resolve().glob('*.mp4'))
    if args.include:
        indexed = {video.name: video for video in videos}
        if not set(args.include) <= indexed.keys():
            parser.error('Some --include filenames were not found')
        videos = [indexed[name] for name in dict.fromkeys(args.include)]
    if not videos:
        parser.error('No first-level MP4 files found')
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    engine = args.engine.resolve()
    config = yaml.safe_load((engine / 'config/default.yaml').read_text(encoding='utf-8'))
    if args.asr_model:
        config['asr']['model'] = str(args.asr_model.resolve())
    config_path = output / 'runtime.yaml'
    config_path.write_text(yaml.safe_dump(config, allow_unicode=True), encoding='utf-8')
    env = os.environ.copy()
    env['PYTHONUTF8'] = '1'
    env['PYTHONIOENCODING'] = 'utf-8'
    if args.model_cache:
        env['PADDLE_PDX_CACHE_HOME'] = str(args.model_cache.resolve() / 'paddlex')
    env['PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK'] = 'True'
    summary = []
    for number, video in enumerate(videos, 1):
        destination = output / video.stem
        destination.mkdir()
        command = [sys.executable, '-X', 'utf8', '-u', str(engine / 'main.py'),
                   '--video', str(video), '--output', str(destination),
                   '--device', 'cpu', '--config', str(config_path)]
        if args.skip_asr:
            command.append('--skip-asr')
        print(f'[{number}/{len(videos)}] START {video.name} -> {destination}', flush=True)
        started = time.perf_counter()
        with (destination / 'run.log').open('w', encoding='utf-8') as log:
            process = subprocess.Popen(command, cwd=engine, env=env, stdout=subprocess.PIPE,
                                       stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace')
            try:
                for line in process.stdout:
                    log.write(line)
                    log.flush()
                    if '[3/5 OCR]' in line or '[ASR]' in line or 'Error' in line:
                        print(f'{video.name}: {line.rstrip()}', flush=True)
                code = process.wait()
            except BaseException:
                process.terminate()
                process.wait()
                raise
        row = dict(video=video.name, exit_code=code, elapsed_seconds=time.perf_counter() - started)
        if code == 0:
            result = json.loads((destination / 'result.json').read_text(encoding='utf-8'))
            row.update(metrics=result['metrics'], warnings=result['warnings'],
                       candidates=result.get('visual_candidates', []), measurements=result['measurements'])
        else:
            row['failure_log'] = str(destination / 'run.log')
        summary.append(row)
        (output / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2,
                                                       allow_nan=False), encoding='utf-8')
        print(f'FINISH {video.name}: code={code}, elapsed={row["elapsed_seconds"]:.1f}s', flush=True)
    return int(any(row['exit_code'] for row in summary))


if __name__ == '__main__':
    raise SystemExit(main())
