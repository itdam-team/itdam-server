-- 11-5 인덱스 보강 (11-1~11-4 실행 후, SET ROLE itdam_owner 상태로 실행)
-- 1) 진료·OCR 삭제 때 연결된 행을 찾는 인덱스  2) 회원탈퇴 때 user_id로 지우는 인덱스
SET ROLE itdam_owner;
BEGIN;
CREATE INDEX ix_noti_appt      ON app.notifications (user_id, appointment_id) WHERE appointment_id IS NOT NULL;
CREATE INDEX ix_summary_next   ON app.visit_summaries (user_id, next_appointment_id);
CREATE INDEX ix_bundles_ocr    ON app.med_bundles (user_id, ocr_job_id) WHERE ocr_job_id IS NOT NULL;
CREATE INDEX ix_sched_user     ON app.medication_schedules (user_id);
CREATE INDEX ix_memos_user     ON app.appointment_memos (user_id);
CREATE INDEX ix_vitals_user    ON app.vital_measurements (user_id);
COMMIT;
