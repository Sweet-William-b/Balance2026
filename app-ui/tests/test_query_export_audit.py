"""AT-12/13/18/19：组合查询、锁定 PDF 和只读审计；全部使用临时数据库。"""
import hashlib
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
import threading
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs
from pypdf import PdfReader
import test_review_workflow as fixtures
from api.request import Request, FileResponse, DownloadResponse
from api.routes import dispatch
from db import now, to_iso, new_id, DatabaseError
from models import records as model, accounts as people
from services import records, accounts, catalog, audit, audit_query, pdf_export, workflow
from services.assessment_batch import AssessmentBatch
from services.errors import ValidationError, ConflictError, ForbiddenError


class QueryExportAuditTest(unittest.TestCase):
    setUp=fixtures.ReviewWorkflowTest.setUp
    tearDown=fixtures.ReviewWorkflowTest.tearDown
    ready=fixtures.ReviewWorkflowTest.ready
    save=fixtures.ReviewWorkflowTest.save
    submit=fixtures.ReviewWorkflowTest.submit
    review=fixtures.ReviewWorkflowTest.review
    measurement_patch=fixtures.ReviewWorkflowTest.measurement_patch

    def request(self,path,actor=None,method="GET",body=None):
        url,_,query=path.partition("?")
        return Request(db=self.db,actor=actor or self.op,method=method,path=url,query=parse_qs(query),body=body or {})

    def call(self,path,actor=None,method="GET",body=None):
        return dispatch(self.request(path,actor,method,body))[1]

    def export(self,d):
        with patch.object(pdf_export,"data_dir",return_value=self.root):
            return pdf_export.export(self.db,self.reviewer,d["id"])

    def locked_tables(self,ident):
        return {table:self.db.query(f"SELECT * FROM {table} WHERE "+("id=?" if table=="verification" else "verification_id=?"), (ident,))
            for table in ("verification","verification_measurement","verification_extra","verification_version")}

    def test_query_preserves_ownership_and_options_do_not_leak(self):
        d=self.ready();other=accounts.save_person(self.db,self.admin,dict(loginName="second",displayName="另一个人",password="Testing123",role="operator"))
        b=catalog.save_balance(self.db,self.reviewer,dict(serialNo="PRIVATE",model="测试",department="测试",rangeType="single",internalCalibration="NA",ranges=[dict(maxG=300,divisionMg=.1)],weights=[dict(nominalG=n,rangeIndex=1) for n in [200,50,10]]))
        foreign=records.save(self.db,other,dict(balanceId=b["id"]))
        own=self.call('/api/records')
        self.assertEqual([r['id'] for r in own['records']],[d['id']])
        for spoof in (f'operatorId={other["id"]}',f'balanceId={b["id"]}',f'operatorId={other["id"]}&scope=pending'):
            self.assertEqual(self.call('/api/records?'+spoof)['total'],0)
        opts=self.call('/api/records/filters')
        self.assertEqual([r['id'] for r in opts['balances']],[d['balanceId']])
        self.assertNotIn(other['id'],[r['id'] for r in opts['operators']])
        self.assertEqual(self.call('/api/records',self.reviewer)['total'],0)
        with self.assertRaises(ForbiddenError):self.call('/api/records',self.admin)
        with self.assertRaises(ForbiddenError):self.call('/api/records/filters',self.admin)

    def test_combined_filter_date_boundaries_result_status_and_paging(self):
        first=self.review(self.submit(self.ready()))
        second=self.ready();second=self.save(second,measurements=self.measurement_patch(second,display="200.1001",reviewed=True,changeReason="边界外测试"),remark="停止使用")
        # 第二台设备用于验证多选天平，不向正式环境植入任何台账。
        b=catalog.save_balance(self.db,self.reviewer,dict(serialNo="F002",model="测试",department="测试",rangeType="single",internalCalibration="NA",ranges=[dict(maxG=300,divisionMg=.1)],weights=[dict(nominalG=n,rangeIndex=1) for n in [200,50,10]]))
        third=records.save(self.db,self.op,dict(balanceId=b["id"]))
        day=model.find(self.db,first['id'])['verified_on']
        single=self.call(f'/api/records?balanceId={first["balanceId"]}')
        self.assertEqual(single['total'],2)
        multi=self.call(f'/api/records?balanceId={first["balanceId"]}&balanceId={b["id"]}&pageSize=1&page=2')
        self.assertEqual((multi['total'],len(multi['records']),multi['page']),(3,1,2))
        query=f'/api/records?balanceId={first["balanceId"]}&dateFrom={day}&dateTo={day}&operatorId={self.op["id"]}&status=confirmed&outcome=pass'
        result=self.call(query,self.reviewer)
        self.assertEqual([r['id'] for r in result['records']],[first['id']])
        self.assertEqual(result['counts']['confirmed'],1)
        self.assertEqual(self.call('/api/records?outcome=fail')['records'][0]['id'],second['id'])
        self.assertEqual(self.call('/api/records?dateTo=2000-01-01')['total'],0)
        self.assertEqual(self.call('/api/records?balanceId=missing&page=999')['page'],1)
        self.assertEqual(self.call('/api/records?scope=pending',self.reviewer)['records'],[])

    def test_query_rejects_invalid_filters(self):
        for query in ('dateFrom=2026-02-30','dateFrom=2026-2-01','dateFrom=2026-10-15&dateTo=2026-10-14','page=0','page=1.2','pageSize=101','status=fake','outcome=fake','scope=all'):
            with self.subTest(query=query),self.assertRaises(ValidationError):self.call('/api/records?'+query)

    def test_confirmed_list_uses_signed_operator_after_rename(self):
        d=self.review(self.submit(self.ready()))
        frozen=d['operatorDetails']['display_name']
        accounts.save_person(self.db,self.admin,dict(displayName='人员后来改名',role='operator',status='active'),self.op['id'])
        for query in ('','?outcome=pass'):
            row=self.call('/api/records'+query,self.reviewer)['records'][0]
            self.assertEqual(row['operator_name'],frozen)
            self.assertNotIn('operator_signature_json',row)
        self.assertEqual(records.get(self.db,self.reviewer,d['id'])['operatorDetails']['display_name'],frozen)

    def test_batch_assessment_matches_individual_including_running_retry(self):
        confirmed=self.review(self.submit(self.ready()))
        live=self.ready();live=self.save(live,measurements=self.measurement_patch(live,display='200.1001',reviewed=True,changeReason='超限测试'),remark='停止使用')
        draft=records.save(self.db,self.op,dict(balanceId=self.balance['id']))
        self.db.execute("UPDATE balance SET status='disabled' WHERE id=?",(self.balance['id'],))
        # 完成任务的视觉证据须在重试运行时保留，并继续检查候选取舍。
        from db import now_iso
        raw_dir=self.root/'raw';raw_dir.mkdir()
        raw_dir.joinpath('result.json').write_text(json.dumps(dict(balance_id='WRONG',visual_candidates=[dict(candidate_id='extra',group_index=None)])),encoding='utf-8')
        for run_id,status in (('done-fixture','done'),('retry-fixture','running')):
            model.insert(self.db,'recognition_run',dict(id=run_id,verification_id=live['id'],owner_id=self.op['id'],status=status,video_path=str(self.root/'fixture.mp4'),video_info='{}',output_dir=str(raw_dir),created_at=now_iso()))
        model.update(self.db,'verification',live['id'],dict(latest_run_id='retry-fixture'))
        rows=[model.find(self.db,d['id']) for d in (confirmed,live,draft)]
        context=AssessmentBatch(self.db,rows)
        for row in rows:
            self.assertEqual(workflow.assess(self.db,row),workflow.assess(self.db,row,context=context))
        self.assertTrue(any(b['message']=='识别正在运行' for b in workflow.assess(self.db,rows[1],context=context)['blockers']))

    def test_pagination_only_assesses_page_and_outcome_batches_reads(self):
        d=self.submit(self.ready());template=model.find(self.db,d['id'])
        ms=self.db.query('SELECT * FROM verification_measurement WHERE verification_id=?',(d['id'],))
        extra=model.extra(self.db,d['id'])
        with self.db.transaction():
            for i in range(1001):
                ident=new_id();model.insert(self.db,'verification',{**template,'id':ident,'record_no':'PERF'+str(i)})
                model.insert(self.db,'verification_extra',{**extra,'verification_id':ident})
                for m in ms:model.insert(self.db,'verification_measurement',{**m,'id':new_id(),'verification_id':ident})
        before=self.db.query('SELECT * FROM verification')
        for size in (1,20):
            sql=[];self.db._connection.set_trace_callback(sql.append)
            try:
                with patch.object(workflow,'assess',wraps=workflow.assess) as assess:
                    data=self.call(f'/api/records?pageSize={size}',self.reviewer)
                self.assertEqual(assess.call_count,size)
                self.assertEqual((data['total'],len(data['records'])),(1002,size))
                self.assertLess(len(sql),25)
                print(f'分页性能：1002 条，每页 {size} 条，SQL {len(sql)} 次')
            finally:self.db._connection.set_trace_callback(None)
        sql=[];self.db._connection.set_trace_callback(sql.append)
        try:
            result=self.call('/api/records?outcome=pass&pageSize=1',self.reviewer)
            self.assertEqual(result['total'],1002);self.assertLess(len(sql),70)
            print(f'结论筛选性能：1002 条，每页 1 条，SQL {len(sql)} 次')
        finally:self.db._connection.set_trace_callback(None)
        # 缓存仅限请求：停用后立即按现状重算，且查询不能写回历史记录。
        self.db.execute("UPDATE balance SET status='disabled' WHERE id=?",(self.balance['id'],))
        self.assertEqual(self.call('/api/records?outcome=pass',self.reviewer)['total'],0)
        self.assertEqual(self.call('/api/records?outcome=undetermined&pageSize=1',self.reviewer)['total'],1002)
        self.assertEqual(before,self.db.query('SELECT * FROM verification'))

    def test_query_uses_current_checks_but_confirmed_evaluation_stays_frozen(self):
        first=self.review(self.submit(self.ready()));second=self.submit(self.ready())
        self.db.execute("UPDATE balance SET status='disabled' WHERE id=?",(self.balance['id'],))
        rows={r['id']:r for r in self.call('/api/records',self.reviewer)['records']}
        self.assertEqual(rows[first['id']]['release_status'],'usable')
        self.assertEqual(rows[second['id']]['release_status'],'undetermined')
        self.assertEqual([r['id'] for r in self.call('/api/records?outcome=pass',self.reviewer)['records']],[first['id']])
        self.assertEqual([r['id'] for r in self.call('/api/records?outcome=undetermined',self.reviewer)['records']],[second['id']])

    def seed_audit(self):
        ids=[]
        for i in range(3):
            ids.append(audit.record(self.db,actor=self.admin,action='export',result='failed' if i<2 else 'success',target_type='test_archive',target_id='literal_%_object',before=dict(password_hash='NEVER_RETURN_HASH',nested=dict(token='NEVER_RETURN_TOKEN')),detail='归档测试'))
        return ids

    def test_audit_filters_detail_redaction_archive_and_append_only(self):
        ids=self.seed_audit();query='actor=admin&action=export&result=failed&targetType=test_archive&target=literal_%25_&pageSize=1'
        result=self.call('/api/audit?'+query,self.admin)
        self.assertEqual((result['total'],len(result['entries'])),(2,1))
        self.assertEqual(self.call('/api/audit?'+query+'&page=2',self.admin)['page'],2)
        entry=self.call('/api/audit/'+ids[0],self.admin)
        self.assertIn('[已隐去]',entry['before_value'])
        self.assertNotIn('NEVER_RETURN',json.dumps(entry))
        archive=self.call('/api/audit/archive?'+query,self.admin,'POST')
        self.assertIsInstance(archive,DownloadResponse)
        data=json.loads(archive.data);self.assertEqual(data['count'],2);self.assertEqual(len(data['entries']),2)
        self.assertNotIn('NEVER_RETURN',archive.data.decode())
        for stmt in ('UPDATE audit_log SET detail=\'覆盖\' WHERE id=?','DELETE FROM audit_log WHERE id=?'):
            with self.assertRaises(DatabaseError):self.db.execute(stmt,(ids[0],))
        self.assertEqual(self.call('/api/audit?target=missing',self.admin)['total'],0)
        # 极限合法日期也不应导致日期加一天溢出。
        self.assertGreaterEqual(self.call('/api/audit?dateFrom=0001-01-01&dateTo=9999-12-31',self.admin)['total'],3)
        self.assertEqual(self.call('/api/audit?dateTo=2000-01-01',self.admin)['total'],0)

    def test_audit_role_boundary_applies_to_every_endpoint(self):
        ident=self.seed_audit()[0]
        for actor in (self.op,self.reviewer):
            for path,method in (('/api/audit','GET'),('/api/audit/options','GET'),('/api/audit/'+ident,'GET'),('/api/audit/archive','POST')):
                with self.subTest(role=actor['role'],path=path),self.assertRaises(ForbiddenError):self.call(path,actor,method)
        self.assertIn('export',self.call('/api/audit/options',self.admin)['actions'])
        for query in ('action=invalid','result=invalid','dateFrom=2026-02-30','pageSize=0','dateFrom=2026-10-16&dateTo=2026-10-15'):
            with self.subTest(query=query),self.assertRaises(ValidationError):self.call('/api/audit?'+query,self.admin)

    def test_admin_audit_cannot_recover_business_data_via_any_endpoint(self):
        d=self.review(self.submit(self.ready()))
        with self.assertRaises(ForbiddenError):self.call('/api/records/'+d['id'],self.admin)
        business=records.get(self.db,self.reviewer,d['id'])
        marker='PRIVATE-BUSINESS-CONTENT'
        business.update(remark=marker,opaque_json=json.dumps(dict(raw=marker)))
        ident=audit.record(self.db,actor=self.reviewer,action='review',target_type='verification',target_id=d['id'],before=business,after=business,detail=marker)
        original=self.db.query_one('SELECT * FROM audit_log WHERE id=?',(ident,))
        responses=[self.call('/api/audit?target='+d['id'],self.admin),self.call('/api/audit/'+ident,self.admin),
            json.loads(self.call('/api/audit/archive?target='+d['id'],self.admin,'POST').data)]
        for response in responses:
            text=json.dumps(response,ensure_ascii=False)
            for private in (marker,'measurements','200.0000',business['videoUrl'],business['department']):self.assertNotIn(private,text)
        detail=responses[1];self.assertTrue(detail['contentRestricted'])
        self.assertEqual(json.loads(detail['after_value'])['status'],'confirmed')
        self.assertEqual(original,self.db.query_one('SELECT * FROM audit_log WHERE id=?',(ident,)))
        # 设备配置及未来新增对象同样默认收敛，人员管理日志仍可查看并屏蔽凭据。
        for kind in ('balance','weight_set','future_business'):
            entry=audit.record(self.db,actor=self.reviewer,action='config_change',target_type=kind,after=dict(model=marker),detail=marker)
            self.assertNotIn(marker,json.dumps(self.call('/api/audit/'+entry,self.admin)))
        user=audit.record(self.db,actor=self.admin,action='config_change',target_type='user_account',after=dict(display_name='人员管理可见',password_hash=marker))
        public=self.call('/api/audit/'+user,self.admin)
        self.assertIn('人员管理可见',public['after_value']);self.assertNotIn(marker,json.dumps(public))

    def test_pdf_requires_confirmed_record_and_reviewer_permission(self):
        d=self.ready();path='/api/records/'+d['id']+'/pdf'
        for actor in (self.op,self.admin):
            with self.assertRaises(ForbiddenError):self.call(path,actor,'POST')
        with self.assertRaises(ConflictError):self.call(path,self.reviewer,'POST')
        d=self.submit(d)
        with self.assertRaises(ConflictError):self.call(path,self.reviewer,'POST')
        d=self.review(d)
        with patch.object(pdf_export,'data_dir',return_value=self.root):
            response=self.call(path,self.reviewer,'POST')
        self.assertIsInstance(response,FileResponse);self.assertEqual(response.mime,'application/pdf')

    def test_pdf_exact_raw_unit_limits_times_and_frozen_identity(self):
        d=self.ready(dual=True);d=self.save(d,measurements=self.measurement_patch(d,display='199900.0000',unit='mg',reviewed=True,changeReason='按毫克保留原文'))
        d=self.review(self.submit(d));before=self.locked_tables(d['id'])
        self.db.execute("UPDATE user_account SET display_name='后来改名',status='disabled' WHERE id=?",(self.op['id'],))
        self.db.execute("UPDATE user_account SET display_name='复核改名' WHERE id=?",(self.reviewer['id'],))
        self.db.execute("UPDATE balance SET model='后来型号',department='后来科室',status='disabled' WHERE id=?",(self.balance['id'],))
        path,name=self.export(d);text='\n'.join(page.extract_text() for page in PdfReader(path).pages)
        for value in ('199900.0000','mg','199.9000','199.9','200.1','测试型号','测试科室','复核电子确认：复核','R1','R2',d['recordNo'],pdf_export.TEMPLATE,'SRS-1.0'):
            self.assertIn(value,text)
        for measurement in d['measurements']:
            self.assertIn(pdf_export.timestamp(measurement['measurementDatetime']),text)
        self.assertNotIn('后来',text);self.assertNotIn('复核改名',text)
        self.assertEqual(before,self.locked_tables(d['id']))
        row=self.db.query_one("SELECT * FROM file_object WHERE kind='pdf'")
        self.assertEqual(row['sha256'],hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertIn(d['recordNo'],name);self.assertIn('F001',name)
        self.assertEqual(self.db.scalar("SELECT COUNT(*) FROM audit_log WHERE action='export' AND result='success'"),1)

    def test_pdf_failure_cleans_partial_and_does_not_change_locked_record_retry_works(self):
        d=self.review(self.submit(self.ready()));before=self.locked_tables(d['id'])
        def fail(path,*args):path.write_bytes(b'partial');raise OSError('simulated disk error')
        with patch.object(pdf_export,'render',side_effect=fail),self.assertRaises(pdf_export.ExportError):self.export(d)
        self.assertEqual(before,self.locked_tables(d['id']))
        self.assertEqual(self.db.scalar("SELECT COUNT(*) FROM file_object WHERE kind='pdf'"),0)
        self.assertEqual(list((self.root/'exports').rglob('*.part')),[])
        self.assertEqual(self.db.scalar("SELECT COUNT(*) FROM audit_log WHERE action='export' AND result='failed'"),1)
        self.assertTrue(self.export(d)[0].is_file())

    def test_pdf_index_failure_rolls_back_file_and_allows_retry(self):
        d=self.review(self.submit(self.ready()));before=self.locked_tables(d['id'])
        with patch.object(pdf_export.audit,'record',side_effect=[RuntimeError('audit write failed'),None]),self.assertRaises(pdf_export.ExportError):self.export(d)
        self.assertEqual(self.db.scalar("SELECT COUNT(*) FROM file_object WHERE kind='pdf'"),0)
        self.assertEqual(list((self.root/'exports').rglob('*.pdf')),[])
        self.assertEqual(before,self.locked_tables(d['id']));self.assertTrue(self.export(d)[0].is_file())

    def test_concurrent_pdf_requests_produce_independent_valid_documents(self):
        d=self.review(self.submit(self.ready()));before=self.locked_tables(d['id']);barrier=threading.Barrier(2)
        def worker():
            try:
                barrier.wait(timeout=5)
                return pdf_export.export(self.db,self.reviewer,d['id'])[0]
            finally:self.db.close()
        with patch.object(pdf_export,'data_dir',return_value=self.root),ThreadPoolExecutor(max_workers=2) as pool:
            futures=[pool.submit(worker) for _ in range(2)];paths=[f.result(timeout=15) for f in futures]
        self.assertNotEqual(paths[0],paths[1])
        for path in paths:
            text='\n'.join(page.extract_text() for page in PdfReader(path).pages)
            self.assertIn(d['recordNo'],text);self.assertIn('复核电子确认',text);self.assertIn('200.0000',text)
        self.assertEqual(self.db.scalar("SELECT COUNT(*) FROM file_object WHERE kind='pdf'"),2)
        self.assertEqual(before,self.locked_tables(d['id']))

    def test_pdf_long_content_paginates_without_losing_text_and_has_page_marks(self):
        d=self.ready();remark=('分页备注：设备异常处置已核实。\n'*100)+'最后一条备注已保留'
        d=self.save(d,extras=dict(abnormal_note=remark));d=self.review(self.submit(d));path,_=self.export(d)
        pages=PdfReader(path).pages;self.assertGreater(len(pages),1)
        text='\n'.join(p.extract_text() for p in pages)
        self.assertIn('最后一条备注已保留',text);self.assertIn('复核电子确认',text)
        for i,page in enumerate(pages):
            self.assertIn(f'第 {i+1} 页',page.extract_text());self.assertIn(d['recordNo'],page.extract_text())


if __name__=='__main__':unittest.main(verbosity=2)
