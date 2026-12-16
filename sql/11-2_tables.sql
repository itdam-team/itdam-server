-- 잇담 MVP DDL v0.6 (PostgreSQL 16 이상, Supabase 기본 17) — 2부: 스키마와 테이블
-- v0.6 (12/16): 표 구조를 DB 명세 v0.3.1 / API 명세 v0.3.1에 맞춤. 스키마 나눔·소유자·감사 기록은 v0.5 그대로.
--   v0.3.1 명세와 다른 점(RLS를 위해 넣음):
--   · medication_schedules, appointment_memos, vital_measurements, visit_summaries에 user_id 추가
--     → 모든 app 표가 user_id 하나로 "본인 행만" 정책을 받는다. 부모와 같은 사용자인지는 복합 FK가 보장한다.
--   · users.health_updated_at(건강 카드 "마지막 수정일")은 4부 트리거가 채운다.
--   · ops.notification_log(알림 중복 방지), ops.storage_deletions(사진 삭제 대기열)는 v0.5에서 가져옴.
-- 1부(역할)를 먼저 실행한 뒤, SET ROLE itdam_owner 상태로 실행
-- Supabase에는 플랫폼용 auth 스키마가 이미 있으므로 로그인 수단·세션 스키마 이름은 account로 한다.
-- 파일 전체가 한 트랜잭션이다. 중간에 실패하면 아무것도 남지 않는다.
BEGIN;
CREATE SCHEMA app     AUTHORIZATION itdam_owner;  -- 사용자 데이터(모두 RLS)
CREATE SCHEMA account AUTHORIZATION itdam_owner;  -- 로그인 수단·세션(RLS, 함수로만 조회)
CREATE SCHEMA ref     AUTHORIZATION itdam_owner;  -- 기준 데이터(읽기 전용)
CREATE SCHEMA ops     AUTHORIZATION itdam_owner;  -- 운영 데이터(알림 발송 기록, 파일 삭제 대기, 카카오 연결 끊기)
CREATE SCHEMA audit   AUTHORIZATION itdam_owner;  -- 접속기록·권한 변경 기록(추가만 가능)
CREATE SCHEMA sec     AUTHORIZATION itdam_owner;  -- SECURITY DEFINER 함수

-- ───────── 2. 계정 · 인증 ─────────
CREATE TABLE app.users (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  signup_step VARCHAR(10) NOT NULL DEFAULT 'CONSENT' CHECK (signup_step IN ('CONSENT','PROFILE','DONE')),
  health_updated_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE account.auth_identities (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES app.users(id) ON DELETE CASCADE,
  provider VARCHAR(10) NOT NULL CHECK (provider IN ('GOOGLE','KAKAO')),
  provider_subject VARCHAR(255) NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (provider, provider_subject)
);
CREATE INDEX ix_identities_user ON account.auth_identities (user_id);

CREATE TABLE account.auth_sessions (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES app.users(id) ON DELETE CASCADE,
  device_id UUID NOT NULL,
  refresh_token_hash BYTEA NOT NULL UNIQUE,
  prev_refresh_token_hash BYTEA,
  rotated_at TIMESTAMPTZ,
  grace_token_enc BYTEA,
  expires_at TIMESTAMPTZ NOT NULL,
  revoked_at TIMESTAMPTZ,
  revoke_reason VARCHAR(20) CHECK (revoke_reason IN ('LOGOUT','RELOGIN','REUSED','WITHDRAW')),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CHECK ((revoked_at IS NULL) = (revoke_reason IS NULL))
);
CREATE INDEX ix_sessions_user ON account.auth_sessions (user_id) WHERE revoked_at IS NULL;
CREATE INDEX ix_sessions_device ON account.auth_sessions (device_id) WHERE revoked_at IS NULL;
CREATE INDEX ix_sessions_prev ON account.auth_sessions (prev_refresh_token_hash) WHERE prev_refresh_token_hash IS NOT NULL;

CREATE TABLE app.user_profiles (
  user_id BIGINT PRIMARY KEY REFERENCES app.users(id) ON DELETE CASCADE,
  name VARCHAR(50) NOT NULL CHECK (char_length(btrim(name)) > 0),
  birth_date DATE NOT NULL,
  sex CHAR(1) NOT NULL CHECK (sex IN ('M','F')),
  blood_abo VARCHAR(7) CHECK (blood_abo IN ('A','B','AB','O','UNKNOWN')),
  blood_rh VARCHAR(7) CHECK (blood_rh IN ('POS','NEG','UNKNOWN')),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE app.user_consents (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES app.users(id) ON DELETE CASCADE,
  consent_type VARCHAR(20) NOT NULL CHECK (consent_type IN ('AGE_OVER_14','TERMS','PRIVACY','HEALTH_DATA','DOCTOR_VIEW')),
  doc_version VARCHAR(20) NOT NULL,
  agreed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  withdrawn_at TIMESTAMPTZ
);
CREATE INDEX ix_consents_user ON app.user_consents (user_id, consent_type, agreed_at DESC);

CREATE TABLE ref.consent_documents (
  consent_type VARCHAR(20) NOT NULL CHECK (consent_type IN ('TERMS','PRIVACY','HEALTH_DATA','DOCTOR_VIEW')),
  version VARCHAR(20) NOT NULL,
  title VARCHAR(100) NOT NULL,
  url VARCHAR(255),
  required BOOLEAN NOT NULL,
  effective_at TIMESTAMPTZ NOT NULL,
  PRIMARY KEY (consent_type, version)
);
-- 동의 문서 행(제목·주소·버전)은 문서가 정해지면 넣는다(이 파일에는 시드 없음).

-- ───────── 3. 문진 ─────────
CREATE TABLE app.intake_answers (
  user_id BIGINT NOT NULL REFERENCES app.users(id) ON DELETE CASCADE,
  question VARCHAR(20) NOT NULL CHECK (question IN ('DIAGNOSIS','DRUG_REACTION','SURGERY','ADMISSION','IMPLANT','CURRENT_MEDS')),
  answer VARCHAR(10) NOT NULL CHECK (answer IN ('YES','NO','DONT_KNOW','SKIPPED')),
  answered_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (user_id, question),
  CHECK (answer <> 'DONT_KNOW' OR question = 'CURRENT_MEDS')
);

CREATE TABLE ref.disease_master (
  code VARCHAR(20) PRIMARY KEY,
  name_ko VARCHAR(50) NOT NULL,
  measurement_type VARCHAR(10) CHECK (measurement_type IN ('BP','GLUCOSE')),
  sort_order SMALLINT NOT NULL
);
INSERT INTO ref.disease_master VALUES
 ('HTN','고혈압','BP',1),('DM','당뇨병','GLUCOSE',2),('DYSLIPIDEMIA','이상지질혈증',NULL,3),
 ('HF','심부전',NULL,4),('MI','심근경색',NULL,5),('ARRHYTHMIA','부정맥',NULL,6),
 ('ASTHMA','천식',NULL,7),('COPD','COPD',NULL,8),('PNEUMONIA','폐렴',NULL,9),
 ('CKD','신부전',NULL,10),('STROKE','뇌졸중',NULL,11);

CREATE TABLE app.user_diagnoses (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES app.users(id) ON DELETE CASCADE,
  disease_code VARCHAR(20) REFERENCES ref.disease_master(code),
  custom_name VARCHAR(50),
  period_type VARCHAR(10) CHECK (period_type IN ('YEAR','WITHIN_5Y','Y5_TO_10','OVER_10Y','UNKNOWN')),
  period_year SMALLINT CHECK (period_year BETWEEN 1900 AND 2100),
  hospital_name VARCHAR(100),
  hospital_unknown BOOLEAN NOT NULL DEFAULT false,
  treatment_status VARCHAR(15) CHECK (treatment_status IN ('TREATING','NOT_TREATING','UNKNOWN')),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  deleted_at TIMESTAMPTZ,
  CHECK (disease_code IS NOT NULL OR custom_name IS NOT NULL),
  CHECK (NOT hospital_unknown OR hospital_name IS NULL),
  CHECK ((period_type = 'YEAR') = (period_year IS NOT NULL))
);
CREATE UNIQUE INDEX ux_diag_code ON app.user_diagnoses (user_id, disease_code) WHERE disease_code IS NOT NULL;  -- 숨긴 행 포함(되살려 씀)
CREATE INDEX ix_diag_user ON app.user_diagnoses (user_id) WHERE deleted_at IS NULL;

CREATE TABLE app.drug_reactions (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES app.users(id) ON DELETE CASCADE,
  drug_name VARCHAR(100),
  symptom VARCHAR(500) NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_reactions_user ON app.drug_reactions (user_id);

CREATE TABLE app.surgeries (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES app.users(id) ON DELETE CASCADE,
  name VARCHAR(100) NOT NULL,
  period_type VARCHAR(10) CHECK (period_type IN ('YEAR','WITHIN_5Y','Y5_TO_10','OVER_10Y','UNKNOWN')),
  period_year SMALLINT CHECK (period_year BETWEEN 1900 AND 2100),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_surgeries_user ON app.surgeries (user_id);

CREATE TABLE app.admissions (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES app.users(id) ON DELETE CASCADE,
  reason VARCHAR(200) NOT NULL,
  period_type VARCHAR(10) CHECK (period_type IN ('YEAR','WITHIN_5Y','Y5_TO_10','OVER_10Y','UNKNOWN')),
  period_year SMALLINT CHECK (period_year BETWEEN 1900 AND 2100),
  hospital_name VARCHAR(100),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_admissions_user ON app.admissions (user_id);

CREATE TABLE app.implants (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES app.users(id) ON DELETE CASCADE,
  device_type VARCHAR(50) NOT NULL,
  period_type VARCHAR(10) CHECK (period_type IN ('YEAR','WITHIN_5Y','Y5_TO_10','OVER_10Y','UNKNOWN')),
  period_year SMALLINT CHECK (period_year BETWEEN 1900 AND 2100),
  note VARCHAR(200),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_implants_user ON app.implants (user_id);

-- ───────── 4. 약 · 복약 ─────────
CREATE TABLE app.ocr_jobs (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES app.users(id) ON DELETE CASCADE,
  status VARCHAR(10) NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING','DONE','FAILED')),
  image_object_key VARCHAR(255),
  result JSONB,
  error_code VARCHAR(20) CHECK (error_code IN ('UNREADABLE','NOT_ENVELOPE','TIMEOUT','ENGINE_ERROR')),
  captured_on DATE NOT NULL,
  normalizer_version VARCHAR(20),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  finished_at TIMESTAMPTZ,
  expires_at TIMESTAMPTZ NOT NULL DEFAULT now() + interval '24 hours',
  purged_at TIMESTAMPTZ,
  CHECK ((status = 'FAILED') = (error_code IS NOT NULL)),
  UNIQUE (user_id, id)
);
CREATE INDEX ix_ocr_user ON app.ocr_jobs (user_id, created_at DESC);
CREATE INDEX ix_ocr_expire ON app.ocr_jobs (expires_at) WHERE purged_at IS NULL;
CREATE INDEX ix_ocr_pending ON app.ocr_jobs (created_at) WHERE status = 'PENDING';

CREATE TABLE app.med_bundles (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES app.users(id) ON DELETE CASCADE,
  name VARCHAR(30) NOT NULL CHECK (char_length(btrim(name)) > 0),
  start_date DATE NOT NULL,
  notify BOOLEAN NOT NULL,
  source VARCHAR(10) NOT NULL CHECK (source IN ('PHOTO','MANUAL')),
  ocr_job_id BIGINT,
  dispensing_date DATE,
  hospital_name VARCHAR(100),
  pharmacy_name VARCHAR(100),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  deleted_on DATE,
  UNIQUE (user_id, id),
  FOREIGN KEY (user_id, ocr_job_id) REFERENCES app.ocr_jobs(user_id, id) ON DELETE SET NULL (ocr_job_id)
);
CREATE INDEX ix_bundles_user ON app.med_bundles (user_id) WHERE deleted_on IS NULL;

CREATE TABLE app.medications (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  bundle_id BIGINT NOT NULL,
  user_id BIGINT NOT NULL REFERENCES app.users(id) ON DELETE CASCADE,
  name VARCHAR(100) NOT NULL CHECK (char_length(btrim(name)) > 0),
  dose_text VARCHAR(30) NOT NULL,
  meal_relation VARCHAR(10) CHECK (meal_relation IN ('BEFORE','AFTER','WITH','ANY')),
  caution VARCHAR(300),
  storage VARCHAR(30) CHECK (storage IN ('ROOM_TEMP','ROOM_TEMP_LIGHT_PROTECTED')),
  mfds_item_seq VARCHAR(20),
  image_url VARCHAR(500) CHECK (image_url ~ '^https://'),
  ingredient_name VARCHAR(300),
  strength VARCHAR(50),
  instruction_raw VARCHAR(500),
  dose_columns_raw JSONB,
  ocr_index SMALLINT,
  sort_order SMALLINT NOT NULL DEFAULT 0,
  removed_on DATE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (user_id, id),
  FOREIGN KEY (user_id, bundle_id) REFERENCES app.med_bundles(user_id, id) ON DELETE CASCADE
);
CREATE INDEX ix_meds_bundle ON app.medications (bundle_id);

CREATE TABLE app.medication_schedules (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES app.users(id) ON DELETE CASCADE,  -- v0.6: RLS용
  medication_id BIGINT NOT NULL,
  valid_from DATE NOT NULL,
  valid_to DATE,
  slots VARCHAR(10)[] NOT NULL,
  duration_days SMALLINT CHECK (duration_days > 0),
  continuous BOOLEAN NOT NULL DEFAULT false,
  is_prn BOOLEAN GENERATED ALWAYS AS ('PRN' = ANY (slots)) STORED,
  daily_times SMALLINT GENERATED ALWAYS AS (CASE WHEN 'PRN' = ANY (slots) THEN NULL ELSE cardinality(slots) END) STORED,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (medication_id, valid_from),
  CHECK (valid_to IS NULL OR valid_to >= valid_from),
  CHECK (cardinality(slots) >= 1),
  CHECK (slots <@ ARRAY['MORNING','LUNCH','DINNER','BEDTIME','PRN']::VARCHAR(10)[]),
  CHECK (NOT ('PRN' = ANY (slots)) OR cardinality(slots) = 1),
  CHECK (continuous OR duration_days IS NOT NULL OR 'PRN' = ANY (slots)),
  CHECK (NOT ('PRN' = ANY (slots)) OR (continuous AND duration_days IS NULL)),
  FOREIGN KEY (user_id, medication_id) REFERENCES app.medications(user_id, id) ON DELETE CASCADE
);
CREATE UNIQUE INDEX ux_sched_current ON app.medication_schedules (medication_id) WHERE valid_to IS NULL;

CREATE TABLE app.dose_checks (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES app.users(id) ON DELETE CASCADE,
  medication_id BIGINT NOT NULL,
  dose_date DATE NOT NULL,
  slot VARCHAR(10) NOT NULL CHECK (slot IN ('MORNING','LUNCH','DINNER','BEDTIME','PRN')),
  quantity SMALLINT CHECK (quantity > 0),
  checked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (medication_id, dose_date, slot),
  FOREIGN KEY (user_id, medication_id) REFERENCES app.medications(user_id, id) ON DELETE CASCADE
);
CREATE INDEX ix_checks_user_date ON app.dose_checks (user_id, dose_date);

-- ───────── 5. 진료 ─────────
CREATE TABLE app.appointments (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES app.users(id) ON DELETE CASCADE,
  kind VARCHAR(5) NOT NULL CHECK (kind IN ('VISIT','TEST')),
  hospital_text VARCHAR(100) NOT NULL,
  appt_date DATE NOT NULL,
  appt_time TIME,
  disease_choice VARCHAR(10) CHECK (disease_choice IN ('HTN','DM','OTHER')),
  custom_disease_name VARCHAR(50),
  measurement_type VARCHAR(10) CHECK (measurement_type IN ('BP','GLUCOSE')),
  prep_note VARCHAR(1000),
  started_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CHECK (custom_disease_name IS NULL OR disease_choice = 'OTHER'),
  CHECK (measurement_type IS NOT DISTINCT FROM (CASE disease_choice WHEN 'HTN' THEN 'BP' WHEN 'DM' THEN 'GLUCOSE' END)),
  UNIQUE (user_id, id)
);
CREATE INDEX ix_appt_user_date ON app.appointments (user_id, appt_date);
CREATE INDEX ix_appt_date ON app.appointments (appt_date);  -- 진료 알림 배치

CREATE TABLE app.appointment_memos (
  appointment_id BIGINT PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES app.users(id) ON DELETE CASCADE,  -- v0.6: RLS용
  questions TEXT CHECK (char_length(questions) <= 1000),
  memo TEXT CHECK (char_length(memo) <= 1000),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  FOREIGN KEY (user_id, appointment_id) REFERENCES app.appointments(user_id, id) ON DELETE CASCADE
);

CREATE TABLE app.vital_measurements (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES app.users(id) ON DELETE CASCADE,  -- v0.6: RLS용
  appointment_id BIGINT NOT NULL,
  type VARCHAR(10) NOT NULL CHECK (type IN ('BP','GLUCOSE')),
  systolic SMALLINT CHECK (systolic BETWEEN 40 AND 300),
  diastolic SMALLINT CHECK (diastolic BETWEEN 20 AND 200),
  glucose SMALLINT CHECK (glucose BETWEEN 10 AND 1000),
  glucose_context VARCHAR(15) CHECK (glucose_context IN ('FASTING','POSTPRANDIAL')),
  measured_at TIMESTAMPTZ,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (appointment_id, type),
  CHECK (type <> 'BP' OR (systolic IS NOT NULL AND diastolic IS NOT NULL AND measured_at IS NOT NULL)),
  FOREIGN KEY (user_id, appointment_id) REFERENCES app.appointments(user_id, id) ON DELETE CASCADE
);

CREATE TABLE app.visit_summaries (
  appointment_id BIGINT PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES app.users(id) ON DELETE CASCADE,  -- v0.6: RLS용
  heard_explanation TEXT,
  med_change VARCHAR(10) CHECK (med_change IN ('CHANGED','SAME','UNKNOWN')),
  next_appt_known VARCHAR(10) CHECK (next_appt_known IN ('KNOWN','UNKNOWN')),
  next_appointment_id BIGINT,
  todo_note TEXT CHECK (char_length(todo_note) <= 1000),
  saved_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  FOREIGN KEY (user_id, appointment_id) REFERENCES app.appointments(user_id, id) ON DELETE CASCADE,
  FOREIGN KEY (user_id, next_appointment_id) REFERENCES app.appointments(user_id, id) ON DELETE SET NULL (next_appointment_id)
);

-- ───────── 6. 건강 카드 공유 ─────────
CREATE TABLE app.share_settings (
  user_id BIGINT PRIMARY KEY REFERENCES app.users(id) ON DELETE CASCADE,
  show_blood_type BOOLEAN NOT NULL DEFAULT true,
  show_medications BOOLEAN NOT NULL DEFAULT true,
  show_drug_reactions BOOLEAN NOT NULL DEFAULT true,
  show_diagnoses BOOLEAN NOT NULL DEFAULT true,
  show_history BOOLEAN NOT NULL DEFAULT true,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE app.share_links (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES app.users(id) ON DELETE CASCADE,
  token_hash BYTEA NOT NULL UNIQUE,
  issued_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  expires_at TIMESTAMPTZ NOT NULL,
  revoked_at TIMESTAMPTZ
);
CREATE INDEX ix_links_active ON app.share_links (user_id) WHERE revoked_at IS NULL;

-- ───────── 7. 알림 ─────────
CREATE TABLE app.notification_settings (
  user_id BIGINT PRIMARY KEY REFERENCES app.users(id) ON DELETE CASCADE,
  medication_enabled BOOLEAN NOT NULL DEFAULT true,
  appointment_enabled BOOLEAN NOT NULL DEFAULT true,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE app.push_tokens (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  device_id UUID NOT NULL UNIQUE,
  user_id BIGINT NOT NULL REFERENCES app.users(id) ON DELETE CASCADE,
  platform VARCHAR(10) NOT NULL CHECK (platform IN ('ANDROID','IOS')),
  token TEXT NOT NULL UNIQUE CHECK (char_length(token) <= 4096),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_push_user ON app.push_tokens (user_id);

CREATE TABLE app.notifications (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES app.users(id) ON DELETE CASCADE,
  type VARCHAR(25) NOT NULL CHECK (type IN ('APPOINTMENT','MEDICATION','MEDICATION_NO_CHECK')),
  title VARCHAR(100) NOT NULL,
  body VARCHAR(200) NOT NULL,
  target_date DATE,
  appointment_id BIGINT,
  sent_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  read_at TIMESTAMPTZ,
  FOREIGN KEY (user_id, appointment_id) REFERENCES app.appointments(user_id, id) ON DELETE SET NULL (appointment_id)
);
CREATE INDEX ix_noti_user ON app.notifications (user_id, sent_at DESC);

-- 알림 중복 방지(같은 날 같은 시간대·같은 진료는 한 번만). 사용자에게 보이지 않음
CREATE TABLE ops.notification_log (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES app.users(id) ON DELETE CASCADE,
  kind VARCHAR(12) NOT NULL CHECK (kind IN ('MEDICATION','APPOINTMENT')),
  dedupe_key VARCHAR(100) NOT NULL,
  sent_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (user_id, dedupe_key)
);

-- 사진 파일 삭제 대기열 (사용자 행이 지워져도 남도록 FK 없음)
CREATE TABLE ops.storage_deletions (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  object_key VARCHAR(255) NOT NULL,
  due_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  done_at TIMESTAMPTZ
);
CREATE INDEX ix_storage_due ON ops.storage_deletions (due_at) WHERE done_at IS NULL;

-- 탈퇴 뒤 카카오 연결 끊기 재시도 (users와 FK 없음: 탈퇴 뒤에도 남아 재시도)
CREATE TABLE ops.social_unlink_jobs (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  provider VARCHAR(10) NOT NULL CHECK (provider IN ('KAKAO')),
  provider_subject VARCHAR(255) NOT NULL,
  attempts SMALLINT NOT NULL DEFAULT 0,
  next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_status SMALLINT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_unlink_next ON ops.social_unlink_jobs (next_attempt_at);

-- ───────── 감사 기록 (추가만 가능) ─────────
-- 접속기록: 개인정보처리시스템에 접속한 자(정보주체 제외)가 개인정보를 처리한 기록. 민감정보 처리 시스템이므로 2년 이상 보관
CREATE TABLE audit.access_log (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  actor VARCHAR(100) NOT NULL,             -- 식별자(DB 역할 또는 운영자 계정)
  accessed_at TIMESTAMPTZ NOT NULL DEFAULT now(),  -- 접속일시
  client_addr INET,                         -- 접속지 정보
  subject_user_id BIGINT,                   -- 처리한 정보주체(탈퇴 후에도 남도록 FK 없음)
  action VARCHAR(20) NOT NULL CHECK (action IN ('READ','UPDATE','DELETE','EXPORT','LOGIN')),  -- 수행업무
  target VARCHAR(100) NOT NULL,             -- 대상 테이블·기능
  reason VARCHAR(300),                      -- 접근 사유(다운로드·조회 사유)
  rows_affected INTEGER
);
CREATE INDEX ix_access_log_time ON audit.access_log (accessed_at);
-- 접근 권한 부여·변경·말소 기록: 최소 3년 보관
CREATE TABLE audit.privilege_log (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  changed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  changed_by VARCHAR(100) NOT NULL DEFAULT session_user,
  command_tag VARCHAR(50) NOT NULL,
  detail TEXT NOT NULL
);

-- 권한 변경 자동 기록 함수. 3부의 이벤트 트리거가 이 함수를 부른다.
-- 소유자(itdam_owner) 권한으로 실행되므로, GRANT·REVOKE를 실행한 역할이 누구든 기록 표에 쓸 수 있다.
CREATE FUNCTION audit.log_privilege_change() RETURNS event_trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r record;
BEGIN
  FOR r IN SELECT * FROM pg_event_trigger_ddl_commands() LOOP
    INSERT INTO audit.privilege_log (command_tag, detail) VALUES (r.command_tag, left(current_query(), 2000));
  END LOOP;
END $$;
REVOKE ALL ON FUNCTION audit.log_privilege_change() FROM PUBLIC;

COMMIT;
