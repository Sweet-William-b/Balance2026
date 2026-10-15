"""使用真实 HTTP、独立 Cookie 和临时库走通提交/退回/重提/锁定/更正。"""
import http.cookiejar
import json
import threading
import unittest
import urllib.request
import urllib.error
from unittest.mock import patch
from http.server import ThreadingHTTPServer
import test_review_workflow as fixtures
from db import get_db, set_db
from server import Handler
from services import pdf_export, workflow


class ReviewHTTPTest(unittest.TestCase):
    ready = fixtures.ReviewWorkflowTest.ready
    save = fixtures.ReviewWorkflowTest.save

    def setUp(self):
        fixtures.ReviewWorkflowTest.setUp(self)
        self.previous=get_db();set_db(self.db)
        self.server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
        self.thread=threading.Thread(target=self.server.serve_forever);self.thread.start()
        self.base=f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join();set_db(self.previous)
        fixtures.ReviewWorkflowTest.tearDown(self)

    def client(self,login,password):
        client=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.assertEqual(self.call(client,"/api/login",dict(loginName=login,password=password))[0],200)
        return client

    def call(self,client,path,body=None,method=None,headers=None):
        request=urllib.request.Request(self.base+path,data=json.dumps(body).encode() if body is not None else None,
            method=method,headers={"Content-Type":"application/json",**(headers or {})})
        try: response=client.open(request,timeout=10)
        except urllib.error.HTTPError as error: response=error
        with response:
            payload=response.read()
            return response.status,json.loads(payload) if "application/json" in response.headers.get("Content-Type","") else payload

    def test_full_http_state_machine(self):
        d=self.ready();path="/api/records/"+d["id"]
        op=self.client("operator","Balance2026");rv=self.client("reviewer","Testing123");admin=self.client("admin","Testing123")
        self.assertEqual(self.call(admin,path)[0],403)
        self.assertEqual(self.call(op,path+"/submit",dict(version=999,operatorConfirmed=True))[0],409)
        status,d=self.call(op,path+"/submit",dict(version=d["version"],operatorConfirmed=True));self.assertEqual(status,200)
        self.assertEqual(self.call(rv,"/api/records?scope=pending")[1]["records"][0]["id"],d["id"])
        self.assertEqual(self.call(rv,path+"/review",dict(version=d["version"],decision="reject",reviewerConfirmed=True))[0],400)
        status,d=self.call(rv,path+"/review",dict(version=d["version"],decision="reject",reason="请补充说明",reviewerConfirmed=True));self.assertEqual(status,200)
        status,d=self.call(op,path,dict(version=d["version"],remark="已补充"),"PATCH");self.assertEqual(status,200)
        status,d=self.call(op,path+"/submit",dict(version=d["version"],operatorConfirmed=True));self.assertEqual(status,200)
        status,d=self.call(rv,path+"/review",dict(version=d["version"],decision="confirm",reviewerConfirmed=True));self.assertEqual(status,200);self.assertEqual(d["status"],"confirmed")
        self.assertEqual(self.call(op,path,dict(version=d["version"],remark="覆盖"),"PATCH")[0],409)
        status,video=self.call(rv,path+"/video",headers={"Range":"bytes=0-3"});self.assertEqual(status,206);self.assertEqual(video,b"test")
        status,d=self.call(op,path+"/corrections",dict(version=d["version"],reason="测试受控更正"));self.assertEqual(status,201)
        cid=d["corrections"][0]["id"]
        status,d=self.call(rv,"/api/corrections/"+cid+"/decision",dict(decision="approve",reason="同意更正",reviewerConfirmed=True));self.assertEqual(status,200)
        self.assertEqual(d["status"],"confirmed");self.assertEqual(d["relatedRecords"][0]["status"],"draft")
        self.assertEqual(len(self.call(op,"/api/records")[1]["records"]),2)
        self.assertEqual(self.call(rv,"/api/records?scope=pending")[1]["records"],[])

    def test_admin_reset_password_invalidates_existing_cookie(self):
        op=self.client("operator","Balance2026");rv=self.client("reviewer","Testing123");admin=self.client("admin","Testing123")
        path=f"/api/users/{self.op['id']}/password"
        body=dict(newPassword="ResetPass123",confirmPassword="ResetPass123",resetConfirmed=True)
        self.assertEqual(self.call(rv,path,body)[0],403)
        self.assertEqual(self.call(admin,path,body)[0],200)
        self.assertFalse(self.call(op,"/api/session")[1]["authenticated"])
        self.assertEqual(self.call(op,"/api/login",dict(loginName="operator",password="Balance2026"))[0],401)
        self.assertEqual(self.call(op,"/api/login",dict(loginName="operator",password="ResetPass123"))[0],200)
        self.assertTrue(self.call(op,"/api/session")[1]["user"]["must_change_pwd"])
        self.assertTrue(self.call(admin,"/api/session")[1]["authenticated"])

    def test_query_pdf_and_audit_downloads_over_real_http(self):
        d=self.ready();path='/api/records/'+d['id']
        op=self.client('operator','Balance2026');rv=self.client('reviewer','Testing123');admin=self.client('admin','Testing123')
        self.assertIn('balances',self.call(op,'/api/records/filters')[1])
        self.assertIn('actions',self.call(admin,'/api/audit/options')[1])
        self.assertEqual(self.call(op,'/api/audit')[0],403)
        self.assertEqual(self.call(rv,'/api/audit/archive',{})[0],403)
        self.assertEqual(self.call(rv,path+'/pdf',{})[0],409)
        self.assertEqual(self.call(op,path+'/pdf',{})[0],403)
        d=workflow.submit(self.db,self.op,d['id'],dict(version=d['version'],operatorConfirmed=True))
        d=workflow.review(self.db,self.reviewer,d['id'],dict(version=d['version'],decision='confirm',reviewerConfirmed=True))
        with patch.object(pdf_export,'data_dir',return_value=self.root):
            with patch.object(pdf_export,'render',side_effect=OSError('forced failure')):
                self.assertEqual(self.call(rv,path+'/pdf',{})[0],503)
            request=urllib.request.Request(self.base+path+'/pdf',data=b'{}',headers={'Content-Type':'application/json'})
            with rv.open(request) as response:
                self.assertEqual(response.headers['Content-Type'],'application/pdf')
                self.assertIn(d['recordNo'],response.headers['Content-Disposition'])
                self.assertTrue(response.read().startswith(b'%PDF-'))
        result=self.call(rv,'/api/records?status=confirmed&outcome=pass&pageSize=1')[1]
        self.assertEqual(result['total'],1)
        with admin.open(urllib.request.Request(self.base+'/api/audit/archive?action=export',data=b'{}',headers={'Content-Type':'application/json'})) as response:
            self.assertIn('attachment',response.headers['Content-Disposition'])
            data=json.loads(response.read());self.assertEqual(data['count'],2)
            self.assertEqual({v['result'] for v in data['entries']},{'failed','success'})
        self.assertEqual(self.call(rv,path)[1]['status'],'confirmed')


if __name__=="__main__":unittest.main(verbosity=2)
