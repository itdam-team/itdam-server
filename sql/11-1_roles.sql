-- 잇담 MVP DB v0.5 — 1부: 역할·확장·접속 권한
-- (v0.6에서 바꾸지 않음. 노션 원본 그대로)
-- 실행 계정: Supabase는 postgres(대시보드 SQL Editor 또는 직접 연결), 직접 설치한 PostgreSQL은 슈퍼유저.
-- 원칙: 앱이 쓰는 역할에는 SUPERUSER·BYPASSRLS를 주지 않는다. 예외는 읽기 전용 백업 계정(itdam_backup) 하나.
-- 파일 전체가 한 트랜잭션이다. 중간에 실패하면 아무것도 남지 않으므로, 원인을 고친 뒤 그대로 다시 실행하면 된다.
-- 성공한 뒤 다시 실행하면 'role already exists'로 멈춘다(처음 한 번만 실행하는 파일).
BEGIN;

-- 약 이름 검색용 확장. Supabase 권장 위치인 extensions 스키마에 둔다.
CREATE SCHEMA IF NOT EXISTS extensions;
CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA extensions;
-- 대시보드 등에서 이미 다른 스키마(public 등)에 켜 두었으면 extensions로 옮긴다. 옮길 수 없으면 이유를 알리고 멈춘다.
DO $$
DECLARE cur_schema text;
BEGIN
  SELECT n.nspname INTO cur_schema FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace WHERE e.extname = 'pg_trgm';
  IF cur_schema <> 'extensions' THEN
    BEGIN
      ALTER EXTENSION pg_trgm SET SCHEMA extensions;
    EXCEPTION WHEN insufficient_privilege THEN
      RAISE EXCEPTION 'pg_trgm이 % 스키마에 켜져 있어 옮길 수 없음. 대시보드 Database > Extensions에서 pg_trgm을 끈 뒤 이 파일을 다시 실행할 것', cur_schema;
    END;
  END IF;
END $$;

CREATE ROLE itdam_owner     NOLOGIN;            -- 모든 객체의 소유자. 마이그레이션 때만 SET ROLE
CREATE ROLE itdam_migrator  LOGIN;              -- 배포 파이프라인 계정 → itdam_owner로 SET ROLE
CREATE ROLE itdam_api       LOGIN NOINHERIT;    -- FastAPI 일반 요청(로그인한 사용자 대신 동작)
CREATE ROLE itdam_web       LOGIN NOINHERIT;    -- 웹 열람 페이지(6-04) 전용. 함수 하나만 실행
CREATE ROLE itdam_worker    LOGIN NOINHERIT;    -- 알림·정리 배치. 함수와 파일 삭제 대기열만
CREATE ROLE itdam_fn_auth   NOLOGIN;            -- 로그인·세션·푸시 토큰 함수의 소유자
CREATE ROLE itdam_fn_public NOLOGIN;            -- 웹 열람 함수의 소유자(읽기만)
CREATE ROLE itdam_fn_worker NOLOGIN;            -- 배치 함수·탈퇴 트리거의 소유자
CREATE ROLE itdam_auditor   NOLOGIN;            -- 감사 기록 열람(개인정보 보호책임자 등)
CREATE ROLE itdam_staff     NOLOGIN;            -- 운영자 계정 묶음. 사용자 데이터 권한 없음
-- 매일 백업(pg_dump) 전용. RLS가 켜진 표를 통째로 읽어야 해서 BYPASSRLS가 필요하다. 쓰기는 막는다.
CREATE ROLE itdam_backup    LOGIN NOINHERIT BYPASSRLS;
GRANT pg_read_all_data TO itdam_backup WITH INHERIT TRUE;
ALTER ROLE itdam_backup SET default_transaction_read_only = on;

-- 소유자는 함수 소유권을 넘기기 위해 SET ROLE만 가능하고 권한·RLS 정책은 물려받지 않는다(PostgreSQL 16 이상 문법).
GRANT itdam_fn_auth, itdam_fn_public, itdam_fn_worker TO itdam_owner WITH INHERIT FALSE, SET TRUE;
GRANT itdam_owner TO itdam_migrator WITH INHERIT FALSE, SET TRUE;
-- 이 파일을 실행하는 관리자 계정(Supabase의 postgres)이 2·4부를 itdam_owner로 실행할 수 있게 한다.
GRANT itdam_owner TO CURRENT_USER WITH INHERIT FALSE, SET TRUE;

GRANT USAGE ON SCHEMA extensions TO itdam_owner, itdam_api;
-- API 계정의 검색 경로를 고정한다. 표는 항상 스키마를 붙여 쓰고(app.medications), 확장 함수·연산자만 경로로 찾는다.
ALTER ROLE itdam_api SET search_path = extensions, pg_temp;

-- 접속 권한. Supabase의 postgres DB는 플랫폼 역할들도 쓰므로 PUBLIC에서 회수하지 않는다.
DO $$ BEGIN
  EXECUTE format('GRANT CONNECT ON DATABASE %I TO itdam_api, itdam_web, itdam_worker, itdam_migrator, itdam_backup', current_database());
  EXECUTE format('GRANT CREATE ON DATABASE %I TO itdam_owner', current_database());  -- 스키마 생성용
END $$;

COMMIT;

-- 로그인 역할의 비밀번호는 이 파일에 적지 않는다. 실행 후 관리자가 따로 설정한다.
--   ALTER ROLE itdam_api PASSWORD '...';  (itdam_web, itdam_worker, itdam_migrator, itdam_backup도 같은 방식)
