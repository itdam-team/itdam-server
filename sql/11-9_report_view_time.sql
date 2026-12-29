-- 11-9 웹 레포트 열람 시간: 처음 연 때부터 30분 (11-1~11-6 실행 후. 파일 안에 SET ROLE 포함)
-- QR은 발급 뒤 10분 안에 찍어야 열린다. 처음 열리면 expires_at을 '연 시각 + 열람 시간'으로 바꾼다.
-- 이 코드를 배포하기 전에 한 번만 실행한다. 먼저 실행해도 지금 서버는 그대로 동작한다.
SET ROLE itdam_owner;
BEGIN;
ALTER TABLE app.share_links ADD COLUMN opened_at TIMESTAMPTZ;   -- 처음 연 시각. NULL이면 아직 안 연 QR

CREATE POLICY fn_public_open ON app.share_links FOR UPDATE TO itdam_fn_public USING (true) WITH CHECK (true);
GRANT UPDATE (opened_at, expires_at) ON app.share_links TO itdam_fn_public;

-- 웹 레포트를 열고 내용을 준다. 처음이면 열람 시간을 시작하고, 다시 열면 남은 시간 그대로다.
-- 만료·폐기·없는 토큰, 의료진 열람 동의 철회는 모두 NULL(→ API는 410)
CREATE FUNCTION sec.open_report(p_token_hash bytea, p_view_minutes int) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  UPDATE app.share_links SET opened_at = now(), expires_at = now() + make_interval(mins => p_view_minutes)
   WHERE token_hash = p_token_hash AND opened_at IS NULL AND revoked_at IS NULL AND expires_at > now();
  RETURN sec.public_card(p_token_hash);
END $$;
REVOKE ALL ON FUNCTION sec.open_report(bytea, int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION sec.open_report(bytea, int) TO itdam_web;
GRANT CREATE ON SCHEMA sec TO itdam_fn_public;   -- 소유권 이전에 필요, 아래에서 회수
ALTER FUNCTION sec.open_report(bytea, int) OWNER TO itdam_fn_public;
REVOKE CREATE ON SCHEMA sec FROM itdam_fn_public;
COMMIT;
RESET ROLE;
