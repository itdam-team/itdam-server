-- 11-7 보관 기간이 지난 데이터 자동 삭제 (11-1~11-6 실행 후. Supabase SQL Editor에서 postgres 그대로, SET ROLE 없이 전부 실행)
-- sec.purge_expired()를 매시간 17분에 부른다. 지우는 것: 24시간 지난 OCR 사진 키·결과, 만료·폐기된 QR 링크,
--   만료·폐기 30일 지난 세션, 30일 지난 알림 내역·발송 기록, 30일 지난 카카오 연결 끊기 작업(탈퇴자 회원번호).
-- 여러 번 실행해도 된다.
CREATE EXTENSION IF NOT EXISTS pg_cron;

-- 작업은 이 파일을 실행한 계정으로 돈다. 그 계정이 배치 역할(itdam_worker)로 바꿔 함수를 부르게 한다.
GRANT itdam_worker TO CURRENT_USER WITH INHERIT FALSE, SET TRUE;

SELECT cron.unschedule(jobid) FROM cron.job WHERE jobname = 'itdam-purge-expired';
SELECT cron.schedule('itdam-purge-expired', '17 * * * *', 'SET ROLE itdam_worker; SELECT sec.purge_expired();');

-- 확인: 한 번 바로 실행해 지운 건수를 보여 준다. scheduled가 1이고 오류가 없으면 성공
SET ROLE itdam_worker;
SELECT sec.purge_expired() AS purged_now;
RESET ROLE;
SELECT count(*) AS scheduled FROM cron.job WHERE jobname = 'itdam-purge-expired' AND active;
