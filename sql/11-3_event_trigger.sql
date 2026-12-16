-- 잇담 MVP DB v0.5 — 3부: 권한 변경 자동 기록(이벤트 트리거)
-- (v0.6에서 바꾸지 않음. 노션 원본 그대로)
-- 실행 계정: Supabase는 postgres(SET ROLE 없이), 직접 설치한 PostgreSQL은 슈퍼유저.
--   이벤트 트리거는 원래 슈퍼유저만 만들 수 있다. Supabase는 supautils 확장이 postgres에게 이 작업을 허용한다.
-- 4부(접근 통제)보다 먼저 실행해야 4부의 GRANT·REVOKE가 모두 기록된다.
-- 알려진 한계
--   · 역할 생성·멤버십 변경(CREATE ROLE, GRANT 역할 TO …)은 이벤트 트리거가 잡지 못한다 → 1부 변경 시 배포 기록으로 남긴다.
--   · Supabase에서는 슈퍼유저(supabase_admin)와 플랫폼 예약 역할이 실행한 GRANT·REVOKE는 기록되지 않는다(supautils가 건너뜀).
-- 파일 전체가 한 트랜잭션이다. 중간에 실패하면 아무것도 남지 않는다.
BEGIN;
CREATE EVENT TRIGGER log_privilege_change ON ddl_command_end WHEN TAG IN ('GRANT', 'REVOKE')
  EXECUTE FUNCTION audit.log_privilege_change();

COMMIT;
