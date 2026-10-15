"""SRS AT-06～11、15～18 的判定和状态事务回归。仅使用临时证据与临时库。"""
import hashlib
import json
import unittest
from datetime import timedelta
import test_workbench as fixtures
from db import new_id, now_iso, now, to_iso, DatabaseError
from models import records as model, accounts as people
from services import records, catalog, workflow
from services.errors import ValidationError, ConflictError, ForbiddenError
from api.routes import dispatch
from api.request import Request


class ReviewWorkflowTest(unittest.TestCase):
    setUp = fixtures.WorkbenchTest.setUp
    tearDown = fixtures.WorkbenchTest.tearDown
    save = fixtures.WorkbenchTest.save

    def ready(self, mode="NA", dual=False):
        effective = to_iso(now()-timedelta(days=2))
        self.balance = catalog.save_balance(self.db, self.reviewer, dict(version=self.balance["config_version"], serialNo="F001",
            model="测试型号", department="测试科室", rangeType="dual" if dual else "single", internalCalibration=mode,
            effectiveAt=effective, ranges=([dict(maxG=100, divisionMg=.1),dict(maxG=300,divisionMg=1)] if dual else [dict(maxG=300,divisionMg=.1)]),
            weights=[dict(nominalG=n, rangeIndex=2 if dual and n==200 else 1) for n in [200,50,10]]), self.balance["id"])
        ws=catalog.save_weight_set(self.db,self.reviewer,dict(setNo="TEST-SET-"+new_id()[:8],nominalsG=[200,50,10],effectiveAt=effective))
        d=records.save(self.db,self.op,dict(balanceId=self.balance["id"],weightSetId=ws["id"],department="测试科室",
            videoStartedAt=to_iso(now()-timedelta(hours=1)), videoStartConfirmed=True, identityNote="测试夹具：人工对照人员卡核实"))
        path=self.root/"fixture.mp4";path.write_bytes(b"test fixture only")
        fid=new_id();model.insert(self.db,"file_object",dict(id=fid,kind="video",abs_path=str(path),size_bytes=path.stat().st_size,
            sha256=hashlib.sha256(path.read_bytes()).hexdigest(),mime="video/mp4",verification_id=d["id"],created_at=now_iso()))
        model.update(self.db,"verification",d["id"],dict(video_file_id=fid))
        ms=[dict(seq=i+1,display=f"{n}.0000",unit="g",offset=i*10+5,reviewed=True,changeReason="人工对照测试视频逐次核实") for i,n in enumerate([200]*3+[50]*3+[10]*3)]
        d=self.save(d,measurements=ms,extras=dict(inner_calib_method=mode,inner_calib_result="na" if mode=="NA" else "pass",cleanliness="ok",level_status="ok"))
        self.assertTrue(d["evaluation"]["readyToSubmit"],d["evaluation"]["blockers"])
        return d

    def submit(self,d,**kwargs):
        return workflow.submit(self.db,self.op,d["id"],dict(version=d["version"],operatorConfirmed=True,**kwargs))

    def review(self,d,decision="confirm",reason="测试复核意见"):
        return workflow.review(self.db,self.reviewer,d["id"],dict(version=d["version"],decision=decision,reason=reason,reviewerConfirmed=True))

    def measurement_patch(self,d,seq=1,**values):
        return [dict(seq=m["seq"],display=m["display"],unit=m["unit"],offset=m["offset"],reviewed=m["reviewed"],changeReason=m["changeReason"],**{}) | (values if m["seq"]==seq else {}) for m in d["measurements"]]

    def test_decimal_mg_boundary_inclusive_and_last_digits(self):
        d=self.ready();d=self.save(d,measurements=self.measurement_patch(d,display="199900.0000",unit="mg",reviewed=True,changeReason="测试下边界"))
        self.assertEqual(d["evaluation"]["items"][0]["judgement"],"pass")
        self.assertEqual(d["measurements"][0]["display"],"199900.0000")
        d=self.save(d,measurements=self.measurement_patch(d,display="200.1000000000000000000000001",unit="g",reviewed=True,changeReason="测试精确上界之外"),remark="超限，停止使用")
        self.assertEqual(d["overallResult"],"fail")
        self.assertEqual(d["evaluation"]["items"][0]["judgement"],"fail")
        self.assertEqual(d["dailyReleaseStatus"],"unusable")

    def test_each_of_three_weights_accepts_exact_upper_and_lower(self):
        d=self.ready();ms=self.measurement_patch(d)
        for i,(low,high) in enumerate((("199.9","200.1"),("49.975","50.025"),("9.995","10.005"))):
            ms[i*3].update(display=low,reviewed=True,changeReason="测试下界")
            ms[i*3+1].update(display=high,reviewed=True,changeReason="测试上界")
        d=self.save(d,measurements=ms)
        self.assertEqual([i["judgement"] for i in d["evaluation"]["items"]],["pass"]*9)

    def test_one_failure_cannot_be_averaged_away_and_can_archive(self):
        d=self.ready();d=self.save(d,measurements=self.measurement_patch(d,display="200.1001",reviewed=True,changeReason="测试单次超限"),remark="超限报修")
        self.assertEqual(d["overallResult"],"fail")
        d=self.review(self.submit(d));self.assertEqual(d["status"],"confirmed");self.assertEqual(d["dailyReleaseStatus"],"unusable")

    def test_measurement_pass_but_cleaning_failure_blocks_release(self):
        d=self.ready();d=self.save(d,extras=dict(cleanliness="abnormal"),remark="污染，清洁后需重新校验")
        self.assertEqual(d["overallResult"],"pass");self.assertEqual(d["dailyReleaseStatus"],"unusable")
        self.assertEqual(self.review(self.submit(d))["dailyReleaseStatus"],"unusable")

    def test_missing_states_or_false_na_prevent_submission(self):
        d=self.ready(mode="manual");d=self.save(d,extras=dict(inner_calib_result="na"))
        self.assertFalse(d["evaluation"]["readyToSubmit"])
        with self.assertRaises(ValidationError): self.submit(d)
        d=self.save(d,extras=dict(inner_calib_result="pass"));self.assertTrue(d["evaluation"]["readyToSubmit"])

    def test_na_configuration_requires_na_result(self):
        d=self.ready();d=self.save(d,extras=dict(inner_calib_result="fail"),remark="测试不适用状态冲突")
        self.assertFalse(d["evaluation"]["readyToSubmit"])
        with self.assertRaises(ValidationError): self.submit(d)

    def test_identity_request_can_be_returned_without_authorizing(self):
        d=self.ready();model.update(self.db,"verification",d["id"],dict(recognized_operator_code="JY999"))
        d=workflow.request_identity(self.db,self.op,d["id"],dict(version=d["version"]))
        d=workflow.authorize_identity(self.db,self.reviewer,d["id"],dict(version=d["version"],reason="请补充人员卡证据",decision="reject",reviewerConfirmed=True))
        self.assertFalse(d["evaluation"]["identityReview"]["authorized"])
        self.assertIsNone(d["identityReviewRequestedAt"])
        with self.assertRaises(ValidationError): self.submit(d)

    def test_configuration_effective_versions_and_reconfirmation(self):
        d=self.ready();old=d["configuration"]
        self.balance=catalog.save_balance(self.db,self.reviewer,dict(version=self.balance["config_version"],serialNo="F001",model="新测试型号",department="测试科室",rangeType="single",internalCalibration="NA",effectiveAt=to_iso(now()-timedelta(hours=3)),ranges=[dict(maxG=400,divisionMg=.1)],weights=[dict(nominalG=n,rangeIndex=1) for n in [200,50,10]]),self.balance["id"])
        current=records.get(self.db,self.op,d["id"])
        self.assertEqual(current["configuration"],old);self.assertFalse(current["evaluation"]["readyToSubmit"])
        d=self.save(d,refreshConfig=True)
        self.assertEqual(d["configuration"]["balance_config_version"],self.balance["config_version"])
        self.assertTrue(all(not m["reviewed"] for m in d["measurements"]))

    def test_electronic_confirmation_keeps_person_names(self):
        d=self.review(self.submit(self.ready()))
        expected=d["operatorSignature"]
        self.db.execute("UPDATE user_account SET display_name='更名后的人员' WHERE id=?",(self.op["id"],))
        actual=records.get(self.db,self.op,d["id"])
        self.assertEqual(actual["operatorSignature"],expected)
        self.assertEqual(actual["operatorDetails"]["display_name"],expected["selectedOperator"]["display_name"])

    def test_abnormal_note_required(self):
        d=self.ready();d=self.save(d,extras=dict(level_status="abnormal"))
        self.assertTrue(any(b["field"]=="remark" for b in d["evaluation"]["blockers"]))
        with self.assertRaises(ValidationError): self.submit(d)

    def test_submit_requires_explicit_electronic_confirmation(self):
        d=self.ready()
        with self.assertRaises(ValidationError): workflow.submit(self.db,self.op,d["id"],dict(version=d["version"]))
        self.assertEqual(model.find(self.db,d["id"])["status"],"draft")

    def test_missing_ninth_reading_is_atomic(self):
        d=self.ready();d=self.save(d,measurements=self.measurement_patch(d,seq=9,display=None,reviewed=False,changeReason="测试缺失"))
        count=len(d["history"])
        with self.assertRaises(ValidationError): self.submit(d)
        row=model.find(self.db,d["id"]);self.assertEqual(row["status"],"draft");self.assertIsNone(row["operator_signed_at"])
        self.assertEqual(len(model.history(self.db,d["id"])),count)

    def test_reject_reason_resubmit_and_confirmation_lock(self):
        d=self.submit(self.ready())
        with self.assertRaises(ValidationError): self.review(d,"reject","")
        d=self.review(d,"reject","请核对末位数字");self.assertEqual(d["rejectReason"],"请核对末位数字")
        d=self.save(d,remark="已回看确认");d=self.submit(d);self.assertIn("resubmit",[v["change_type"] for v in d["history"]])
        d=self.review(d);self.assertTrue(d["lockedAt"]);self.assertTrue(d["operatorSignature"]);self.assertTrue(d["reviewerSignature"])
        with self.assertRaises(ConflictError): self.save(d,remark="试图覆盖")
        for sql,params in (("UPDATE verification SET remark='覆盖' WHERE id=?",(d["id"],)),
                           ("UPDATE verification_measurement SET raw_display_value='0' WHERE verification_id=?",(d["id"],)),
                           ("UPDATE verification_extra SET cleanliness='abnormal' WHERE verification_id=?",(d["id"],))):
            with self.assertRaises(DatabaseError): self.db.execute(sql,params)

    def test_pending_edit_withdraws_from_queue_and_stale_review_is_rejected(self):
        d=self.submit(self.ready());old=d
        with self.assertRaises(ValidationError): self.save(d,remark="修改待复核备注")
        d=self.save(d,remark="修改待复核备注",amendmentReason="补充处置说明")
        self.assertEqual(d["status"],"draft");self.assertIsNone(d["operatorSignature"])
        with self.assertRaises(ConflictError): self.review(old)
        d=self.review(self.submit(d));self.assertEqual(d["status"],"confirmed")

    def test_dual_range_assignment_is_controlled(self):
        d=self.ready(dual=True);self.assertEqual(d["evaluation"]["items"][0]["judgement"],"pass")
        m=model.measurements(self.db,d["id"])[0]
        self.db.execute("UPDATE verification_measurement SET range_id='wrong-range' WHERE id=?",(m["id"],))
        with self.assertRaises(ValidationError): self.submit(d)

    def test_person_mismatch_needs_reviewer_authorization(self):
        d=self.ready();model.update(self.db,"verification",d["id"],dict(recognized_operator_code="JY999"))
        d=records.get(self.db,self.op,d["id"])
        with self.assertRaises(ValidationError): self.submit(d)
        d=workflow.request_identity(self.db,self.op,d["id"],dict(version=d["version"]))
        status,payload=dispatch(Request(db=self.db,method="GET",path="/api/records",query={"scope":["pending"]},actor=self.reviewer))
        self.assertEqual(payload["records"][0]["id"],d["id"])
        d=workflow.authorize_identity(self.db,self.reviewer,d["id"],dict(version=d["version"],reason="测试卡片差异已核实",reviewerConfirmed=True))
        self.assertTrue(d["evaluation"]["identityReview"]["authorized"])
        self.assertEqual(self.submit(d)["status"],"pending_review")

    def test_identity_authorization_does_not_cover_later_identity_changes(self):
        d=self.ready();model.update(self.db,"verification",d["id"],dict(recognized_operator_code="JY999"))
        d=workflow.request_identity(self.db,self.op,d["id"],dict(version=d["version"]))
        d=workflow.authorize_identity(self.db,self.reviewer,d["id"],dict(version=d["version"],reason="核实",reviewerConfirmed=True))
        d=self.save(d,identityNote="变更了人员核实说明")
        self.assertFalse(d["evaluation"]["identityReview"]["authorized"])
        with self.assertRaises(ValidationError): self.submit(d)

    def test_duplicate_video_positions_are_blocked(self):
        d=self.ready();d=self.save(d,measurements=self.measurement_patch(d,seq=2,offset=5,reviewed=True,changeReason="测试重复位置"))
        with self.assertRaises(ValidationError): self.submit(d)

    def test_video_tampering_cannot_be_confirmed(self):
        d=self.submit(self.ready());(self.root/"fixture.mp4").write_bytes(b"tampered")
        with self.assertRaises(ValidationError): self.review(d)
        self.assertEqual(model.find(self.db,d["id"])["status"],"pending_review")

    def test_confirmed_decision_uses_frozen_evaluation(self):
        d=self.review(self.submit(self.ready()))
        self.db.execute("UPDATE balance SET status='disabled' WHERE id=?",(self.balance["id"],))
        self.assertEqual(records.get(self.db,self.op,d["id"])["evaluation"],d["evaluation"])

    def listing(self, actor, query=None):
        return dispatch(Request(db=self.db,method="GET",path="/api/records",query=query or {},actor=actor))[1]["records"]

    def test_listing_rechecks_configuration_without_writing_record(self):
        d=self.submit(self.ready());before=model.find(self.db,d["id"])
        catalog.save_balance(self.db,self.reviewer,dict(version=self.balance["config_version"],serialNo="F001",model="新型号",department="测试科室",rangeType="single",internalCalibration="NA",effectiveAt=to_iso(now()-timedelta(hours=3)),ranges=[dict(maxG=400,divisionMg=.1)],weights=[dict(nominalG=n,rangeIndex=1) for n in [200,50,10]]),self.balance["id"])
        for actor,query in ((self.op,{}),(self.reviewer,{"scope":["pending"]})):
            listed=self.listing(actor,query)[0];detail=records.get(self.db,actor,d["id"])
            self.assertEqual(listed["overall_result"],"undetermined")
            self.assertEqual(listed["overall_result"],detail["overallResult"])
            self.assertEqual(listed["release_status"],detail["dailyReleaseStatus"])
            self.assertEqual(listed["release_status"],"undetermined")
        self.assertEqual(model.find(self.db,d["id"]),before)

    def test_listing_rechecks_disabled_catalog_but_preserves_confirmed_conclusion(self):
        confirmed=self.review(self.submit(self.ready()))
        draft=self.ready();before=model.find(self.db,confirmed["id"])
        self.assertEqual(draft["dailyReleaseStatus"],"usable")
        self.db.execute("UPDATE balance SET status='disabled' WHERE id=?",(self.balance["id"],))
        rows={r["id"]:r for r in self.listing(self.op)}
        self.assertEqual(rows[draft["id"]]["release_status"],"undetermined")
        self.assertEqual(rows[confirmed["id"]]["overall_result"],"pass")
        self.assertEqual(rows[confirmed["id"]]["release_status"],"usable")
        self.assertEqual(model.find(self.db,confirmed["id"]),before)

    def test_role_permissions_are_enforced_at_api_boundary(self):
        d=self.ready()
        for actor,path,body in ((self.op,f"/api/records/{d['id']}/review",dict(decision="confirm")),
                                (self.admin,f"/api/records/{d['id']}/submit",dict(operatorConfirmed=True))):
            with self.assertRaises(ForbiddenError): dispatch(Request(db=self.db,method="POST",path=path,body=body,actor=actor))

    def test_controlled_correction_requires_approval_and_keeps_original(self):
        d=self.review(self.submit(self.ready()));original=model.find(self.db,d["id"])
        d=workflow.request_correction(self.db,self.op,d["id"],dict(version=d["version"],reason="申请纠正抄录末位"))
        c=d["corrections"][0]
        d=workflow.decide_correction(self.db,self.reviewer,c["id"],dict(decision="approve",reason="批准建立更正版本",reviewerConfirmed=True))
        self.assertEqual(model.find(self.db,d["id"]),original)
        child=records.get(self.db,self.op,d["relatedRecords"][0]["id"])
        self.assertEqual(child["correctsId"],d["id"]);self.assertEqual(child["status"],"draft")
        self.assertTrue(all(not m["reviewed"] for m in child["measurements"]))
        ms=[dict(seq=m["seq"],reviewed=True) for m in child["measurements"]]
        child=self.save(child,measurements=ms,remark="更正后重新核对")
        child=self.review(self.submit(child));self.assertEqual(child["status"],"confirmed")
        self.assertEqual(model.find(self.db,d["id"]),original)
        with self.assertRaises(ConflictError): workflow.decide_correction(self.db,self.reviewer,c["id"],dict(decision="approve",reason="重复点击",reviewerConfirmed=True))


if __name__ == "__main__": unittest.main(verbosity=2)
