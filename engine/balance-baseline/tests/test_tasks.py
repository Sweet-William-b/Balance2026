"""Task/HTTP control checks using a stub worker, not OCR accuracy fixtures."""
from io import BytesIO
import http.client
import json
from pathlib import Path
import sys
import threading
import time
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.tasks import ROOT, TaskManager
from service import make_server

STUB = '''# Test worker only: no video recognition or accuracy claims.
import argparse, json, subprocess, sys, time
from pathlib import Path
p=argparse.ArgumentParser()
for name in ('video','output','device','config','max-seconds'): p.add_argument('--'+name)
a=p.parse_args(); out=Path(a.output); tag=Path(a.video).read_bytes()
if tag==b'F': print('expected fixture failure', flush=True); sys.exit(7)
if tag==b'S': time.sleep(.8)
if tag==b'T':
 child=subprocess.Popen([sys.executable,'-c','import sys,time; from pathlib import Path; time.sleep(.8); Path(sys.argv[1]).write_text("survived")',str(out/'survived.marker')])
 (out/'child.pid').write_text(str(child.pid)); time.sleep(10)
r=dict(balance_id='F001',operator_id='JY001',warnings=[],time_origin=dict(status='resolved'),
       measurements=[dict(status='matched',measured_value=50,measurement_datetime='2026-09-10T14:00:00+08:00')])
if tag==b'P': r.update(balance_id=None, time_origin=dict(status='date_only')); r['measurements'][0]['measurement_datetime']=None
(out/'result.json').write_text(json.dumps([] if tag==b'I' else r))
(out/'timeline.csv').write_bytes(b'fixture_only\\n')
'''


def test_tasks():
    root = ROOT / 'outputs/integration_validation/control_checks' / uuid4().hex
    root.mkdir(parents=True)
    (root/'main.py').write_text(STUB)
    case = root/'cases'; case.mkdir()
    (case/'same.mp4').write_bytes(b'P')
    manager = TaskManager(root/'jobs', input_roots=[case], timeout_seconds=4, max_upload_bytes=64)
    server = make_server(manager, port=0)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()

    def request(method, path, body=None, content_type='application/json'):
        connection = http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
        try:
            connection.request(method,path,body,{'Content-Type':content_type})
            reply=connection.getresponse(); payload=reply.read()
            return reply.status, json.loads(payload) if 'application/json' in reply.getheader('Content-Type','') else payload
        finally:
            connection.close()

    def finished(task_id):
        deadline=time.monotonic()+6
        while time.monotonic()<deadline:
            status,data=request('GET',f'/tasks/{task_id}')
            assert status==200
            if data['status'] in ('succeeded','failed'): return data
            time.sleep(.03)
        raise AssertionError('Task did not finish')

    try:
        with patch('src.tasks.ROOT',root):
            assert request('GET','/health')[0]==200
            code,slow=request('POST','/tasks',b'S','video/mp4'); assert code==202
            code,partial=request('POST','/tasks',json.dumps(dict(video_path=str(case/'same.mp4')))); assert code==202
            assert manager.get(partial['task_id'])['status']=='queued'
            assert request('GET',slow['result_url'])[0]==409
            assert finished(slow['task_id'])['recognition_state']=='complete'
            partial_done=finished(partial['task_id'])
            assert partial_done['status']=='succeeded' and partial_done['recognition_state']=='partial'
            assert 'balance_id' in partial_done['missing_fields'] and 'time_origin' in partial_done['missing_fields']
            assert manager.get(slow['task_id'])['task_id'] != partial['task_id']
            assert (manager.root/slow['task_id']/'input.mp4').read_bytes()==b'S'
            assert (manager.root/partial['task_id']/'input.mp4').read_bytes()==b'P'
            assert request('GET',partial['result_url'])[1]['result']['balance_id'] is None
            assert request('GET',slow['status_url']+'/artifacts/timeline.csv')[1]==b'fixture_only\n'
            assert request('GET',slow['status_url']+'/artifacts/..%2F..%2Fmain.py')[0]==404
            assert request('GET','/tasks/'+uuid4().hex)[0]==404
            assert request('POST','/tasks',json.dumps(dict(video_path=str(ROOT/'main.py'))))[0]==403
            assert request('POST','/tasks',b'{bad')[0]==400
            assert request('POST','/tasks?device=bad',b'C','video/mp4')[0]==400
            assert request('POST','/tasks',b'C'*65,'video/mp4')[0]==413
            for body,error in ((b'F','WORKER_FAILED'),(b'I','RESULT_OR_WORKER_ERROR')):
                code,task=request('POST','/tasks',body,'video/mp4'); assert code==202
                done=finished(task['task_id']); assert done['status']=='failed' and done['error']['code']==error
                assert request('GET',task['result_url'])[0]==409
                assert request('GET',task['status_url']+'/artifacts/worker.log')[0]==200
            try: manager.submit_stream(BytesIO(b'x'),2)
            except ValueError: pass
            else: raise AssertionError('Truncated upload accepted')
            try: TaskManager(manager.root)
            except RuntimeError: pass
            else: raise AssertionError('Two services own the same tasks directory')
            manager.timeout=.2
            task=manager.submit_stream(BytesIO(b'T'),1)
            done=finished(task['task_id']); assert done['error']['code']=='TIMEOUT'
            assert (manager.root/task['task_id']/'output/child.pid').is_file()
            time.sleep(1)
            assert not (manager.root/task['task_id']/'output/survived.marker').exists(), 'ASR-like child survived timeout'
            manager.timeout=4
    finally:
        server.shutdown(); server.server_close(); thread.join(); manager.close()
    # Completed results survive reopen; unfinished tasks report interrupted execution.
    task = dict(manager.get(partial['task_id']), task_id=uuid4().hex, status='running')
    (manager.root/task['task_id']).mkdir(); manager._save(task)
    reopened=TaskManager(manager.root, input_roots=[case])
    try:
        assert reopened.get(partial['task_id'])['recognition_state']=='partial'
        assert reopened.get(task['task_id'])['error']['code']=='SERVICE_RESTARTED'
    finally: reopened.close()
    (root/'checks.json').write_text(json.dumps(dict(passed=True,stub_worker=True,recognition_accuracy_test=False,
        covers=['async_queue','isolated_inputs','complete_vs_partial','worker_failure','invalid_result',
                'timeout_and_child_cleanup','input_roots','upload_limits','malformed_request','truncated_upload',
                'artifact_allowlist','single_owner','persistent_results','restart_interruption']),indent=2))
    print('Task and HTTP control checks passed:',root)


if __name__=='__main__':
    test_tasks()
