"""Black-box verification against the running mock service, not production recognition."""
import hashlib
import json
import time
import unittest
import urllib.request
import urllib.error
import uuid
from pathlib import Path

BASE='http://127.0.0.1:8000/api/v1'

def request(path, data=None, token=None, content_type='application/json'):
    headers={'Content-Type':content_type}
    if token:headers['Authorization']='Bearer '+token
    if isinstance(data,dict):data=json.dumps(data).encode()
    req=urllib.request.Request(BASE+path,data=data,headers=headers)
    try:
        with urllib.request.urlopen(req,timeout=20) as response:return response.status,json.load(response)
    except urllib.error.HTTPError as error:return error.code,json.load(error)

def multipart(fields,video):
    boundary='fixture-'+uuid.uuid4().hex;parts=[]
    for k,v in fields.items():parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="sample.mp4"\r\nContent-Type: video/mp4\r\n\r\n'.encode()+video+b'\r\n')
    parts.append(f'--{boundary}--\r\n'.encode());return b''.join(parts),'multipart/form-data; boundary='+boundary

class ContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.token=request('/auth/login',{'username':'operator','password':'demo123456'})[1]['access_token']
        cls.viewer=request('/auth/login',{'username':'viewer','password':'demo123456'})[1]['access_token']
        cls.video=(Path(__file__).parent/'fixtures/sample.mp4').read_bytes()
    def test_authentication_required(self):self.assertEqual(request('/tasks')[0],401)
    def test_invalid_credentials(self):self.assertEqual(request('/auth/login',{'username':'operator','password':'wrong'})[0],401)
    def test_readonly_permission(self):self.assertEqual(request('/tasks',b'x',self.viewer)[0],403)
    def test_upload_idempotency_record_and_exact_file(self):
        fields={'client_request_id':str(uuid.uuid4()),'balance_id':'balance-demo','weight_set_id':'weights-demo','video_start_time':'2026-01-01T10:20:00+08:00','department':'联调测试','source':'mobile'}
        body,ct=multipart(fields,self.video);status,data=request('/tasks',body,self.token,ct)
        self.assertEqual(status,201);tid=data['task_id']
        status,retry=request('/tasks',body,self.token,ct);self.assertEqual(status,200);self.assertEqual(retry['task_id'],tid)
        changed,ct=multipart({**fields,'department':'修改后的内容'},self.video);self.assertEqual(request('/tasks',changed,self.token,ct)[0],409)
        stored=Path(__file__).parent/'mock_data'/f'{tid}-sample.mp4'
        self.assertEqual(hashlib.sha256(stored.read_bytes()).digest(),hashlib.sha256(self.video).digest())
        self.assertEqual(request('/tasks/'+tid,token=self.viewer)[0],404)
        time.sleep(13)
        final=request('/tasks/'+tid,token=self.token)[1];self.assertEqual(final['status'],'completed')
        result=request('/records/'+final['record_id'],token=self.token)[1]
        self.assertEqual(len(result['measurements']),9);self.assertEqual(result['measurements'][0]['raw_value'],'20.0000');self.assertIsNone(result['daily_release_status'])
    def test_logout_revokes(self):
        token=request('/auth/login',{'username':'operator','password':'demo123456'})[1]['access_token']
        self.assertEqual(request('/auth/logout',b'',token)[0],200);self.assertEqual(request('/auth/me',token=token)[0],401)

if __name__=='__main__':unittest.main(verbosity=2)
