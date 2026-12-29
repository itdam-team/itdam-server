# 잇담 DB SQL v0.6 (2026-12-16)

API 명세 v0.3.1 · DB 명세 v0.3.1에 맞춘 판입니다. 노션의 11-1~11-4(v0.5)에서 **11-2와 11-4만 고쳤고**, 11-1 · 11-3은 원본 그대로입니다.

## 실행 순서 (Supabase SQL Editor)

| 순서 | 파일 | 실행 방법 |
|---|---|---|
| 1 | 11-1_roles.sql | postgres 그대로. 끝나면 로그인 역할 비밀번호 설정: `ALTER ROLE itdam_api PASSWORD '...';` (itdam_web · itdam_worker · itdam_migrator · itdam_backup도) |
| 2 | 11-2_tables.sql | 같은 실행 창 맨 위에 `SET ROLE itdam_owner;`를 붙여 실행 |
| 3 | 11-3_event_trigger.sql | postgres 그대로(SET ROLE 없이). 4보다 먼저 |
| 4 | 11-4_security.sql | 맨 위에 `SET ROLE itdam_owner;`. 마지막 "잇담 밖 역할에 권한이 있음" 검사가 통과해야 성공 |
| 5 | 11-5_indexes.sql | 빠진 FK · 탈퇴용 인덱스 6개. 파일 안에 `SET ROLE` 포함. **Supabase 미실행(12/18 기준)** |
| 6 | 11-6_fix_withdraw.sql | 가입을 끝낸 사용자의 탈퇴 오류 수정. 파일 안에 `SET ROLE` 포함. **Supabase 미실행. 가입 API를 배포하기 전에 실행** |
| 7 | 11-7_purge_cron.sql | 보관 기간이 지난 데이터를 매시간 자동 삭제(pg_cron). postgres 그대로 실행(SET ROLE 없이) |
| 8 | 11-8_memo_items.sql | 진료 메모를 항목 목록으로, 다음 예약 `NONE` 추가. 파일 안에 `SET ROLE` 포함. **이 코드를 배포하기 직전에 한 번만 실행** |
| 9 | 11-9_report_view_time.sql | 웹 레포트를 처음 연 때부터 30분 열람. 파일 안에 `SET ROLE` 포함. **이 코드를 배포하기 전에 한 번만 실행** |

파일마다 한 트랜잭션이라 실패하면 아무것도 남지 않습니다. 원인을 고친 뒤 같은 파일을 다시 실행하면 됩니다.

## v0.5 → v0.6 바뀐 점

- 표 구조를 DB 명세 v0.3.1로 교체: ocr_jobs + med_bundles, medications(meal_relation · storage · mfds_item_seq · image_url https만), medication_schedules(valid_from/to, PRN 시간대), dose_checks, appointments(disease_choice · measurement_type), appointment_memos, vital_measurements(혈압 · 혈당), visit_summaries, share_settings + share_links, notifications, user_consents 5종 + ref.consent_documents, 문진 답 SKIPPED, 시기 period_type/period_year, 혈액형 ABO + RH, 세션 device_id · 유예 토큰.
- 빠진 표: lifestyles, drafts, appointment_symptoms/questions, measurements, appointment_records, prn_intakes, dose_time_settings, health_cards, card_shares, ref.drug_products, ops.idempotency_keys (명세에 없음).
- **명세와 다르게 넣은 것**: medication_schedules · appointment_memos · vital_measurements · visit_summaries에 `user_id`를 넣었습니다. 모든 app 표가 "본인 행만" 정책 하나를 받게 하려는 것이고, 부모와 같은 사용자인지는 복합 FK가 막습니다. API는 INSERT 때 user_id를 함께 넣어야 합니다.
- ops.notification_log(알림 중복 방지), ops.storage_deletions(사진 삭제 대기열)는 v0.5에서 가져왔습니다. ops.social_unlink_jobs는 명세의 표를 ops로 옮긴 것입니다.

## sec 함수 (API 연결)

| 함수 | 부르는 역할 | 쓰는 API |
|---|---|---|
| `sec.login(provider, subject, device_id, refresh_hash, expires_at)` → user_id, session_id, signup_step | itdam_api | `POST /auth/{provider}/login`. 같은 기기 이전 세션 RELOGIN 폐기, 이 기기의 다른 계정 푸시 토큰 삭제 |
| `sec.rotate_session(old_hash, new_hash, new_grace_enc, expires_at[, grace])` → outcome(ROTATED/GRACE/REUSED/INVALID), … | itdam_api | `POST /auth/refresh`. GRACE면 돌려준 `grace_token_enc`를 풀어 같은 리프레시 토큰을 다시 줌. **REUSED일 때도 트랜잭션을 커밋**해야 세션 폐기가 남음 |
| `sec.register_push_token(device_id, platform, token)` | itdam_api | `PUT /push-tokens` |
| `sec.withdraw()` | itdam_api | `DELETE /me`. 카카오 연결 끊기 작업을 넣고 사용자 삭제(하위 표 CASCADE, 사진 키는 삭제 대기열로). API는 users를 직접 지울 수 없음 |
| `sec.open_report(token_hash, view_minutes)` → jsonb 또는 NULL | itdam_web | `GET /public/reports/{token}`. 처음 열 때 열람 시간을 시작하고 `sec.public_card` 결과를 돌려줌. PublicReport에서 `notice` · `view_minutes`만 빼고 만듦. NULL이면 410 |
| `sec.due_medication_reminders(date, slot)`, `sec.due_appointment_reminders(date)`, `sec.record_notification(...)`, `sec.push_tokens_for(ids)`, `sec.drop_push_token(token)`, `sec.fail_stale_ocr()`, `sec.purge_expired()` | itdam_worker | 알림 · 정리 배치 |

로그아웃은 API가 직접 `account.auth_sessions`의 `revoked_at`, `revoke_reason`을 고치고 자기 `push_tokens` 행을 지웁니다(권한 있음). 나머지 엔드포인트는 itdam_api로 표를 직접 읽고 씁니다. 요청마다 트랜잭션 첫 문장에서 `set_config('app.user_id', …, true)`, `set_config('app.session_id', …, true)`를 넣어야 행이 보입니다.

## 점검 결과

로컬 PostgreSQL **16.15**에 4개 파일을 순서대로 실행해 모두 성공했고, `check/check_smoke.sql` · `check/check_card_states.sql`(psql용)로 아래를 확인했습니다.

- 로그인 · 재로그인(RELOGIN) · 토큰 교체(ROTATED → GRACE → REUSED → INVALID)
- RLS: 다른 사용자 행 0건, 남의 user_id로 INSERT 거부, 컨텍스트 없으면 0건, 남의 묶음에 약 붙이기는 복합 FK가 거부, API는 리프레시 해시를 못 읽고 users를 못 지움
- 웹 레포트: 명세 예시와 같은 모양, 끈 항목은 키 없음, 먹는 약 state 4단계(ENTERED / 끝남 NONE / 지움+YES NOT_ENTERED / NO NONE), 동의 철회 · 없는 토큰 NULL, itdam_web은 표를 직접 못 읽음
- 배치: 복약 · 진료 알림 대상, 중복 기록 방지, 정리(사진 키가 삭제 대기열로)
- 탈퇴: 사용자 삭제, 카카오 연결 끊기 작업 생성, 사진 키 대기열
- 권한 변경 기록(이벤트 트리거) 46건

**Supabase에서만 확인할 수 있는 것**: 11-3 이벤트 트리거(supautils), 11-4 마지막 권한 검사가 Supabase 기본 권한과 부딪히지 않는지, 풀러로 `itdam_api.<ref>` 로그인.

## 남은 일

- ref.consent_documents에 실제 동의 문서(제목 · 주소 · 버전) 넣기
- 약 이름 검색 캐시: 명세는 메모리 · Redis라 DB 표가 없음. Vercel은 요청 사이 메모리가 남지 않으므로 필요하면 표를 추가
