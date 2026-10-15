"""本轮受控配置、九次草稿、升级与任务的行为回归；仅使用临时库。"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import json
import threading
from datetime import timedelta

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
from db import connect, bootstrap, new_id, now_iso, now, DatabaseError
from db.migrate import _apply, MIGRATIONS, ensure_triggers
from services import accounts, catalog, records, recognition, auth
from services.errors import ValidationError, ConflictError, ForbiddenError
from services.errors import AuthError, NotFoundError
from api.routes import dispatch
from api.request import Request
from models import accounts as people, records as model
import job
from recognition_api import RecognitionResult, ProgressEvent


class WorkbenchTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=APP/".cache")
        self.root = Path(self.temp.name)
        self.db = connect(self.root/"test.db"); bootstrap(self.db)
        accounts.seed_initial_accounts(self.db); catalog.seed_f001(self.db)
        self.op = people.find_by_login(self.db,"operator")
        self.admin = accounts.bootstrap_admin(self.db,self.op,dict(loginName="admin",displayName="管理员",password="Testing123"))
        self.reviewer = accounts.save_person(self.db,self.admin,dict(loginName="reviewer",displayName="复核",password="Testing123",role="reviewer"))
        self.balance = catalog.data(self.db,self.op)["balances"][0]

    def tearDown(self):
        self.db.close_all(); self.temp.cleanup()

    def configured(self, maximum=300):
        return catalog.save_balance(self.db,self.reviewer,dict(version=self.balance["config_version"],serialNo="F001",model="测试型号",department="测试科室",rangeType="single",ranges=[dict(maxG=maximum,divisionMg="0.1")],weights=[dict(nominalG=n,rangeIndex=1) for n in [200,50,10]]),self.balance["id"])

    def draft(self, **kwargs):
        return records.save(self.db,self.op,dict(balanceId=self.balance["id"],**kwargs))

    def save(self, draft, **kwargs):
        return records.save(self.db,self.op,dict(version=draft["version"],**kwargs),draft["id"])

    def test_nine_empty_slots_no_invented_device_parameters(self):
        d=self.draft(); self.assertEqual(len(d["measurements"]),9)
        self.assertEqual([m["standard"] for m in d["measurements"]],[200]*3+[50]*3+[10]*3)
        self.assertTrue(all(m["display"] is None for m in d["measurements"]))
        self.assertIsNone(d["configuration"]["max_value_g"])
        self.assertTrue(d["warnings"])

    def test_configuration_snapshot_survives_catalog_update(self):
        self.balance=self.configured(); d=self.draft(); old=d["configuration"]
        self.balance=self.configured(500)
        self.assertEqual(records.get(self.db,self.op,d["id"])["configuration"],old)
        d=self.save(d,refreshConfig=True)
        self.assertEqual(d["configuration"]["max_value_g"],500)
        self.assertNotEqual(d["configuration"]["id"],old["id"])
        self.assertEqual(model.snapshot(self.db,old["id"]),old)
        with self.assertRaises(DatabaseError): self.db.execute("UPDATE config_snapshot_range SET max_value_g=9 WHERE snapshot_id=?",(old["id"],))

    def test_optimistic_save_and_original_correction_history(self):
        d=self.draft(videoStartedAt="2026-10-15T08:00:00+08:00",videoStartConfirmed=True)
        ms=[dict(seq=m["seq"],display=None,unit=None,offset=None,reviewed=False) for m in d["measurements"]]
        ms[0].update(display="200000.00",unit="mg",offset=12.345,reviewed=True)
        saved=self.save(d,measurements=ms);m=saved["measurements"][0]
        self.assertEqual(m["display"],"200000.00");self.assertEqual(m["measured"],200)
        self.assertIn("08:00:12.345",m["measurementDatetime"])
        with self.assertRaises(ConflictError): self.save(d)
        ms[0]["display"]="200001.00"
        with self.assertRaises(ValidationError): self.save(saved,measurements=ms)
        ms[0]["changeReason"]="回看视频核实小数位"
        changed=self.save(saved,measurements=ms)
        self.assertEqual(changed["measurements"][0]["originalDisplay"],"200000.00")
        self.assertEqual(changed["measurements"][0]["changeReason"],ms[0]["changeReason"])
        self.assertEqual(self.db.scalar("SELECT COUNT(*) FROM verification_version WHERE verification_id=?",(d["id"],)),3)

    def test_owner_and_role_isolation(self):
        d=self.draft();other=accounts.save_person(self.db,self.admin,dict(loginName="other",displayName="其他人",role="operator",password="Testing123"))
        with self.assertRaises(ForbiddenError): records.get(self.db,other,d["id"])
        with self.assertRaises(ForbiddenError): records.get(self.db,self.admin,d["id"])
        self.assertEqual(records.get(self.db,self.reviewer,d["id"])["id"],d["id"])
        self.assertEqual(len(model.list_records(self.db,self.reviewer["id"],all_records=True)),1)
        with self.assertRaises(ConflictError): accounts.bootstrap_admin(self.db,self.op,{})

    def test_identity_warning_precision_and_time_guard(self):
        d=self.draft();model.update(self.db,"verification",d["id"],dict(recognized_operator_code="JY999"))
        self.assertTrue(any("不一致" in w for w in records.get(self.db,self.op,d["id"])["warnings"]))
        self.assertEqual(records.normalized("0.0100","g"),("0.0100","0.0100",4))
        with self.assertRaises(ValidationError): records.source_offset(11,10)
        for bad in ("NaN","1e2","1,2"):
            with self.assertRaises(ValidationError): records.normalized(bad,"g")

    def test_password_retains_current_session_only(self):
        a=auth.login(self.db,login_name="operator",password="Balance2026")
        b=auth.login(self.db,login_name="operator",password="Balance2026")
        auth.change_own_password(self.db,user=self.op,current_password="Balance2026",new_password="Changed123",current_token=a["token"])
        self.assertIsNotNone(auth.resolve(self.db,a["token"]));self.assertIsNone(auth.resolve(self.db,b["token"]))

    def reset_password(self, actor, user_id, **values):
        return dispatch(Request(db=self.db,method="POST",path=f"/api/users/{user_id}/password",actor=actor,
            body=dict(newPassword="ResetPass123",confirmPassword="ResetPass123",resetConfirmed=True)|values))[1]

    def test_admin_password_reset_revokes_target_sessions_without_leaking_secrets(self):
        a=auth.login(self.db,login_name="operator",password="Balance2026")
        b=auth.login(self.db,login_name="operator",password="Balance2026")
        admin=auth.login(self.db,login_name="admin",password="Testing123")
        result=self.reset_password(self.admin,self.op["id"])
        self.assertTrue(result["user"]["must_change_pwd"])
        self.assertIsNone(auth.resolve(self.db,a["token"]));self.assertIsNone(auth.resolve(self.db,b["token"]))
        self.assertIsNotNone(auth.resolve(self.db,admin["token"]))
        with self.assertRaises(AuthError): auth.login(self.db,login_name="operator",password="Balance2026")
        new=auth.login(self.db,login_name="operator",password="ResetPass123")
        self.assertTrue(auth.resolve(self.db,new["token"])["user"]["must_change_pwd"])
        audit=self.db.query_one("SELECT * FROM audit_log WHERE target_id=? AND detail LIKE '管理员重置%'",(self.op["id"],))
        self.assertEqual(audit["actor_id"],self.admin["id"])
        self.assertNotIn("ResetPass123",json.dumps(result)+json.dumps(audit))
        self.assertNotIn("password_hash",result["user"])
        auth.change_own_password(self.db,user=self.op,current_password="ResetPass123",new_password="Personal123",current_token=new["token"])
        self.assertFalse(auth.resolve(self.db,new["token"])["user"]["must_change_pwd"])

    def test_password_reset_validation_is_atomic_and_authorized(self):
        session=auth.login(self.db,login_name="operator",password="Balance2026")
        original=people.find_by_login(self.db,"operator")
        for changes in (dict(resetConfirmed=False),dict(confirmPassword="Mismatch123"),dict(newPassword="weak",confirmPassword="weak")):
            body=dict(newPassword="ResetPass123",confirmPassword="ResetPass123",resetConfirmed=True)|changes
            with self.assertRaises(ValidationError):
                dispatch(Request(db=self.db,method="POST",path=f"/api/users/{self.op['id']}/password",actor=self.admin,body=body))
            self.assertEqual(people.find_by_login(self.db,"operator"),original)
            self.assertIsNotNone(auth.resolve(self.db,session["token"]))
        for actor in (self.op,self.reviewer):
            with self.assertRaises(ForbiddenError): self.reset_password(actor,self.op["id"])
        self.assertEqual(self.db.scalar("SELECT COUNT(*) FROM audit_log WHERE action='access_denied' AND target_id LIKE '%/password'"),2)
        with self.assertRaises(NotFoundError): self.reset_password(self.admin,"missing")

    def test_password_reset_preserves_disabled_status_and_handles_current_admin(self):
        self.db.execute("UPDATE user_account SET status='disabled' WHERE id=?",(self.reviewer["id"],))
        self.reset_password(self.admin,self.reviewer["id"])
        self.assertEqual(people.find_by_id(self.db,self.reviewer["id"])["status"],"disabled")
        with self.assertRaises(AuthError): auth.login(self.db,login_name="reviewer",password="ResetPass123")
        session=auth.login(self.db,login_name="admin",password="Testing123")
        self.reset_password(self.admin,self.admin["id"])
        self.assertIsNone(auth.resolve(self.db,session["token"]))
        self.assertTrue(auth.login(self.db,login_name="admin",password="ResetPass123")["token"])

    def test_run_recovery_and_durable_result(self):
        d=self.draft();rid=new_id();out=self.root/"run";out.mkdir()
        model.insert(self.db,"recognition_run",dict(id=rid,verification_id=d["id"],owner_id=self.op["id"],status="running",video_path="test.mp4",output_dir=str(out),video_info='{}',created_at=now_iso()))
        self.assertEqual(model.recover_runs(self.db),1)
        self.assertEqual(model.run(self.db,rid)["status"],"interrupted")
        raw=dict(measurements=[dict(status="unmatched",measurement_index=i%3+1,group_index=i//3+1) for i in range(9)])
        (out/"result.json").write_text(json.dumps(raw),encoding="utf-8")
        model.update(self.db,"recognition_run",rid,dict(status="done"))
        payload=recognition.result(self.db,self.op,rid)
        self.assertEqual(payload["total"],9);self.assertEqual(payload["matched"],0)

    def test_v1_upgrade_preserves_existing_children(self):
        db=connect(self.root/"old.db");_apply(db,MIGRATIONS[0]);ensure_triggers(db)
        accounts.seed_initial_accounts(db);uid=people.find_by_login(db,"operator")["id"]
        vid,sid=new_id(),new_id()
        db.execute("INSERT INTO verification(id,record_no,status,version_no,created_at,created_by) VALUES(?,?,'draft',1,?,?)",(vid,'OLD',now_iso(),uid))
        db.execute("INSERT INTO config_snapshot(id,verification_id,balance_serial_no,captured_at) VALUES(?,?,'F001',?)",(sid,vid,now_iso()))
        db.execute("INSERT INTO config_snapshot_weight(id,snapshot_id,nominal_g,lower_limit_g,upper_limit_g,repeat_count) VALUES(?,?,200,199.9,200.1,3)",(new_id(),sid))
        db.execute("INSERT INTO verification_measurement(id,verification_id,seq,group_index,repeat_index,nominal_g,raw_display_value,raw_display_unit) VALUES(?,?,1,1,1,200,'200.0000','g')",(new_id(),vid))
        info=bootstrap(db);self.assertEqual(info["applied"],[m.version for m in MIGRATIONS if m.version > 1]);self.assertEqual(db.query("PRAGMA foreign_key_check"),[])
        self.assertEqual(model.measurements(db,vid)[0]["raw_display_value"],"200.0000")
        self.assertEqual(model.snapshot(db,sid)["weights"][0]["nominal_g"],200)
        db.close_all()

    def test_event_cursor_remains_monotonic_when_capped(self):
        j=job.Job("test.mp4",self.root/"job")
        with patch.object(job,"EVENT_LIMIT",2):
            for i in range(5): j._on_progress(ProgressEvent(raw=str(i),elapsed=i))
        p=j.poll(3,0);self.assertEqual(p["event_total"],5);self.assertEqual([e["raw"] for e in p["events"]],["3","4"])

    def test_start_reserves_worker_before_thread_is_started(self):
        entered,release=threading.Event(),threading.Event()
        def paused_start(task):
            entered.set();self.assertTrue(release.wait(3))
        captured=[]
        with patch.object(job,"_current",None),patch.object(job,"RUNS_DIR",self.root/"jobs"),patch.object(job.Job,"start",paused_start):
            worker=threading.Thread(target=lambda:captured.append(job.start("same.mp4")))
            worker.start();self.assertTrue(entered.wait(2))
            try:
                with self.assertRaises(RuntimeError): job.start("same.mp4")
            finally: release.set();worker.join(3)
            captured[0].status="done"
            second=job.start("same.mp4")
            self.assertNotEqual(captured[0].output_dir,second.output_dir)

    def test_early_stop_does_not_deadlock_process_callback(self):
        j=job.Job("test.mp4",self.root/"job");j.status="running";self.assertTrue(j.stop())
        process=object()
        acquired=[]
        def terminate_probe(p):
            got=j._lock.acquire(timeout=.2);acquired.append(got)
            if got: j._lock.release()
        with patch.object(job,"terminate",side_effect=terminate_probe) as terminate:
            j._on_process(process)
            terminate.assert_called_once_with(process)
        self.assertEqual(acquired,[True])
        j._accepting_stop=False;self.assertFalse(j.stop())


if __name__ == "__main__": unittest.main(verbosity=2)
