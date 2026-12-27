-- 11-6 탈퇴 오류 수정 (11-1~11-4 실행 후. 파일 안에 SET ROLE 포함)
-- 탈퇴로 하위 표가 연쇄 삭제·수정될 때 pg_trigger_depth()가 1이라 11-4의 건너뛰기가 동작하지 않았고,
-- 탈퇴 함수 소유자(itdam_fn_auth)에게 users 수정 권한이 없어 탈퇴 전체가 실패했다. 사용자 행이 이미 없으면 건너뛴다.
SET ROLE itdam_owner;
BEGIN;
CREATE OR REPLACE FUNCTION app.touch_health_updated() RETURNS trigger
  LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE v_user bigint := CASE WHEN TG_OP = 'DELETE' THEN OLD.user_id ELSE NEW.user_id END;
BEGIN
  IF EXISTS (SELECT 1 FROM app.users WHERE id = v_user) THEN
    UPDATE app.users SET health_updated_at = now() WHERE id = v_user;
  END IF;
  RETURN NULL;
END $$;
COMMIT;
RESET ROLE;
