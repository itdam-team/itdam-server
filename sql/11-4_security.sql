-- 잇담 MVP DB v0.6 — 4부: 접근 통제(RLS·권한·보안 함수·감사). SET ROLE itdam_owner 상태로 실행
-- v0.6 (12/16): 2부 v0.6 표(DB 명세 v0.3.1)에 맞춰 정책·권한·sec 함수를 다시 씀. 구조(역할 분리, RLS, SECURITY DEFINER, 감사)는 v0.5 그대로.
-- 근거: 개인정보 보호법 제23조·제29조, 개인정보의 안전성 확보조치 기준 제5조~제8조, PostgreSQL 16 Row Security Policies
-- 파일 전체가 한 트랜잭션이다. 중간에 실패하면 아무것도 남지 않는다.
BEGIN;

-- ───────── 2-1. 요청 컨텍스트 ─────────
-- API는 트랜잭션마다 맨 처음에 SELECT set_config('app.user_id', <JWT sub>, true), set_config('app.session_id', <JWT sid>, true)
-- 를 실행한다(트랜잭션 범위라 커넥션 풀에서 다음 요청으로 새지 않음). 값이 없으면 NULL → 모든 정책이 거부.
CREATE FUNCTION app.current_user_id() RETURNS bigint
  LANGUAGE sql STABLE PARALLEL SAFE
  AS $$ SELECT NULLIF(current_setting('app.user_id', true), '')::bigint $$;
CREATE FUNCTION app.current_session_id() RETURNS bigint
  LANGUAGE sql STABLE PARALLEL SAFE
  AS $$ SELECT NULLIF(current_setting('app.session_id', true), '')::bigint $$;

-- ───────── 2-2. RLS 켜기 (소유자에게도 적용) ─────────
DO $$
DECLARE t record;
BEGIN
  FOR t IN SELECT schemaname, tablename FROM pg_tables
           WHERE schemaname IN ('app','account') OR (schemaname = 'ops' AND tablename = 'notification_log')
  LOOP
    EXECUTE format('ALTER TABLE %I.%I ENABLE ROW LEVEL SECURITY', t.schemaname, t.tablename);
    EXECUTE format('ALTER TABLE %I.%I FORCE ROW LEVEL SECURITY', t.schemaname, t.tablename);
  END LOOP;
END $$;

-- ───────── 2-3. 정책: API (본인 행만) ─────────
-- v0.6: app의 모든 표(users 제외)에 user_id가 있으므로 한 정책으로 덮는다.
DO $$
DECLARE t record;
BEGIN
  FOR t IN SELECT c.table_schema, c.table_name FROM information_schema.columns c
           JOIN pg_tables p ON p.schemaname = c.table_schema AND p.tablename = c.table_name
           WHERE c.table_schema = 'app' AND c.column_name = 'user_id'
  LOOP
    EXECUTE format($p$CREATE POLICY api_own_rows ON %I.%I TO itdam_api
                     USING (user_id = (SELECT app.current_user_id()))
                     WITH CHECK (user_id = (SELECT app.current_user_id()))$p$, t.table_schema, t.table_name);
  END LOOP;
END $$;
CREATE POLICY api_own_user_select ON app.users FOR SELECT TO itdam_api USING (id = (SELECT app.current_user_id()));
CREATE POLICY api_own_user_update ON app.users FOR UPDATE TO itdam_api
  USING (id = (SELECT app.current_user_id())) WITH CHECK (id = (SELECT app.current_user_id()));
-- 탈퇴는 sec.withdraw()로만(카카오 연결 끊기 작업을 같은 트랜잭션에 넣어야 하므로). API에는 users 삭제 정책 없음
CREATE POLICY api_own_identity ON account.auth_identities FOR SELECT TO itdam_api USING (user_id = (SELECT app.current_user_id()));
CREATE POLICY api_own_session_select ON account.auth_sessions FOR SELECT TO itdam_api USING (user_id = (SELECT app.current_user_id()));
CREATE POLICY api_own_session_update ON account.auth_sessions FOR UPDATE TO itdam_api
  USING (user_id = (SELECT app.current_user_id())) WITH CHECK (user_id = (SELECT app.current_user_id()));

-- ───────── 2-4. 정책: 보안 함수 소유자 (함수 안에서만 쓰임) ─────────
-- 로그인 전에는 사용자를 모르므로 로그인 함수가 사용자·로그인 수단·세션 전체를 찾아야 한다.
CREATE POLICY fn_auth_users ON app.users FOR SELECT TO itdam_fn_auth USING (true);
CREATE POLICY fn_auth_users_ins ON app.users FOR INSERT TO itdam_fn_auth WITH CHECK (true);
-- 삭제: 동시 첫 로그인으로 생긴 빈 사용자(CONSENT) 또는 탈퇴하는 본인
CREATE POLICY fn_auth_users_del ON app.users FOR DELETE TO itdam_fn_auth
  USING (signup_step = 'CONSENT' OR id = (SELECT app.current_user_id()));
CREATE POLICY fn_auth_identities ON account.auth_identities TO itdam_fn_auth USING (true) WITH CHECK (true);
CREATE POLICY fn_auth_sessions ON account.auth_sessions TO itdam_fn_auth USING (true) WITH CHECK (true);
CREATE POLICY fn_auth_push ON app.push_tokens TO itdam_fn_auth USING (true) WITH CHECK (true);
-- 웹 열람 함수: 읽기만
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['users','user_profiles','user_consents','share_settings','share_links','intake_answers',
                           'user_diagnoses','drug_reactions','surgeries','admissions','implants',
                           'med_bundles','medications','medication_schedules']
  LOOP
    EXECUTE format('CREATE POLICY fn_public_read ON app.%I FOR SELECT TO itdam_fn_public USING (true)', t);
  END LOOP;
END $$;
-- 배치 함수: 알림 계산에 필요한 표만 읽기, 정리에 필요한 표만 삭제·수정
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['users','notification_settings','med_bundles','medications','medication_schedules',
                           'appointments','push_tokens','ocr_jobs','share_links','notifications']
  LOOP
    EXECUTE format('CREATE POLICY fn_worker_read ON app.%I FOR SELECT TO itdam_fn_worker USING (true)', t);
  END LOOP;
END $$;
CREATE POLICY fn_worker_ocr_update ON app.ocr_jobs FOR UPDATE TO itdam_fn_worker USING (true) WITH CHECK (true);
CREATE POLICY fn_worker_push_del ON app.push_tokens FOR DELETE TO itdam_fn_worker USING (true);
CREATE POLICY fn_worker_links_del ON app.share_links FOR DELETE TO itdam_fn_worker USING (true);
CREATE POLICY fn_worker_noti_ins ON app.notifications FOR INSERT TO itdam_fn_worker WITH CHECK (true);
CREATE POLICY fn_worker_noti_del ON app.notifications FOR DELETE TO itdam_fn_worker USING (true);
CREATE POLICY fn_worker_sessions ON account.auth_sessions TO itdam_fn_worker USING (true) WITH CHECK (true);
CREATE POLICY fn_worker_log ON ops.notification_log TO itdam_fn_worker USING (true) WITH CHECK (true);

-- ───────── 2-5. 권한 (GRANT) ─────────
REVOKE ALL ON ALL TABLES IN SCHEMA app, account, ref, ops, audit FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA app FROM PUBLIC;
GRANT USAGE ON SCHEMA app, ref TO itdam_api, itdam_fn_auth, itdam_fn_public, itdam_fn_worker;
GRANT USAGE ON SCHEMA account TO itdam_api, itdam_fn_auth, itdam_fn_worker;
GRANT USAGE ON SCHEMA ops TO itdam_fn_auth, itdam_fn_worker, itdam_worker;
GRANT USAGE ON SCHEMA sec TO itdam_api, itdam_web, itdam_worker, itdam_staff;
GRANT USAGE ON SCHEMA sec TO itdam_fn_public;  -- public_card가 sec.period_json을 부름
GRANT USAGE ON SCHEMA audit TO itdam_auditor, itdam_staff;
GRANT EXECUTE ON FUNCTION app.current_user_id(), app.current_session_id()
  TO itdam_api, itdam_fn_auth, itdam_fn_public, itdam_fn_worker;

-- API: 사용자 데이터 읽기·쓰기(RLS로 본인 행만). 사용자 행은 만들거나 지울 수 없음(함수만). TRUNCATE·REFERENCES·TRIGGER 없음
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA app TO itdam_api;
REVOKE INSERT, UPDATE, DELETE ON app.users FROM itdam_api;
GRANT UPDATE (signup_step, health_updated_at, updated_at) ON app.users TO itdam_api;
GRANT SELECT (id, user_id, provider, created_at) ON account.auth_identities TO itdam_api;
GRANT SELECT (id, user_id, device_id, expires_at, revoked_at, revoke_reason, created_at) ON account.auth_sessions TO itdam_api;
GRANT UPDATE (revoked_at, revoke_reason) ON account.auth_sessions TO itdam_api;   -- 로그아웃
GRANT SELECT ON ALL TABLES IN SCHEMA ref TO itdam_api, itdam_fn_public, itdam_fn_worker;

-- 함수 소유자: 함수가 하는 일만큼만
GRANT SELECT, INSERT, DELETE ON app.users TO itdam_fn_auth;
GRANT SELECT, INSERT ON account.auth_identities TO itdam_fn_auth;
GRANT SELECT, INSERT, UPDATE ON account.auth_sessions TO itdam_fn_auth;
GRANT SELECT, INSERT, UPDATE, DELETE ON app.push_tokens TO itdam_fn_auth;
GRANT INSERT ON ops.social_unlink_jobs TO itdam_fn_auth;
GRANT SELECT ON app.users, app.user_profiles, app.user_consents, app.share_settings, app.share_links, app.intake_answers,
  app.user_diagnoses, app.drug_reactions, app.surgeries, app.admissions, app.implants,
  app.med_bundles, app.medications, app.medication_schedules TO itdam_fn_public;
GRANT SELECT ON app.users, app.notification_settings, app.med_bundles, app.medications, app.medication_schedules,
  app.appointments, app.push_tokens, app.ocr_jobs, app.share_links, app.notifications TO itdam_fn_worker;
GRANT UPDATE (image_object_key, result, purged_at, status, error_code, finished_at) ON app.ocr_jobs TO itdam_fn_worker;
GRANT DELETE ON app.push_tokens, app.share_links, app.notifications TO itdam_fn_worker;
GRANT INSERT ON app.notifications TO itdam_fn_worker;
GRANT SELECT, UPDATE, DELETE ON account.auth_sessions TO itdam_fn_worker;
GRANT SELECT, INSERT, DELETE ON ops.notification_log TO itdam_fn_worker;
GRANT INSERT ON ops.storage_deletions TO itdam_fn_worker;
GRANT SELECT, DELETE ON ops.social_unlink_jobs TO itdam_fn_worker;

-- 배치 로그인 역할: 파일 삭제 대기열과 카카오 연결 끊기 재시도만 직접, 나머지는 함수로
GRANT SELECT, UPDATE (done_at) ON ops.storage_deletions TO itdam_worker;
GRANT SELECT, UPDATE (attempts, next_attempt_at, last_status), DELETE ON ops.social_unlink_jobs TO itdam_worker;
GRANT SELECT ON audit.access_log, audit.privilege_log TO itdam_auditor;

-- ───────── 2-6. 건강정보 마지막 수정일 자동 갱신 (삭제도 반영) ─────────
CREATE FUNCTION app.touch_health_updated() RETURNS trigger
  LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF pg_trigger_depth() > 1 THEN RETURN NULL; END IF;   -- 탈퇴 등 연쇄 삭제 중에는 건너뜀
  UPDATE app.users SET health_updated_at = now()
   WHERE id = CASE WHEN TG_OP = 'DELETE' THEN OLD.user_id ELSE NEW.user_id END;
  RETURN NULL;
END $$;
REVOKE ALL ON FUNCTION app.touch_health_updated() FROM PUBLIC;
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['user_profiles','intake_answers','user_diagnoses','drug_reactions','surgeries','admissions',
                           'implants','med_bundles','medications','medication_schedules']
  LOOP
    EXECUTE format('CREATE TRIGGER touch_health AFTER INSERT OR UPDATE OR DELETE ON app.%I
                    FOR EACH ROW EXECUTE FUNCTION app.touch_health_updated()', t);
  END LOOP;
END $$;

-- ───────── 2-7. 보안 함수 (SECURITY DEFINER, search_path 고정, PUBLIC 실행 권한 없음) ─────────

-- 로그인(01-01): 처음 보는 계정이면 사용자를 만든다. 이 기기의 이전 세션은 RELOGIN으로 폐기하고,
-- 이 기기에 등록된 다른 계정의 푸시 토큰은 지운다(A4). 반환값에 건강정보 없음
CREATE FUNCTION sec.login(p_provider text, p_subject text, p_device_id uuid, p_refresh_hash bytea, p_expires_at timestamptz)
RETURNS TABLE (user_id bigint, session_id bigint, signup_step text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
DECLARE v_user bigint; v_session bigint; v_new bigint;
BEGIN
  SELECT i.user_id INTO v_user FROM account.auth_identities i
   WHERE i.provider = upper(p_provider) AND i.provider_subject = p_subject;
  IF v_user IS NULL THEN
    INSERT INTO app.users DEFAULT VALUES RETURNING id INTO v_new;
    INSERT INTO account.auth_identities (user_id, provider, provider_subject)
         VALUES (v_new, upper(p_provider), p_subject)
    ON CONFLICT (provider, provider_subject) DO NOTHING;
    SELECT i.user_id INTO v_user FROM account.auth_identities i
     WHERE i.provider = upper(p_provider) AND i.provider_subject = p_subject;
    IF v_user <> v_new THEN DELETE FROM app.users u WHERE u.id = v_new; END IF;  -- 동시 첫 로그인
  END IF;
  UPDATE account.auth_sessions s SET revoked_at = now(), revoke_reason = 'RELOGIN'
   WHERE s.device_id = p_device_id AND s.revoked_at IS NULL;
  DELETE FROM app.push_tokens t WHERE t.device_id = p_device_id AND t.user_id <> v_user;
  INSERT INTO account.auth_sessions (user_id, device_id, refresh_token_hash, expires_at)
       VALUES (v_user, p_device_id, p_refresh_hash, p_expires_at) RETURNING id INTO v_session;
  RETURN QUERY SELECT v_user, v_session, u.signup_step::text FROM app.users u WHERE u.id = v_user;
END $$;

-- 토큰 갱신(A2). outcome:
--   ROTATED  지금 토큰이 맞음 → 새 해시로 교체. 앱에 새 리프레시 토큰을 준다
--   GRACE    직전 토큰이 유예(기본 30초) 안에 다시 옴 → grace_token_enc(서버가 암호화해 둔 새 토큰)를 돌려준다
--   REUSED   직전 토큰이 유예 뒤에 옴 → 세션을 REUSED로 폐기. API는 401 REFRESH_TOKEN_REUSED를 주되 트랜잭션은 커밋해야 한다
--   INVALID  맞는 세션 없음·만료·폐기 → 401 REFRESH_TOKEN_INVALID
CREATE FUNCTION sec.rotate_session(p_old_hash bytea, p_new_hash bytea, p_new_grace_enc bytea, p_expires_at timestamptz,
                                   p_grace interval DEFAULT interval '30 seconds')
RETURNS TABLE (outcome text, user_id bigint, session_id bigint, signup_step text, grace_token_enc bytea)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
DECLARE s account.auth_sessions; v_step text;
BEGIN
  SELECT * INTO s FROM account.auth_sessions x WHERE x.refresh_token_hash = p_old_hash FOR UPDATE;
  IF FOUND THEN
    IF s.revoked_at IS NOT NULL OR s.expires_at <= now() THEN
      RETURN QUERY SELECT 'INVALID'::text, NULL::bigint, NULL::bigint, NULL::text, NULL::bytea; RETURN;
    END IF;
    UPDATE account.auth_sessions x
       SET prev_refresh_token_hash = x.refresh_token_hash, refresh_token_hash = p_new_hash,
           rotated_at = now(), grace_token_enc = p_new_grace_enc, expires_at = p_expires_at
     WHERE x.id = s.id;
    SELECT u.signup_step INTO v_step FROM app.users u WHERE u.id = s.user_id;
    RETURN QUERY SELECT 'ROTATED'::text, s.user_id, s.id, v_step, NULL::bytea; RETURN;
  END IF;

  SELECT * INTO s FROM account.auth_sessions x WHERE x.prev_refresh_token_hash = p_old_hash LIMIT 1 FOR UPDATE;
  IF NOT FOUND OR s.revoked_at IS NOT NULL THEN
    RETURN QUERY SELECT 'INVALID'::text, NULL::bigint, NULL::bigint, NULL::text, NULL::bytea; RETURN;
  END IF;
  IF s.grace_token_enc IS NOT NULL AND now() <= s.rotated_at + p_grace THEN
    SELECT u.signup_step INTO v_step FROM app.users u WHERE u.id = s.user_id;
    RETURN QUERY SELECT 'GRACE'::text, s.user_id, s.id, v_step, s.grace_token_enc; RETURN;
  END IF;
  UPDATE account.auth_sessions x SET revoked_at = now(), revoke_reason = 'REUSED', grace_token_enc = NULL WHERE x.id = s.id;
  RETURN QUERY SELECT 'REUSED'::text, s.user_id, s.id, NULL::text, NULL::bytea;
END $$;

-- 푸시 토큰 등록(A4): device_id당 한 행. 같은 FCM 토큰이 다른 기기 행에 있으면 지운다(RLS로는 남의 행을 못 보므로 함수로)
CREATE FUNCTION sec.register_push_token(p_device_id uuid, p_platform text, p_token text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE v_user bigint := app.current_user_id();
BEGIN
  IF v_user IS NULL THEN RAISE EXCEPTION 'no request context' USING ERRCODE = '42501'; END IF;
  DELETE FROM app.push_tokens t WHERE t.token = p_token AND t.device_id <> p_device_id;
  INSERT INTO app.push_tokens (device_id, user_id, platform, token) VALUES (p_device_id, v_user, upper(p_platform), p_token)
  ON CONFLICT (device_id) DO UPDATE SET user_id = EXCLUDED.user_id, platform = EXCLUDED.platform,
                                        token = EXCLUDED.token, updated_at = now();
END $$;

-- 탈퇴(06-02, A5): 카카오 계정이면 연결 끊기 작업을 넣고 사용자 행을 지운다(하위 표는 CASCADE).
-- 사진 파일 키는 queue_user_files 트리거가 삭제 대기열에 넣는다. 카카오 호출은 배치(itdam_worker)가 한다
CREATE FUNCTION sec.withdraw() RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE v_user bigint := app.current_user_id();
BEGIN
  IF v_user IS NULL THEN RAISE EXCEPTION 'no request context' USING ERRCODE = '42501'; END IF;
  INSERT INTO ops.social_unlink_jobs (provider, provider_subject)
  SELECT 'KAKAO', i.provider_subject FROM account.auth_identities i WHERE i.user_id = v_user AND i.provider = 'KAKAO';
  DELETE FROM app.users u WHERE u.id = v_user;
END $$;

-- 시기(Period) JSON: type이 없으면 null, YEAR일 때만 year
CREATE FUNCTION sec.period_json(p_type text, p_year smallint) RETURNS jsonb
LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN p_type IS NULL THEN NULL
              WHEN p_type = 'YEAR' THEN jsonb_build_object('type', p_type, 'year', p_year)
              ELSE jsonb_build_object('type', p_type) END
$$;

-- 웹 레포트(05-02, GET /public/reports/{token}): PublicReport에서 notice를 뺀 나머지를 만든다.
-- 끈 항목은 키 자체가 없다. 만료·폐기·없는 토큰, 의료진 열람 동의 철회는 모두 NULL(→ API는 410)
CREATE FUNCTION sec.public_card(p_token_hash bytea) RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE l app.share_links; st app.share_settings; uid bigint; v jsonb; today date := (now() AT TIME ZONE 'Asia/Seoul')::date;
        n_items int; ans text; meds jsonb;
BEGIN
  SELECT * INTO l FROM app.share_links x WHERE x.token_hash = p_token_hash AND x.revoked_at IS NULL AND x.expires_at > now();
  IF NOT FOUND THEN RETURN NULL; END IF;
  uid := l.user_id;
  IF NOT EXISTS (SELECT 1 FROM (SELECT c.withdrawn_at FROM app.user_consents c
                                 WHERE c.user_id = uid AND c.consent_type = 'DOCTOR_VIEW'
                                 ORDER BY c.agreed_at DESC LIMIT 1) last WHERE last.withdrawn_at IS NULL) THEN
    RETURN NULL;
  END IF;
  SELECT * INTO st FROM app.share_settings s WHERE s.user_id = uid;
  IF NOT FOUND THEN st.show_blood_type := true; st.show_medications := true; st.show_drug_reactions := true;
                    st.show_diagnoses := true; st.show_history := true; END IF;

  SELECT jsonb_build_object('header',
           jsonb_build_object('name', p.name, 'birth_year', extract(year FROM p.birth_date)::int, 'sex', p.sex)
           || CASE WHEN st.show_blood_type THEN jsonb_build_object('blood_abo', p.blood_abo, 'blood_rh', p.blood_rh) ELSE '{}' END)
    INTO v FROM app.user_profiles p WHERE p.user_id = uid;
  v := coalesce(v, '{}'::jsonb);

  IF st.show_drug_reactions THEN
    SELECT count(*) INTO n_items FROM app.drug_reactions r WHERE r.user_id = uid;
    SELECT a.answer INTO ans FROM app.intake_answers a WHERE a.user_id = uid AND a.question = 'DRUG_REACTION';
    v := v || jsonb_build_object('drug_reactions', jsonb_build_object(
      'state', CASE WHEN n_items > 0 THEN 'ENTERED' WHEN ans = 'NO' THEN 'NONE' ELSE 'NOT_ENTERED' END,
      'items', (SELECT coalesce(jsonb_agg(jsonb_build_object('drug_name', r.drug_name, 'symptom', r.symptom) ORDER BY r.id), '[]')
                  FROM app.drug_reactions r WHERE r.user_id = uid)));
  END IF;

  IF st.show_medications THEN
    -- 지금 먹는 약: 지우지 않은 묶음·빼지 않은 약 중 끝나는 날이 안 지났거나 계속·필요할 때 먹는 약(오늘 KST)
    SELECT coalesce(jsonb_agg(jsonb_build_object('name', m.name, 'dose_text', m.dose_text,
                                                 'meal_relation', m.meal_relation, 'slots', to_jsonb(s.slots))
                              ORDER BY b.start_date, b.id, m.sort_order, m.id), '[]')
      INTO meds
      FROM app.med_bundles b
      JOIN app.medications m ON m.bundle_id = b.id AND m.user_id = b.user_id
      JOIN app.medication_schedules s ON s.medication_id = m.id AND s.user_id = m.user_id AND s.valid_to IS NULL
     WHERE b.user_id = uid AND (b.deleted_on IS NULL OR today < b.deleted_on)
       AND (m.removed_on IS NULL OR today < m.removed_on)
       AND (s.continuous OR s.is_prn OR today <= b.start_date + s.duration_days - 1);
    SELECT a.answer INTO ans FROM app.intake_answers a WHERE a.user_id = uid AND a.question = 'CURRENT_MEDS';
    v := v || jsonb_build_object('medications', jsonb_build_object(
      'state', CASE WHEN jsonb_array_length(meds) > 0 THEN 'ENTERED'
                    WHEN EXISTS (SELECT 1 FROM app.med_bundles b WHERE b.user_id = uid
                                  AND (b.deleted_on IS NULL OR today < b.deleted_on)) THEN 'NONE'
                    WHEN ans = 'NO' THEN 'NONE'
                    ELSE 'NOT_ENTERED' END,
      'items', meds));
  END IF;

  IF st.show_diagnoses THEN
    SELECT count(*) INTO n_items FROM app.user_diagnoses d WHERE d.user_id = uid AND d.deleted_at IS NULL;
    SELECT a.answer INTO ans FROM app.intake_answers a WHERE a.user_id = uid AND a.question = 'DIAGNOSIS';
    v := v || jsonb_build_object('diagnoses', jsonb_build_object(
      'state', CASE WHEN n_items > 0 THEN 'ENTERED' WHEN ans = 'NO' THEN 'NONE' ELSE 'NOT_ENTERED' END,
      'items', (SELECT coalesce(jsonb_agg(jsonb_build_object('name', coalesce(dm.name_ko, d.custom_name),
                                  'period', sec.period_json(d.period_type, d.period_year),
                                  'hospital_name', d.hospital_name) ORDER BY dm.sort_order NULLS LAST, d.id), '[]')
                  FROM app.user_diagnoses d LEFT JOIN ref.disease_master dm ON dm.code = d.disease_code
                 WHERE d.user_id = uid AND d.deleted_at IS NULL)));
  END IF;

  IF st.show_history THEN
    SELECT (SELECT count(*) FROM app.surgeries x WHERE x.user_id = uid)
         + (SELECT count(*) FROM app.admissions x WHERE x.user_id = uid)
         + (SELECT count(*) FROM app.implants x WHERE x.user_id = uid) INTO n_items;
    v := v || jsonb_build_object('history', jsonb_build_object(
      'state', CASE WHEN n_items > 0 THEN 'ENTERED'
                    WHEN (SELECT count(*) FROM app.intake_answers a WHERE a.user_id = uid
                           AND a.question IN ('SURGERY','ADMISSION','IMPLANT') AND a.answer = 'NO') = 3 THEN 'NONE'
                    ELSE 'NOT_ENTERED' END,
      'surgeries', (SELECT coalesce(jsonb_agg(jsonb_build_object('name', x.name,
                      'period', sec.period_json(x.period_type, x.period_year)) ORDER BY x.id), '[]')
                      FROM app.surgeries x WHERE x.user_id = uid),
      'admissions', (SELECT coalesce(jsonb_agg(jsonb_build_object('reason', x.reason,
                      'period', sec.period_json(x.period_type, x.period_year), 'hospital_name', x.hospital_name) ORDER BY x.id), '[]')
                      FROM app.admissions x WHERE x.user_id = uid),
      'implants', (SELECT coalesce(jsonb_agg(jsonb_build_object('device_type', x.device_type,
                      'period', sec.period_json(x.period_type, x.period_year), 'note', x.note) ORDER BY x.id), '[]')
                      FROM app.implants x WHERE x.user_id = uid)));
  END IF;

  RETURN v || jsonb_build_object(
    'last_updated_at', (SELECT coalesce(u.health_updated_at, u.created_at) FROM app.users u WHERE u.id = uid),
    'expires_at', l.expires_at);
END $$;

-- 복약 알림 대상(9장: 시간대 시각 08:00 MORNING · 12:30 LUNCH · 18:30 DINNER · 22:00 BEDTIME KST).
-- 알림 켬 AND 묶음 notify AND 그날 그 시간대에 먹는 칸(PRN 제외)이 있는 사용자. 묶음 이름은 앱 안 알림 내역 문구용
CREATE FUNCTION sec.due_medication_reminders(p_date date, p_slot text)
RETURNS TABLE (user_id bigint, bundle_names text[])
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT b.user_id, array_agg(DISTINCT b.name::text ORDER BY b.name::text)
    FROM app.med_bundles b
    JOIN app.medications m ON m.bundle_id = b.id AND m.user_id = b.user_id
    JOIN app.medication_schedules s ON s.medication_id = m.id AND s.user_id = m.user_id
    LEFT JOIN app.notification_settings n ON n.user_id = b.user_id
   WHERE coalesce(n.medication_enabled, true) AND b.notify
     AND b.start_date <= p_date AND (b.deleted_on IS NULL OR p_date < b.deleted_on)
     AND (m.removed_on IS NULL OR p_date < m.removed_on)
     AND s.valid_from <= p_date AND (s.valid_to IS NULL OR p_date <= s.valid_to)
     AND NOT s.is_prn AND p_slot = ANY (s.slots)
     AND (s.continuous OR p_date <= b.start_date + s.duration_days - 1)
     AND NOT EXISTS (SELECT 1 FROM ops.notification_log l
                      WHERE l.user_id = b.user_id AND l.dedupe_key = 'MED:' || p_date || ':' || p_slot)
   GROUP BY b.user_id
$$;

-- 진료 알림 대상(9장: 진료 당일 08:00 KST). 병원 글자는 앱 안 알림 내역 문구용(잠금화면 푸시에는 넣지 않음, A3)
CREATE FUNCTION sec.due_appointment_reminders(p_date date)
RETURNS TABLE (user_id bigint, appointment_id bigint, hospital_text text, appt_time time)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT a.user_id, a.id, a.hospital_text::text, a.appt_time
    FROM app.appointments a
    LEFT JOIN app.notification_settings n ON n.user_id = a.user_id
   WHERE a.appt_date = p_date AND coalesce(n.appointment_enabled, true)
     AND NOT EXISTS (SELECT 1 FROM ops.notification_log l
                      WHERE l.user_id = a.user_id AND l.dedupe_key = 'APPT:' || a.id)
$$;

-- 알림 내역 저장 + 중복 방지. 이미 보낸 키면 NULL, 처음이면 notifications.id(푸시 data의 notification_id)
CREATE FUNCTION sec.record_notification(p_user_id bigint, p_type text, p_dedupe_key text, p_title text, p_body text,
                                        p_target_date date DEFAULT NULL, p_appointment_id bigint DEFAULT NULL)
RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE v_id bigint;
BEGIN
  INSERT INTO ops.notification_log (user_id, kind, dedupe_key) VALUES (p_user_id, p_type, p_dedupe_key)
  ON CONFLICT (user_id, dedupe_key) DO NOTHING;
  IF NOT FOUND THEN RETURN NULL; END IF;
  INSERT INTO app.notifications (user_id, type, title, body, target_date, appointment_id)
       VALUES (p_user_id, p_type, p_title, p_body, p_target_date, p_appointment_id) RETURNING id INTO v_id;
  RETURN v_id;
END $$;

CREATE FUNCTION sec.push_tokens_for(p_user_ids bigint[]) RETURNS TABLE (user_id bigint, token text, platform text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT t.user_id, t.token, t.platform::text FROM app.push_tokens t WHERE t.user_id = ANY (p_user_ids)
$$;

-- FCM이 UNREGISTERED를 돌려준 토큰 삭제
CREATE FUNCTION sec.drop_push_token(p_token text) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  DELETE FROM app.push_tokens t WHERE t.token = p_token
$$;

-- OCR 시간 초과(9장: 매분). PENDING으로 60초가 지나면 FAILED/TIMEOUT. 바꾼 건수
CREATE FUNCTION sec.fail_stale_ocr(p_now timestamptz DEFAULT now(), p_timeout interval DEFAULT interval '60 seconds')
RETURNS int
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n int;
BEGIN
  UPDATE app.ocr_jobs SET status = 'FAILED', error_code = 'TIMEOUT', finished_at = p_now
   WHERE status = 'PENDING' AND created_at < p_now - p_timeout;
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END $$;

-- 보관 기간이 지난 데이터 정리(9장 배치). 건수만 돌려줌
CREATE FUNCTION sec.purge_expired(p_now timestamptz DEFAULT now()) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n_ocr int; n_links int; n_grace int; n_sess int; n_noti int; n_log int; n_unlink int;
BEGIN
  -- 사진 키를 NULL로 바꾸면 queue_replaced_image 트리거가 파일 키를 삭제 대기열에 넣는다
  UPDATE app.ocr_jobs SET image_object_key = NULL, result = NULL, purged_at = p_now
   WHERE purged_at IS NULL AND expires_at < p_now;
  GET DIAGNOSTICS n_ocr = ROW_COUNT;
  DELETE FROM app.share_links WHERE expires_at < p_now OR revoked_at IS NOT NULL; GET DIAGNOSTICS n_links = ROW_COUNT;
  UPDATE account.auth_sessions SET grace_token_enc = NULL
   WHERE grace_token_enc IS NOT NULL AND rotated_at < p_now - interval '30 seconds';
  GET DIAGNOSTICS n_grace = ROW_COUNT;
  DELETE FROM account.auth_sessions
   WHERE expires_at < p_now - interval '30 days' OR revoked_at < p_now - interval '30 days';
  GET DIAGNOSTICS n_sess = ROW_COUNT;
  DELETE FROM app.notifications WHERE sent_at < p_now - interval '30 days'; GET DIAGNOSTICS n_noti = ROW_COUNT;
  DELETE FROM ops.notification_log WHERE sent_at < p_now - interval '30 days'; GET DIAGNOSTICS n_log = ROW_COUNT;
  DELETE FROM ops.social_unlink_jobs WHERE created_at < p_now - interval '30 days'; GET DIAGNOSTICS n_unlink = ROW_COUNT;
  RETURN jsonb_build_object('ocr_photos', n_ocr, 'share_links', n_links, 'grace_tokens', n_grace, 'sessions', n_sess,
                            'notifications', n_noti, 'notification_log', n_log, 'unlink_jobs', n_unlink);
END $$;

-- 탈퇴: 사용자 행이 지워지기 직전에 사진 파일 키를 삭제 대기열에 넣는다(대기열에는 FK가 없어 남음)
CREATE FUNCTION sec.queue_user_files() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  INSERT INTO ops.storage_deletions (object_key)
  SELECT o.image_object_key FROM app.ocr_jobs o WHERE o.user_id = OLD.id AND o.image_object_key IS NOT NULL;
  RETURN OLD;
END $$;
CREATE TRIGGER queue_user_files BEFORE DELETE ON app.users FOR EACH ROW EXECUTE FUNCTION sec.queue_user_files();

-- 사진 키를 지우거나 바꾸면(등록·DELETE /ocr-jobs·만료) 이전 키를 삭제 대기열에 넣는다
CREATE FUNCTION sec.queue_replaced_image() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF OLD.image_object_key IS NOT NULL AND NEW.image_object_key IS DISTINCT FROM OLD.image_object_key THEN
    INSERT INTO ops.storage_deletions (object_key) VALUES (OLD.image_object_key);
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER queue_replaced_image BEFORE UPDATE OF image_object_key ON app.ocr_jobs
  FOR EACH ROW EXECUTE FUNCTION sec.queue_replaced_image();

-- 함수 소유권과 실행 권한 (만든 트랜잭션 안에서 PUBLIC 회수)
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA sec FROM PUBLIC;
GRANT EXECUTE ON FUNCTION sec.login(text, text, uuid, bytea, timestamptz),
  sec.rotate_session(bytea, bytea, bytea, timestamptz, interval),
  sec.register_push_token(uuid, text, text), sec.withdraw() TO itdam_api;
GRANT EXECUTE ON FUNCTION sec.public_card(bytea) TO itdam_web;
GRANT EXECUTE ON FUNCTION sec.period_json(text, smallint) TO itdam_fn_public;
GRANT EXECUTE ON FUNCTION sec.due_medication_reminders(date, text), sec.due_appointment_reminders(date),
  sec.record_notification(bigint, text, text, text, text, date, bigint), sec.push_tokens_for(bigint[]),
  sec.drop_push_token(text), sec.fail_stale_ocr(timestamptz, interval), sec.purge_expired(timestamptz) TO itdam_worker;
GRANT EXECUTE ON FUNCTION sec.queue_user_files(), sec.queue_replaced_image() TO itdam_api, itdam_fn_auth, itdam_fn_worker;
GRANT CREATE ON SCHEMA sec TO itdam_fn_auth, itdam_fn_public, itdam_fn_worker;  -- 소유권 이전에 필요, 아래에서 회수
ALTER FUNCTION sec.login(text, text, uuid, bytea, timestamptz) OWNER TO itdam_fn_auth;
ALTER FUNCTION sec.rotate_session(bytea, bytea, bytea, timestamptz, interval) OWNER TO itdam_fn_auth;
ALTER FUNCTION sec.register_push_token(uuid, text, text) OWNER TO itdam_fn_auth;
ALTER FUNCTION sec.withdraw() OWNER TO itdam_fn_auth;
ALTER FUNCTION sec.period_json(text, smallint) OWNER TO itdam_fn_public;
ALTER FUNCTION sec.public_card(bytea) OWNER TO itdam_fn_public;
ALTER FUNCTION sec.due_medication_reminders(date, text) OWNER TO itdam_fn_worker;
ALTER FUNCTION sec.due_appointment_reminders(date) OWNER TO itdam_fn_worker;
ALTER FUNCTION sec.record_notification(bigint, text, text, text, text, date, bigint) OWNER TO itdam_fn_worker;
ALTER FUNCTION sec.push_tokens_for(bigint[]) OWNER TO itdam_fn_worker;
ALTER FUNCTION sec.drop_push_token(text) OWNER TO itdam_fn_worker;
ALTER FUNCTION sec.fail_stale_ocr(timestamptz, interval) OWNER TO itdam_fn_worker;
ALTER FUNCTION sec.purge_expired(timestamptz) OWNER TO itdam_fn_worker;
ALTER FUNCTION sec.queue_user_files() OWNER TO itdam_fn_worker;
ALTER FUNCTION sec.queue_replaced_image() OWNER TO itdam_fn_worker;
REVOKE CREATE ON SCHEMA sec FROM itdam_fn_auth, itdam_fn_public, itdam_fn_worker;

-- ───────── 2-8. 감사 기록 ─────────
-- 운영자(사람)가 개인정보를 다룰 때 반드시 이 함수로 사유를 남긴다. 식별자·접속지는 DB가 채움(위조 방지)
CREATE FUNCTION audit.log_access(p_subject_user_id bigint, p_action text, p_target text, p_reason text, p_rows int DEFAULT NULL)
RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  INSERT INTO audit.access_log (actor, client_addr, subject_user_id, action, target, reason, rows_affected)
  VALUES (session_user, inet_client_addr(), p_subject_user_id, p_action, p_target, p_reason, p_rows)
$$;
REVOKE ALL ON FUNCTION audit.log_access(bigint, text, text, text, int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION audit.log_access(bigint, text, text, text, int) TO itdam_staff;

-- 추가만 가능: 수정 금지, 삭제는 보관 기간(접속기록 2년, 권한 기록 3년)이 지난 행만
CREATE FUNCTION audit.block_change() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'UPDATE' THEN RAISE EXCEPTION 'audit records are append-only' USING ERRCODE = '42501'; END IF;
  IF TG_TABLE_NAME = 'access_log' AND OLD.accessed_at > now() - interval '2 years' THEN
    RAISE EXCEPTION 'access_log rows must be kept for 2 years' USING ERRCODE = '42501';
  END IF;
  IF TG_TABLE_NAME = 'privilege_log' AND OLD.changed_at > now() - interval '3 years' THEN
    RAISE EXCEPTION 'privilege_log rows must be kept for 3 years' USING ERRCODE = '42501';
  END IF;
  RETURN OLD;
END $$;
REVOKE ALL ON FUNCTION audit.block_change() FROM PUBLIC;
CREATE TRIGGER append_only BEFORE UPDATE OR DELETE ON audit.access_log FOR EACH ROW EXECUTE FUNCTION audit.block_change();
CREATE TRIGGER append_only BEFORE UPDATE OR DELETE ON audit.privilege_log FOR EACH ROW EXECUTE FUNCTION audit.block_change();
REVOKE TRUNCATE ON audit.access_log, audit.privilege_log FROM PUBLIC;

-- ───────── 배포 확인: 잇담 역할 밖으로 나간 권한이 없는지 ─────────
-- Supabase의 anon·authenticated·service_role(Data API용 역할)이나 PUBLIC에 잇담 스키마의 권한이 하나라도 있으면 배포를 멈춘다.
DO $$
DECLARE leaked text;
BEGIN
  WITH objs AS (
    SELECT 'n'::"char" AS kind, n.nspname AS obj, n.nspacl AS acl, n.nspowner AS owner FROM pg_namespace n
     WHERE n.nspname IN ('app','account','ref','ops','audit','sec')
    UNION ALL
    SELECT 'r', n.nspname || '.' || c.relname, c.relacl, c.relowner FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE n.nspname IN ('app','account','ref','ops','audit','sec')
    UNION ALL
    SELECT 'f', p.oid::regprocedure::text, p.proacl, p.proowner FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
     WHERE n.nspname IN ('app','account','ref','ops','audit','sec'))
  SELECT string_agg(DISTINCT obj || ' → ' || CASE WHEN a.grantee = 0 THEN 'PUBLIC' ELSE a.grantee::regrole::text END, ', ')
    INTO leaked
    FROM objs, LATERAL aclexplode(COALESCE(acl, acldefault(kind, owner))) a
   WHERE a.grantee <> owner
     AND (a.grantee = 0 OR a.grantee::regrole::text NOT LIKE 'itdam\_%');
  IF leaked IS NOT NULL THEN
    RAISE EXCEPTION '잇담 밖 역할에 권한이 있음: %', leaked;
  END IF;
END $$;

COMMIT;
