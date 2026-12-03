"""Integration QA of an assembled package using its OWN interpreter and an empty DB.

Does not change network settings. PATH/Python/data overrides are cleared in the
child process; this is environment isolation, not a replacement for a clean OS.
Use --sample for a real CPU task; sample results are never bundled as user data.
"""
from __future__ import annotations

import argparse
import http.cookiejar
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
from release_common import digest, verify_manifest


def clean_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(
        ('PYTHON', 'BALANCE_', 'PADDLE', 'HF_', 'MODELSCOPE', 'VIRTUAL_ENV', 'CONDA', 'CUDA'))}
    system = env.get('SystemRoot', r'C:\Windows')
    env.update(PATH=system + '\\System32', NO_PROXY='localhost,127.0.0.1,::1',
               PYTHONUTF8='1', PYTHONIOENCODING='utf-8', HF_HUB_OFFLINE='1',
               TRANSFORMERS_OFFLINE='1', BALANCE_NO_PAUSE='1')
    env.pop('TCL_LIBRARY', None)
    env.pop('TK_LIBRARY', None)
    return env


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--sample', type=Path)
    parser.add_argument('--reference', type=Path, help='JSON list of expected display_value/display_unit objects')
    args = parser.parse_args()
    package, out = args.package.resolve(), args.out.resolve()
    if out.exists():
        parser.error('--out must be a new directory')
    if out.is_relative_to(package):
        parser.error('QA data must live outside the distribution')
    if args.sample and not args.sample.is_file():
        parser.error('--sample video does not exist')
    if args.reference and (not args.sample or not args.reference.is_file()):
        parser.error('--reference requires an existing JSON file and --sample')
    out.mkdir(parents=True)
    checks = []
    def check(name, ok, **detail):
        checks.append({'case': name, 'passed': bool(ok), **detail})
        (out / 'checks.json').write_text(json.dumps(checks, ensure_ascii=False, indent=2), encoding='utf-8')
        print(f'{name}: {ok}', flush=True)
        if not ok:
            raise AssertionError(name + ': ' + str(detail))
    failed = verify_manifest(package, full=True)
    check('package_manifest_sha256', not failed, failures=failed[:10])
    py = package / 'python/python.exe'
    env = clean_env()
    probe = subprocess.run([str(py), '-I', '-B', '-X', 'utf8', str(package / 'tools/runtime_probe.py'),
                            '--json', str(out / 'runtime.json')], env=env, cwd=out,
                           capture_output=True, encoding='utf-8', errors='replace', timeout=180)
    (out / 'runtime.log').write_text(probe.stdout + probe.stderr, encoding='utf-8')
    check('bundled_runtime_imports_with_system_only_PATH', probe.returncode == 0)
    report = json.loads((out / 'runtime.json').read_text('utf-8'))
    check('python_prefix_is_packaged_runtime', Path(report['prefix']).resolve() == py.parent,
          prefix=report['prefix'])
    external = [p for p in report['sys_path'] if not Path(p).resolve().is_relative_to(package)]
    check('no_development_python_paths', not external, external_paths=external)
    check('tcl_is_bundled', Path(report['tcl_library']).resolve().is_relative_to(package))
    # Windows GetMappedFileName can retain a file's OLD name after a directory
    # rename. Use the loader's actual module origins to verify import isolation;
    # retain mapped-library names as additional diagnostic evidence.
    external_pyd = [p for p in report['native_extension_origins']
                    if not Path(p).resolve().is_relative_to(package)]
    check('native_python_extensions_are_bundled', not external_pyd, external=external_pyd)
    with socket.socket() as reservation:
        reservation.bind(('127.0.0.1', 0))
        port = reservation.getsockname()[1]
    db = out / 'data'
    log = (out / 'server.log').open('w', encoding='utf-8')
    process = subprocess.Popen([str(py), '-I', '-B', '-X', 'utf8',
                                str(package / 'tools/offline_launcher.py'), '--no-open',
                                '--port', str(port), '--data-dir', str(db)],
                               env=env, cwd=out, stdout=log, stderr=subprocess.STDOUT)
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    def call(path, payload=None):
        request = urllib.request.Request(f'http://127.0.0.1:{port}'+path,
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={'Content-Type': 'application/json'})
        try:
            with client.open(request, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f'{path}: HTTP {exc.code}: {exc.read().decode("utf-8", errors="replace")}') from exc
    try:
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            if process.poll() is not None:
                break
            try:
                call('/api/health')
                break
            except (OSError, urllib.error.URLError):
                time.sleep(.5)
        check('fresh_backend_starts', process.poll() is None and (db / 'balance.db').is_file())
        call('/api/login', {'loginName': 'operator', 'password': 'Balance2026'})
        check('initial_account_login', True)
        with sqlite3.connect(db / 'balance.db') as connection:
            records = connection.execute('SELECT COUNT(*) FROM verification').fetchone()[0]
            accounts = connection.execute(
                'SELECT login_name, role FROM user_account WHERE status = ? ORDER BY login_name',
                ('active',)).fetchall()
            templates = connection.execute(
                'SELECT code, status, current_version FROM record_template').fetchall()
            balance, = connection.execute(
                'SELECT id FROM balance WHERE serial_no = ?', ('F001',)).fetchone()
            weights, = connection.execute(
                'SELECT id FROM weight_set WHERE set_no = ?', ('FM-5',)).fetchone()
        check('initial_accounts_active', accounts == [
            ('admin', 'admin'), ('operator', 'operator'), ('operator2', 'operator'),
            ('reviewer', 'reviewer')], actual=accounts)
        check('default_template_exists_before_opening_settings',
              templates == [('default', 'active', 1)], actual=templates)
        check('no_personal_or_demo_records', records == 0, count=records)
        check('root_http_200', client.open(f'http://127.0.0.1:{port}/', timeout=15).status == 200)
        balances = {item['name']: item for item in call('/api/v1/balances')['items']}
        weight_sets = call('/api/v1/weight-sets')['items']
        expected = {'F001': [200, 50, 10], 'F002': [100, 20, 2], 'F003': [100, 50, 20]}
        check('initial_balances_available_on_mobile',
              {name: item['used_nominals_g'] for name, item in balances.items()} == expected
              and all(item['default_weight_set_id'] == weights for item in balances.values()),
              balances=balances)
        check('initial_weight_set_available_on_mobile',
              len(weight_sets) == 1 and weight_sets[0]['name'] == 'FM-5'
              and weight_sets[0]['nominals_g'] == [200, 100, 50, 20, 10, 2], weight_sets=weight_sets)
        if args.sample:
            task = call('/api/v1/tasks/local', {'client_request_id': 'release-'+uuid.uuid4().hex,
                'balance_id': balance, 'weight_set_id': weights, 'department': 'RELEASE QA',
                'video_path': str(args.sample.resolve())})
            task_id = task['task_id']
            deadline = time.monotonic()+900
            history=[]
            while time.monotonic() < deadline:
                task=call('/api/v1/tasks/'+task_id)
                state=[task.get('status'),task.get('stage'),task.get('progress_percent')]
                if not history or history[-1]['state'] != state:
                    history.append({'state':state,'at':time.time()})
                    print('CPU_TASK',state,flush=True)
                    (out/'task-history.json').write_text(json.dumps(history,indent=2),encoding='utf-8')
                if task['status'] in ('completed','failed'):
                    break
                time.sleep(3)
            (out/'task.json').write_text(json.dumps(task,ensure_ascii=False,indent=2),encoding='utf-8')
            run = package/'app-ui/runs'/('task_'+task_id)
            result = json.loads((run/'result.json').read_text('utf-8')) if (run/'result.json').is_file() else {}
            (out/'engine-result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
            check('real_CPU_engine_completed',task['status']=='completed',error=task.get('error'))
            check('all_model_loads_and_OCR_ran',result.get('metrics',{}).get('total_ocr_calls',0)>0)
            check('real_audio_ASR_ran',result.get('metrics',{}).get('speech_events',0)>0)
            check('reference_video_nine_matches',len(result.get('measurements',[]))==9
                  and all(x.get('status')=='matched' for x in result['measurements']))
            check('evidence_images_exist_at_actual_unicode_paths',
                  bool(list((run/'debug').glob('*.jpg'))) and bool(list((run/'detected_rois').glob('*.jpg'))))
            if args.reference:
                expected=json.loads(args.reference.read_text('utf-8'))
                actual=[{key:x.get(key) for key in ('display_value','display_unit')} for x in result['measurements']]
                check('exact_reference_readings',actual==expected,actual=actual,expected=expected)
            # Runs are QA evidence. Move them outside the distributable before archiving.
            import shutil
            if not run.resolve().is_relative_to((package/'app-ui/runs').resolve()):
                raise ValueError('QA run directory escapes the package runs directory')
            if not (out/'engine-evidence').resolve().is_relative_to(out):
                raise ValueError('QA evidence directory escapes the test output directory')
            shutil.move(str(run), str(out/'engine-evidence'))
        check('data_is_outside_release',not (package/'app-ui/data/balance.db').exists())
    finally:
        import psutil
        descendants = psutil.Process(process.pid).children(recursive=True) if process.poll() is None else []
        for child in descendants:
            try:
                child.terminate()
            except psutil.NoSuchProcess:
                pass
        process.terminate()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        log.close()
    print(f'QA evidence: {out}',flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
