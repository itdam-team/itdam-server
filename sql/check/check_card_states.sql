\set ON_ERROR_STOP 1
SELECT id, user_id, device_id, revoke_reason FROM account.auth_sessions ORDER BY id;
-- 먹는 약 상태: 약이 모두 끝나면 NONE, 묶음을 지우고 답이 YES면 NOT_ENTERED, 답 NO면 NONE
SET ROLE itdam_api;
BEGIN; SELECT set_config('app.user_id','1',true);
UPDATE app.medication_schedules SET continuous=false, duration_days=1;  -- start_date-3 + 1일 → 끝남
INSERT INTO app.intake_answers VALUES (1,'CURRENT_MEDS','YES',now());
COMMIT; RESET ROLE;
INSERT INTO app.share_links (user_id,token_hash,expires_at) VALUES (1,sha256('T2'),now()+interval '10 minutes');
SET ROLE itdam_web; SELECT 'ended' AS c, sec.public_card(sha256('T2'))->'medications'; RESET ROLE;
SET ROLE itdam_api; BEGIN; SELECT set_config('app.user_id','1',true); UPDATE app.med_bundles SET deleted_on=current_date; COMMIT; RESET ROLE;
SET ROLE itdam_web; SELECT 'deleted+YES' AS c, sec.public_card(sha256('T2'))->'medications'; RESET ROLE;
SET ROLE itdam_api; BEGIN; SELECT set_config('app.user_id','1',true); UPDATE app.intake_answers SET answer='NO' WHERE question='CURRENT_MEDS';
UPDATE app.share_settings SET show_blood_type=false, show_history=false; COMMIT; RESET ROLE;
SET ROLE itdam_web; SELECT 'deleted+NO, blood/history off' AS c, sec.public_card(sha256('T2')) - 'drug_reactions' - 'diagnoses'; RESET ROLE;
-- 동의 철회 → NULL
SET ROLE itdam_api; BEGIN; SELECT set_config('app.user_id','1',true); UPDATE app.user_consents SET withdrawn_at=now() WHERE consent_type='DOCTOR_VIEW'; COMMIT; RESET ROLE;
SET ROLE itdam_web; SELECT 'consent withdrawn' AS c, sec.public_card(sha256('T2')) IS NULL AS is_null; RESET ROLE;
