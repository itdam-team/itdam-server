-- 로컬 테스트 DB 만들기(빈 PostgreSQL에서 psql로 한 번). 운영 DB에서 돌리지 말 것: 비밀번호와 동의 문서가 테스트용 값이다.
\set ON_ERROR_STOP on
\ir ../11-1_roles.sql
ALTER ROLE itdam_api PASSWORD 'local';
ALTER ROLE itdam_web PASSWORD 'local';
ALTER ROLE itdam_worker PASSWORD 'local';
SET ROLE itdam_owner;
\ir ../11-2_tables.sql
RESET ROLE;
\ir ../11-3_event_trigger.sql
SET ROLE itdam_owner;
\ir ../11-4_security.sql
\ir ../11-5_indexes.sql
\ir ../11-6_fix_withdraw.sql
\ir ../11-8_memo_items.sql
\ir ../11-9_report_view_time.sql
SET ROLE itdam_owner;
-- 지난 버전 · 현재 버전 · 아직 시행 전 버전
INSERT INTO ref.consent_documents (consent_type, version, title, url, required, effective_at)
SELECT t, v, t || ' 테스트 문서', 'https://example.com/' || t || '/' || v, t <> 'DOCTOR_VIEW', e
FROM unnest(ARRAY['TERMS','PRIVACY','HEALTH_DATA','DOCTOR_VIEW']) t,
     (VALUES ('test-old', now() - interval '2 days'), ('test-now', now() - interval '1 day'),
             ('test-next', now() + interval '100 years')) d(v, e);
