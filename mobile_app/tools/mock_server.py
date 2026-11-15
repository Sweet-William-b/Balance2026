"""Local mobile contract fixture. NO video recognition. Python standard library only."""
import argparse
import hashlib
import json
import secrets
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from email.parser import BytesParser
from email.policy import default
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

ROOT = Path(__file__).resolve().parent / 'mock_data'
ROOT.mkdir(exist_ok=True)
LOCK = threading.RLock()
DB = sqlite3.connect(ROOT / 'state.sqlite', check_same_thread=False)
DB.execute('CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY, owner TEXT, request_id TEXT, digest TEXT, payload TEXT, created REAL, UNIQUE(owner,request_id))')
DB.execute('CREATE TABLE IF NOT EXISTS tokens (token TEXT PRIMARY KEY, owner TEXT, expiry REAL)')
DB.commit()
MAX = 50 * 1024 * 1024
BALANCES = [{'id':'balance-demo','name':'联调天平（模拟）','model':'TEST-ONLY'}]
WEIGHTS = [{'id':'weights-demo','name':'联调砝码 20/50/100 g（模拟）'}]

def now():
    return datetime.now(timezone.utc).isoformat()

def user(owner):
    return {'id':owner,'name':'联调只读用户' if owner=='viewer' else '联调操作员', 'roles':['operator'], 'permissions':['task:read','record:read']+([] if owner=='viewer' else ['task:create'])}

def task(row):
    payload=json.loads(row[4]); age=time.time()-row[5]
    complete=age>=12
    return {'task_id':row[0], 'filename':payload['filename'], 'status':'completed' if complete else ('queued' if age<2 else 'processing'), 'stage':'completed' if complete else ('queued' if age<2 else 'recognizing'), 'progress_percent':100 if complete else int(max(0,age/12*100)), 'record_id':'rec-'+row[0] if complete else None, 'message':'联调模拟结果，不是视频识别结果', 'updated_at':now(),'created_at':datetime.fromtimestamp(row[5],timezone.utc).isoformat(),'error':None}

def record(row):
    p=json.loads(row[4]); measurements=[]
    from decimal import Decimal
    for seq in range(1,10):
        nominal=[20,50,100][(seq-1)//3]
        measurements.append({'measurement_seq':seq,'nominal_value_g':str(nominal),'raw_value':f'{nominal}.0000','raw_unit':'g','normalized_value_g':f'{nominal}.0000','lower_limit_g':str(Decimal(nominal)*Decimal('0.9995')),'upper_limit_g':str(Decimal(nominal)*Decimal('1.0005')),'measurement_time':p['video_start_time'],'measurement_video_offset_s':seq*2,'item_result':'pass','needs_review':False,'anomalies':[]})
    return {'id':'rec-'+row[0], 'balance_id':p['balance_id'], 'balance_name':BALANCES[0]['name'],'weight_set_id':p['weight_set_id'],'weight_set_name':WEIGHTS[0]['name'],'department':p['department'],'video_start_time':p['video_start_time'],'record_status':'draft','version':1,'overall_result':'pass','daily_release_status':None,'measurements':measurements,'remark':'仅用于手机联调：读数为合成数据，未识别上传视频。清洁、水平、内外校尚未核对。','created_at':task(row)['created_at'],'updated_at':now()}

class Handler(BaseHTTPRequestHandler):
    server_version='BalanceContractFixture/1.0'
    def respond(self, status, data):
        raw=json.dumps(data,ensure_ascii=False).encode();self.send_response(status);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
    def error(self,status,code,message):
        self.respond(status,{'error':{'code':code,'message':message,'retryable':status>=500},'request_id':secrets.token_hex(6)})
    def identity(self):
        token=self.headers.get('Authorization','').removeprefix('Bearer ')
        with LOCK:
            row=DB.execute('SELECT owner,expiry FROM tokens WHERE token=?',(token,)).fetchone()
        if not row or row[1]<time.time():self.error(401,'UNAUTHORIZED','登录已失效，请重新登录');return None
        return row[0]
    def rows(self,owner):
        with LOCK:return DB.execute('SELECT * FROM tasks WHERE owner=? ORDER BY created DESC',(owner,)).fetchall()
    def do_GET(self):
        parsed=urlparse(self.path);path=parsed.path.removeprefix('/api/v1');q=parse_qs(parsed.query)
        if path=='/health':self.respond(200,{'status':'ok','mode':'test','message':'联调服务：不运行识别模型'});return
        if path=='/test-fixture':
            raw=(Path(__file__).parent/'fixtures/sample.mp4').read_bytes();self.send_response(200);self.send_header('Content-Type','video/mp4');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw);return
        owner=self.identity()
        if not owner:return
        if path=='/auth/me':self.respond(200,user(owner))
        elif path=='/upload-policy':self.respond(200,{'allowed_extensions':['mp4','mov','m4v','webm','3gp'],'max_file_size_bytes':MAX,'max_duration_seconds':None})
        elif path=='/balances':self.respond(200,{'items':BALANCES})
        elif path=='/weight-sets':self.respond(200,{'items':WEIGHTS})
        elif path in ['/tasks','/records']:
            records=path=='/records';items=[record(r) if records else task(r) for r in self.rows(owner) if not records or task(r)['status']=='completed']
            for key in ['record_status','balance_id']:
                if q.get(key):items=[i for i in items if i.get(key)==q[key][0]]
            if q.get('date_from'):items=[i for i in items if i.get('video_start_time','')[:10]>=q['date_from'][0]]
            if q.get('date_to'):items=[i for i in items if i.get('video_start_time','')[:10]<=q['date_to'][0]]
            try:page=max(1,int(q.get('page',['1'])[0]));size=min(100,max(1,int(q.get('page_size',['20'])[0])))
            except ValueError:self.error(400,'INVALID_PAGE','分页参数无效');return
            self.respond(200,{'items':items[(page-1)*size:page*size],'page':page,'page_size':size,'total':len(items)})
        elif path.startswith('/tasks/') or path.startswith('/records/'):
            rid=path.split('/')[-1];records=path.startswith('/records/');tid=rid.removeprefix('rec-') if records else rid
            row=next((r for r in self.rows(owner) if r[0]==tid),None)
            if not row or (records and task(row)['status']!='completed'):self.error(404,'NOT_FOUND','任务或记录不存在，或无访问权限');return
            self.respond(200,record(row) if records else task(row))
        else:self.error(404,'NOT_FOUND','接口不存在')
    def do_POST(self):
        path=urlparse(self.path).path.removeprefix('/api/v1')
        try:length=int(self.headers.get('Content-Length','0'))
        except ValueError:self.error(400,'INVALID_LENGTH','文件长度无效');return
        if length>MAX+1024*1024:self.error(413,'VIDEO_TOO_LARGE','视频超过50 MB联调上限');return
        if path=='/auth/login':
            try:data=json.loads(self.rfile.read(length))
            except (ValueError,UnicodeError):self.error(400,'INVALID_JSON','请求格式不正确');return
            owner=data.get('username')
            if owner not in ['operator','viewer'] or data.get('password')!='demo123456':self.error(401,'INVALID_CREDENTIALS','账号或密码不正确');return
            token=secrets.token_urlsafe(32);expiry=time.time()+8*3600
            with LOCK:DB.execute('INSERT INTO tokens VALUES(?,?,?)',(token,owner,expiry));DB.commit()
            self.respond(200,{'access_token':token,'token_type':'Bearer','expires_at':datetime.fromtimestamp(expiry,timezone.utc).isoformat(),'user':user(owner)});return
        owner=self.identity()
        if not owner:return
        if path=='/auth/logout':
            with LOCK:DB.execute('DELETE FROM tokens WHERE token=?',(self.headers.get('Authorization','').removeprefix('Bearer '),));DB.commit()
            self.respond(200,{'ok':True});return
        if path!='/tasks':self.error(404,'NOT_FOUND','接口不存在');return
        if owner=='viewer':self.error(403,'FORBIDDEN','当前账号没有创建任务权限');return
        content_type=self.headers.get('Content-Type','')
        if not content_type.startswith('multipart/form-data'):self.error(415,'INVALID_CONTENT_TYPE','上传必须使用 multipart/form-data');return
        raw=self.rfile.read(length)
        if len(raw)!=length:self.error(400,'INCOMPLETE_UPLOAD','文件传输不完整');return
        msg=BytesParser(policy=default).parsebytes(f'Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n'.encode()+raw)
        fields={};file=None;filename=None
        if not msg.is_multipart():self.error(400,'INVALID_MULTIPART','无法解析上传数据');return
        for part in msg.iter_parts():
            name=part.get_param('name',header='content-disposition');value=part.get_payload(decode=True)
            if name=='file':file=value;filename=Path(part.get_filename() or 'video.mp4').name
            elif name:fields[name]=value.decode('utf-8')
        required=['client_request_id','balance_id','weight_set_id','video_start_time','department','source']
        if not file or any(not fields.get(k) for k in required):self.error(422,'MISSING_FIELDS','视频或必要信息缺失');return
        if fields['balance_id']!=BALANCES[0]['id'] or fields['weight_set_id']!=WEIGHTS[0]['id']:self.error(422,'INVALID_CATALOG','天平或砝码组无效');return
        if len(file)>MAX:self.error(413,'VIDEO_TOO_LARGE','视频超过50 MB联调上限');return
        if filename.split('.')[-1].lower() not in ['mp4','mov','m4v','webm','3gp']:self.error(415,'VIDEO_FORMAT_UNSUPPORTED','视频格式不支持');return
        try:
            started=datetime.fromisoformat(fields['video_start_time'])
            if started.utcoffset() is None or started>datetime.now(timezone.utc):raise ValueError()
        except ValueError:self.error(422,'INVALID_TIME','视频时间必须包含时区且不能在未来');return
        digest=hashlib.sha256(file+json.dumps({k:v for k,v in fields.items() if k!='client_request_id'},sort_keys=True).encode()).hexdigest()
        with LOCK:
            old=DB.execute('SELECT * FROM tasks WHERE owner=? AND request_id=?',(owner,fields['client_request_id'])).fetchone()
            if old:
                if old[3]!=digest:self.error(409,'IDEMPOTENCY_CONFLICT','同一请求编号对应不同内容');return
                self.respond(200,task(old));return
            tid=secrets.token_hex(8);(ROOT/(tid+'-'+filename)).write_bytes(file);fields['filename']=filename;fields['sha256']=hashlib.sha256(file).hexdigest()
            DB.execute('INSERT INTO tasks VALUES(?,?,?,?,?,?)',(tid,owner,fields['client_request_id'],digest,json.dumps(fields),time.time()));DB.commit()
            row=DB.execute('SELECT * FROM tasks WHERE id=?',(tid,)).fetchone()
        self.respond(201,task(row))

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--host',default='127.0.0.1');parser.add_argument('--port',type=int,default=8000);args=parser.parse_args()
    print(f'TEST ONLY, no recognition. http://{args.host}:{args.port}/api/v1/health',flush=True)
    ThreadingHTTPServer((args.host,args.port),Handler).serve_forever()
