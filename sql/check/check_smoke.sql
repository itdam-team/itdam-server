\set ON_ERROR_STOP 1
\pset pager off
SET ROLE itdam_api;
-- 로그인 두 명(u1 구글, u2 카카오)
SELECT * FROM sec.login('google','g-sub-1','11111111-1111-1111-1111-111111111111', sha256('r1'), now()+interval '60 days');
SELECT * FROM sec.login('kakao','k-sub-2','22222222-2222-2222-2222-222222222222', sha256('r2'), now()+interval '60 days');
-- 같은 계정 재로그인(같은 기기) → 이전 세션 RELOGIN
SELECT * FROM sec.login('google','g-sub-1','11111111-1111-1111-1111-111111111111', sha256('r1b'), now()+interval '60 days');
SELECT id, user_id, revoke_reason FROM account.auth_sessions ORDER BY id;

BEGIN;
SELECT set_config('app.user_id','1',true), set_config('app.session_id','3',true);
INSERT INTO app.user_profiles (user_id,name,birth_date,sex,blood_abo,blood_rh) VALUES (1,'홍길동','1958-03-01','M','A','POS');
UPDATE app.users SET signup_step='DONE' WHERE id=1;
INSERT INTO app.user_consents (user_id,consent_type,doc_version) VALUES (1,'DOCTOR_VIEW','2026-12-01'),(1,'TERMS','2026-12-01');
INSERT INTO app.intake_answers VALUES (1,'DIAGNOSIS','YES',now()),(1,'DRUG_REACTION','YES',now()),(1,'SURGERY','NO',now()),(1,'ADMISSION','NO',now()),(1,'IMPLANT','YES',now());
INSERT INTO app.user_diagnoses (user_id,disease_code,period_type,period_year,hospital_name,treatment_status) VALUES (1,'HTN','YEAR',2022,'예시의원','TREATING');
INSERT INTO app.drug_reactions (user_id,drug_name,symptom) VALUES (1,'CT 조영제','어지러움'),(1,NULL,'두드러기');
INSERT INTO app.implants (user_id,device_type,period_type,period_year) VALUES (1,'스텐트','YEAR',2021);
INSERT INTO app.ocr_jobs (user_id,status,image_object_key,captured_on) VALUES (1,'DONE','photos/1/a.jpg',current_date);
INSERT INTO app.med_bundles (user_id,name,start_date,notify,source,ocr_job_id) VALUES (1,'고혈압약',current_date-3,true,'PHOTO',1);
INSERT INTO app.medications (bundle_id,user_id,name,dose_text,meal_relation,image_url) VALUES (1,1,'가스티인씨알정','1알','BEFORE','https://x.example/a.png');
INSERT INTO app.medication_schedules (user_id,medication_id,valid_from,slots,continuous) VALUES (1,1,'0001-01-01','{MORNING,DINNER}',true);
INSERT INTO app.dose_checks (user_id,medication_id,dose_date,slot) VALUES (1,1,current_date,'MORNING');
INSERT INTO app.appointments (user_id,kind,hospital_text,appt_date,disease_choice,measurement_type) VALUES (1,'VISIT','예시의원',current_date,'HTN','BP');
INSERT INTO app.appointment_memos (appointment_id,user_id,questions) VALUES (1,1,'["질문"]');
INSERT INTO app.vital_measurements (user_id,appointment_id,type,systolic,diastolic,measured_at) VALUES (1,1,'BP',130,85,now());
INSERT INTO app.visit_summaries (appointment_id,user_id,heard_explanation) VALUES (1,1,'설명');
INSERT INTO app.share_settings (user_id) VALUES (1);
INSERT INTO app.share_links (user_id,token_hash,expires_at) VALUES (1,sha256('TOKEN'),now()+interval '10 minutes');
SELECT sec.register_push_token('11111111-1111-1111-1111-111111111111','android','fcm-1');
COMMIT;

-- RLS: u2로는 u1 행이 안 보이고, u1 행을 만들 수 없음
BEGIN;
SELECT set_config('app.user_id','2',true);
SELECT 'u2 sees profiles' AS chk, count(*) FROM app.user_profiles;
SELECT 'u2 sees meds' AS chk, count(*) FROM app.medications;
SAVEPOINT a;
DO $$ BEGIN INSERT INTO app.drug_reactions (user_id,symptom) VALUES (1,'x'); RAISE NOTICE 'FAIL: cross-user insert allowed';
EXCEPTION WHEN insufficient_privilege THEN RAISE NOTICE 'OK: cross-user insert blocked'; END $$;
-- 남의 묶음에 약 붙이기(복합 FK)
DO $$ BEGIN INSERT INTO app.med_bundles (user_id,name,start_date,notify,source) VALUES (2,'b',current_date,true,'MANUAL');
  INSERT INTO app.medications (bundle_id,user_id,name,dose_text) VALUES (1,2,'x','1알'); RAISE NOTICE 'FAIL: cross bundle';
EXCEPTION WHEN foreign_key_violation THEN RAISE NOTICE 'OK: cross-user bundle FK blocked'; END $$;
ROLLBACK;
-- 컨텍스트 없으면 0행
SELECT 'no ctx sees' AS chk, count(*) FROM app.user_profiles;
-- 세션 해시 칸은 API가 못 읽음
DO $$ BEGIN PERFORM refresh_token_hash FROM account.auth_sessions; RAISE NOTICE 'FAIL: hash readable';
EXCEPTION WHEN insufficient_privilege THEN RAISE NOTICE 'OK: refresh hash not readable by api'; END $$;
DO $$ BEGIN DELETE FROM app.users WHERE id=1; RAISE NOTICE 'FAIL: api deleted user';
EXCEPTION WHEN insufficient_privilege THEN RAISE NOTICE 'OK: api cannot delete users'; END $$;

-- 토큰 갱신
SELECT outcome, user_id, session_id FROM sec.rotate_session(sha256('r1b'), sha256('r1c'), '\x01', now()+interval '60 days');
SELECT outcome, user_id, session_id, grace_token_enc FROM sec.rotate_session(sha256('r1b'), sha256('zz'), '\x02', now()+interval '60 days');
SELECT outcome FROM sec.rotate_session(sha256('r1b'), sha256('zz'), '\x02', now()+interval '60 days', interval '0');
SELECT outcome FROM sec.rotate_session(sha256('r1c'), sha256('zz'), '\x02', now()+interval '60 days');
SELECT outcome FROM sec.rotate_session(sha256('nope'), sha256('zz'), '\x02', now()+interval '60 days');
RESET ROLE;

SET ROLE itdam_web;
SELECT jsonb_pretty(sec.public_card(sha256('TOKEN')));
SELECT 'bad token' AS chk, sec.public_card(sha256('BAD')) IS NULL AS is_null;
DO $$ BEGIN PERFORM 1 FROM app.users; RAISE NOTICE 'FAIL: web reads tables';
EXCEPTION WHEN insufficient_privilege THEN RAISE NOTICE 'OK: web cannot read tables'; END $$;
RESET ROLE;

SET ROLE itdam_worker;
SELECT * FROM sec.due_medication_reminders(current_date,'MORNING');
SELECT * FROM sec.due_medication_reminders(current_date,'LUNCH');
SELECT * FROM sec.due_appointment_reminders(current_date);
SELECT sec.record_notification(1,'MEDICATION','MED:'||current_date||':MORNING','아침 약','고혈압약',current_date,NULL) AS first;
SELECT sec.record_notification(1,'MEDICATION','MED:'||current_date||':MORNING','아침 약','고혈압약',current_date,NULL) AS dup;
SELECT 'after record' AS chk, count(*) FROM sec.due_medication_reminders(current_date,'MORNING');
SELECT * FROM sec.push_tokens_for(ARRAY[1,2]::bigint[]);
SELECT sec.fail_stale_ocr();
SELECT sec.purge_expired(now()+interval '2 days');
SELECT object_key FROM ops.storage_deletions;
RESET ROLE;

-- 건강정보 수정일 트리거
SELECT id, health_updated_at IS NOT NULL AS touched FROM app.users ORDER BY id;

-- 탈퇴: u2(카카오)에 사진 하나 넣고 탈퇴
SET ROLE itdam_api;
BEGIN; SELECT set_config('app.user_id','2',true);
INSERT INTO app.ocr_jobs (user_id,status,image_object_key,captured_on) VALUES (2,'PENDING','photos/2/b.jpg',current_date);
SELECT sec.withdraw();
COMMIT;
RESET ROLE;
SELECT 'users left' AS chk, array_agg(id) FROM app.users;
SELECT provider, provider_subject FROM ops.social_unlink_jobs;
SELECT object_key FROM ops.storage_deletions ORDER BY id;
SELECT count(*) AS privilege_log_rows FROM audit.privilege_log;
