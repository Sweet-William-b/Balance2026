"""使用临时服务、独立浏览器会话验证查询、审计和 PDF 下载入口。"""
import os
from pathlib import Path
import shutil
import subprocess
import threading
import unittest
from unittest.mock import patch
from http.server import ThreadingHTTPServer
from datetime import timedelta
import test_review_workflow as fixtures
from db import get_db, set_db, now, to_iso
from models import records as model
from server import Handler
from services import records, catalog, audit, pdf_export

NODE=shutil.which('node')
PLAYWRIGHT=Path(os.environ.get('BALANCE_PLAYWRIGHT_MODULE',''))
if not (PLAYWRIGHT/'package.json').is_file():
    PLAYWRIGHT=Path.home()/'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright'


@unittest.skipUnless(NODE and (PLAYWRIGHT/'package.json').is_file(),'真实页面测试需要 Node.js 与 Playwright（可设置 BALANCE_PLAYWRIGHT_MODULE）')
class UIFeaturesTest(unittest.TestCase):
    ready=fixtures.ReviewWorkflowTest.ready
    save=fixtures.ReviewWorkflowTest.save
    submit=fixtures.ReviewWorkflowTest.submit
    review=fixtures.ReviewWorkflowTest.review
    measurement_patch=fixtures.ReviewWorkflowTest.measurement_patch

    def test_query_audit_and_pdf_download(self):
        fixtures.ReviewWorkflowTest.setUp(self)
        previous=get_db();server=None;thread=None
        try:
            confirmed=self.review(self.submit(self.ready()))
            pending=self.submit(self.ready())
            records.save(self.db,self.op,dict(balanceId=self.balance['id']))
            other=catalog.save_balance(self.db,self.reviewer,dict(serialNo='F002',model='测试',department='测试',rangeType='single',internalCalibration='NA',effectiveAt=to_iso(now()-timedelta(days=2)),ranges=[dict(maxG=300,divisionMg=.1)],weights=[dict(nominalG=n,rangeIndex=1) for n in [200,50,10]]))
            other_record=records.save(self.db,self.op,dict(balanceId=other['id'],weightSetId=pending['weightSetId'],department='测试',videoStartedAt=pending['videoStartedAt'],videoStartConfirmed=True,identityNote='临时页面测试核实'))
            model.update(self.db,'verification',other_record['id'],dict(video_file_id=model.find(self.db,pending['id'])['video_file_id']))
            other_record=self.save(other_record,measurements=self.measurement_patch(pending),extras=dict(inner_calib_method='NA',inner_calib_result='na',cleanliness='ok',level_status='ok'))
            self.submit(other_record)
            for i in range(25):audit.record(self.db,actor=self.admin,action='config_change',target_type='ui_fixture',target_id=str(i),detail='页面分页测试')
            set_db(self.db);server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
            thread=threading.Thread(target=server.serve_forever);thread.start()
            with patch.object(pdf_export,'data_dir',return_value=self.root):
                result=subprocess.run([NODE,str(Path(__file__).with_name('ui_query_audit_pdf.cjs')),str(PLAYWRIGHT),f'http://127.0.0.1:{server.server_port}',confirmed['id'],str(self.root)],capture_output=True,text=True,encoding='utf-8',timeout=90)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            print(result.stdout)
        finally:
            if server:server.shutdown();server.server_close()
            if thread:thread.join()
            set_db(previous);fixtures.ReviewWorkflowTest.tearDown(self)


if __name__=='__main__':unittest.main(verbosity=2)
