# 백엔드 인수인계 (2026-12-18 기준)

12/16까지 진행한 백엔드 세팅(Supabase · Vercel · FastAPI)과 로그인 API를 이어받기 위한 문서입니다.
기준 명세는 **API · DB 명세 v0.3.1**이고, 이 폴더의 [openapi.yaml](openapi.yaml)(API)과 [DB_명세서_v0.3.1.md](DB_명세서_v0.3.1.md)(DB)입니다. 실제 DB에 들어간 구조는 [sql/](../sql/)이 기준이고, 명세와 다른 점은 4장에 있습니다.

비밀번호 · 키 값은 저장소에 넣지 않습니다(public 저장소). 필요하면 재헌에게 따로 받으세요.

## 1. 지금 상태

| 항목 | 상태 |
|---|---|
| DB | Supabase(서울 리전, Data API 끔). SQL v0.6의 11-1~11-4 실행 완료. **11-5 인덱스 · 11-6 탈퇴 수정은 아직 실행 안 함**. 로그인 역할 비밀번호는 itdam_api · itdam_web · itdam_worker 3개만 설정(itdam_migrator · itdam_backup은 비밀번호 없음) |
| 서버 | https://itdam-server.vercel.app · API 문서 [/docs](https://itdam-server.vercel.app/docs) · 연결 확인 `/health`, `/health/db`. Vercel 팀 It-dam(Hobby), 리전 icn1(`vercel.json`). 루트 `/`가 404인 것은 정상 |
| API | 로그인 묶음 5개 배포(커밋 `01665ef`, 12/16): `POST /auth/{provider}/login`, `POST /auth/refresh`, `POST /auth/logout`, `GET /me`, `DELETE /me`. 나머지 49개는 구현했지만 **아직 배포 전**이고, `/ocr-jobs` 3개는 미착수(7번) |
| 저장소 | `main`에 push하면 Vercel이 자동 배포. 안드로이드 앱은 별도 저장소 |

API별 진행 상황은 노션 '잇담 팀 홈 > API 개발현황' 표에서 관리합니다. 새 API를 배포하면 그 표의 상태 · 커밋 · 배포일을 바꿔 주세요.

## 2. 로컬 실행

Python 3.12 · FastAPI · psycopg 3 · PyJWT · pydantic-settings. 폴더 구조와 실행 방법은 [README](../README.md)에 있습니다. 요약:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
copy .env.example .env      # 값 채우기 (3번 참고)
uvicorn app.main:app --reload
```

- http://127.0.0.1:8000/health → `{"status":"ok"}`
- http://127.0.0.1:8000/health/db → `db_user`가 `itdam_api`이면 정상
- http://127.0.0.1:8000/docs → API 문서

테스트는 `pytest`. 로그인 통합 테스트(`tests/test_auth_db.py`)는 `TEST_DATABASE_URL`이 있을 때만 돌고 테스트 사용자를 실제로 만들기 때문에, **로컬 테스트 DB 주소만** 넣습니다(Supabase 운영 DB 주소 금지).

## 3. 환경변수

이름과 받는 곳만 적습니다. 칸마다 설명은 [.env.example](../.env.example)에도 있습니다.

| 이름 | 내용 |
|---|---|
| `APP_ENV` | 로컬 `local`, Vercel `production` |
| `DATABASE_URL` | Supabase > Connect > Transaction pooler(포트 6543) 주소. 사용자 이름을 postgres 대신 `itdam_api.<project_ref>`로 바꿈. 비밀번호는 재헌에게 받기 |
| `JWT_SECRET` | 액세스 토큰 서명 키, 32자 이상 무작위. 로컬과 production은 다른 값. 바꾸면 전원 재로그인 |
| `GOOGLE_CLIENT_IDS` | 앱이 ID 토큰을 받을 때 쓰는 Google 웹 클라이언트 ID(여러 개면 쉼표). 아직 미확정(7번) |
| `KAKAO_APP_ID` | 카카오 디벨로퍼스 앱 ID(숫자). 아직 미확정(7번) |
| `KAKAO_ADMIN_KEY` | 탈퇴할 때 카카오 연결 끊기용 어드민 키. 공개 금지. 없으면 연결 끊기만 건너뜀 |
| `WORKER_DATABASE_URL` | 카카오 연결 끊기용. `DATABASE_URL`과 같은 주소에 사용자 이름만 `itdam_worker.<project_ref>`, 비밀번호는 itdam_worker의 것. 없으면 연결 끊기만 건너뜀 |
| `WEB_DATABASE_URL` | 웹 레포트(QR)용. `DATABASE_URL`과 같은 주소에 사용자 이름만 `itdam_web.<project_ref>`, 비밀번호는 itdam_web의 것. 없으면 `/public/reports`가 503 |
| `SHARE_BASE_URL` | QR이 여는 웹 페이지 주소. 뒤에 `/r/<토큰>`이 붙음. 도메인 미정(7번) |
| `MFDS_API_KEY` | 공공데이터포털 '의약품 낱알식별 정보' 일반 인증키(Decoding). 없으면 `/drug-search`가 503 |
| `DEV_LOGIN` | 키 없이 테스트할 때만 `true`. `provider_token`에 `dev:아무값`을 넣으면 그 값으로 로그인. production에서는 켜도 꺼짐 |
| `TEST_DATABASE_URL` | 통합 테스트용 로컬 DB(선택) |

Vercel 팀 멤버라면 값을 따로 받지 않고 Vercel CLI로 가져올 수 있습니다: `vercel link` 후 `vercel env pull .env --environment=production`. 받은 뒤 `APP_ENV=local`로 바꾸고 `JWT_SECRET`은 로컬용 값으로 새로 만듭니다. Sensitive로 저장한 값은 비어서 내려오니 그 값만 따로 받습니다.

Vercel 프로젝트 설정 > Environment Variables에 `DATABASE_URL`, `APP_ENV`, `JWT_SECRET`, `GOOGLE_CLIENT_IDS`, `KAKAO_APP_ID`를 넣고, 바꾼 뒤에는 Redeploy해야 반영됩니다.

## 4. DB 세팅 SQL v0.6

노션 명세 페이지 'DB 세팅' 토글에 있는 파일은 v0.5입니다. **Supabase에 실제로 들어간 것은 이 저장소 [sql/](../sql/)의 v0.6**입니다. 자세한 설명은 [sql/README.md](../sql/README.md).

### 실행 순서 (Supabase SQL Editor)

| 순서 | 파일 | 실행 방법 |
|---|---|---|
| 1 | `11-1_roles.sql` | postgres 그대로. 끝나면 로그인 역할 비밀번호 설정(`ALTER ROLE itdam_api PASSWORD '...';`) |
| 2 | `11-2_tables.sql` | 맨 위에 `SET ROLE itdam_owner;` |
| 3 | `11-3_event_trigger.sql` | postgres 그대로(SET ROLE 없이). 4보다 먼저 |
| 4 | `11-4_security.sql` | 맨 위에 `SET ROLE itdam_owner;`. 마지막 권한 검사가 통과해야 성공 |
| 5 | `11-5_indexes.sql` | 빠진 FK · 탈퇴용 인덱스 6개. 파일 안에 SET ROLE 포함. **Supabase 미실행** |
| 6 | `11-6_fix_withdraw.sql` | 가입을 끝낸 사용자의 탈퇴 오류 수정. 파일 안에 SET ROLE 포함. **Supabase 미실행. 가입 API를 배포하기 전에 실행** |
| 7 | `11-7_purge_cron.sql` | 보관 기간이 지난 데이터를 매시간 자동 삭제(pg_cron). postgres 그대로 실행(SET ROLE 없이) |
| 8 | `11-8_memo_items.sql` | 진료 메모를 항목 목록으로, 다음 예약 `NONE` 추가. 파일 안에 SET ROLE 포함. **이 코드를 배포하기 직전에 한 번만 실행** |
| 9 | `11-9_report_view_time.sql` | 웹 레포트를 처음 연 때부터 30분 열람. 파일 안에 SET ROLE 포함. **이 코드를 배포하기 전에 한 번만 실행** |

파일마다 한 트랜잭션이라 실패하면 아무것도 남지 않습니다. 고친 뒤 같은 파일을 다시 실행하면 됩니다.
`sql/check/`의 두 파일은 로컬 PostgreSQL에서 psql로 돌리는 점검용입니다(운영 DB에서 돌리지 않음).

### v0.5 → v0.6 바뀐 점

11-1 · 11-3은 v0.5 그대로이고, 11-2 · 11-4만 DB 명세 v0.3.1에 맞춰 다시 썼습니다.

- 표 구조를 v0.3.1로 교체: ocr_jobs + med_bundles(v0.5의 med_envelopes 대신), dose_checks(dose_records 대신), share_settings + share_links(card_shares 대신), medications(meal_relation · storage · mfds_item_seq · image_url은 https만), medication_schedules(valid_from/to, PRN 시간대), appointments(disease_choice · measurement_type), appointment_memos, vital_measurements(혈압 · 혈당), visit_summaries, notifications, user_consents 5종 + ref.consent_documents, 문진 답 SKIPPED(v0.5는 LATER), 시기 period_type/period_year, 혈액형 ABO + RH, 세션 device_id · 유예 토큰
- 빠진 표(명세에 없음): lifestyles, drafts, appointment_symptoms/questions, measurements, appointment_records, prn_intakes, dose_time_settings, health_cards, card_shares, ref.drug_products, ops.idempotency_keys
- v0.5에서 가져온 표: ops.notification_log(알림 중복 방지), ops.storage_deletions(사진 삭제 대기열). ops.social_unlink_jobs는 명세의 표를 ops 스키마로 옮긴 것

### 명세 v0.3.1과 다른 점

- medication_schedules · appointment_memos · vital_measurements · visit_summaries에 **`user_id` 컬럼 추가**. 모든 app 표가 "본인 행만" RLS 정책 하나를 쓰게 하려는 것이고, 부모 행과 같은 사용자인지는 복합 FK가 막습니다. **API는 이 표에 INSERT할 때 `user_id`를 함께 넣어야 합니다.**

### API에서 DB를 쓰는 규칙

- 스키마: app · account · ref · ops · audit · sec. API는 `itdam_api` 역할로 접속합니다.
- RLS: 요청마다 트랜잭션 첫 문장에서 `set_config('app.user_id', …, true)`, `set_config('app.session_id', …, true)`를 넣어야 행이 보입니다. 코드에서는 `app/db/session.py`의 `user_transaction(user_id, session_id)`을 쓰면 됩니다.
- Supabase 풀러(6543)는 prepared statement를 지원하지 않아 `prepare_threshold=None`으로 꺼 두었습니다.
- 가입 단계: `app/api/deps.py`의 `check_session()`이 세션 폐기 여부를 보고, 가입을 마치지 않은 사용자는 403 `SIGNUP_INCOMPLETE`로 막습니다. 가입 중에 허용되는 API(명세 A1)는 `require_done=False`로 부릅니다.
- 로그아웃은 API가 직접 `account.auth_sessions`의 `revoked_at` · `revoke_reason`을 고치고 자기 `push_tokens` 행을 지웁니다. 나머지 엔드포인트는 itdam_api로 표를 직접 읽고 씁니다.

### sec 함수

| 함수 | 역할 | 쓰는 API |
|---|---|---|
| `sec.login(provider, subject, device_id, refresh_hash, expires_at)` | itdam_api | `POST /auth/{provider}/login` (사용 중). 같은 기기 이전 세션 RELOGIN 폐기, 이 기기의 다른 계정 푸시 토큰 삭제 |
| `sec.rotate_session(old_hash, new_hash, new_grace_enc, expires_at[, grace])` | itdam_api | `POST /auth/refresh` (사용 중). 결과 ROTATED / GRACE / REUSED / INVALID. REUSED일 때도 커밋해야 세션 폐기가 남음 |
| `sec.register_push_token(device_id, platform, token)` | itdam_api | `PUT /push-tokens` |
| `sec.withdraw()` | itdam_api | `DELETE /me` (사용 중). 카카오 연결 끊기 작업 등록 후 사용자 삭제(하위 표 CASCADE, 사진 키는 삭제 대기열로) |
| `sec.open_report(token_hash, view_minutes)` | itdam_web | `GET /public/reports/{token}`. 처음 열 때 열람 시간 시작(11-9). NULL이면 410 |
| `sec.due_medication_reminders`, `sec.due_appointment_reminders`, `sec.record_notification`, `sec.push_tokens_for`, `sec.drop_push_token`, `sec.fail_stale_ocr`, `sec.purge_expired` | itdam_worker | 알림 · 정리 배치 |

## 5. 결정사항

- API · DB는 명세 v0.3.1 기준으로 구현합니다(12/16).
- Vercel은 API 배포만 합니다. 알림 cron은 Supabase에서 돌립니다(Vercel Hobby 크론은 하루 1회라 분 단위 알림 불가). pg_cron + pg_net으로 Vercel 내부 엔드포인트를 부를지, Supabase Edge Function으로 할지는 구현 때 정합니다(12/16, 재헌 · 용훈).
- FCM 토큰도 Supabase(`app.push_tokens`)에 저장하고, 앱은 `PUT /push-tokens`로 등록합니다.
- 토큰: 액세스 1시간, 리프레시 60일, 동시 갱신 유예 30초, 리프레시 재사용 감지 시 세션 폐기.
- 에러 본문은 명세 A1 형식(`app/core/errors.py`의 `ApiError`)을 씁니다.

## 6. 다음 작업

### `main`에 배포하기 전에 꼭

1. Supabase에 `11-5_indexes.sql`, `11-6_fix_withdraw.sql` 실행. 11-6이 없으면 가입을 끝낸 사용자가 탈퇴할 수 없습니다.
2. `ref.consent_documents`에 실제 동의 문서(제목 · 주소 · 버전) 넣기. 없으면 아무도 가입을 끝낼 수 없습니다.
3. Vercel에 `WEB_DATABASE_URL`, `SHARE_BASE_URL`, `MFDS_API_KEY` 넣기(3번).

### 그다음

1. `/ocr-jobs` 3개: OCR 엔진과 사진 저장소를 정한 뒤 구현. `POST /med-bundles`의 `source=PHOTO`는 OCR 결과가 있으면 동작합니다.
2. 알림 보내기: cron 방식 결정. 지금은 알림 설정과 내역 조회만 있고 실제로 보내지 않습니다. 복약 알림 대상 쿼리(`sec.due_medication_reminders`)가 전체 스캔이라 이때 같이 손보기
3. 카카오 연결 끊기 재시도: 지금은 탈퇴할 때마다 방금 탈퇴한 사용자와 전에 실패한 작업을 함께 시도합니다(`app/services/kakao_unlink.py`). 시간마다 재시도하려면 배치가 따로 필요합니다
4. 약 이름 검색 캐시: Vercel은 요청 사이 메모리가 남지 않으므로, 호출 한도에 걸리면 DB 표를 추가

## 7. 미해결

- Google 웹 클라이언트 ID · 카카오 앱 ID를 안드로이드 쪽에 확인 중입니다. 이 값이 들어가기 전까지 운영 서버에서는 실제 소셜 로그인이 안 되고, 로컬에서 `DEV_LOGIN`으로만 테스트할 수 있습니다.
- OCR 엔진: 외부 서비스를 쓰면 약봉투 사진이 그 회사로 넘어가므로 개인정보 처리방침에도 적어야 합니다.
- 사진 저장소, 웹 레포트 도메인(`SHARE_BASE_URL`)이 정해지지 않았습니다.
- 생년월일이 만 14세 미만인 가입을 서버에서 막을지 정해지지 않았습니다. 지금은 막지 않습니다.
- 명세는 진료 요약에 저장한 다음 진료 날짜를 돌려주라고 하지만 `visit_summaries`에 날짜 칸이 없어, 연결된 일정이 없으면 `null`을 줍니다.
- `/public/reports/{token}`의 토큰은 Vercel 접속 로그의 경로에 남습니다(처음 연 때부터 30분 뒤 만료). 명세는 가리라고 합니다.
