# 잇담 MVP DB 명세서 초안 (v0.3.1, 화면정의서 최종 + OCR 결과 형식 10/24 + 12/15 앱 요청 반영)

- 근거: Figma '화면정의서 - 최종' 섹션(12/12 변경 포함), 12/10 명세 리뷰 16건(A1~A6 · M1~M5 · R1~R5), OCR 결과 형식(01_ocr_schema.json, 10/24 회의 최종 수정본), MVP PRD R06, 01 문서(수정 제안)
- v0.3에서 달라진 곳은 **[v0.3.1]**, v0.2에서 달라진 곳은 **[v0.3]**, v0.1에서 달라진 곳은 **[v0.2]**로 표시했습니다. 전체 목록은 03_API_명세서_요약.md "v0.3.1 변경 내역" · "v0.3 변경 내역" · "v0.2 변경 내역"에 있습니다.
- 가정: **PostgreSQL 16**, 백엔드 FastAPI(11월 복약 API 대화 기준). DB 종류가 다르면 타입만 바꾸면 됩니다.
- 표기: 🔸 = 화면정의서에서 아직 "결정 필요"인 값을 제안값으로 넣은 곳. 결정이 바뀌면 그 칸만 고칩니다.
- 공통 컬럼: 모든 테이블 PK는 `BIGINT GENERATED ALWAYS AS IDENTITY`(외부 노출 ID는 그대로 사용). 시각은 `TIMESTAMPTZ`(UTC 저장), 날짜는 `DATE`(KST 기준 날짜).
- **[v0.2] R1 "오늘" = KST**: DB 세션 시간대는 UTC로 두고, "오늘"이 필요한 모든 곳은 `(now() AT TIME ZONE 'Asia/Seoul')::date`로 계산합니다. `CURRENT_DATE`는 세션 시간대를 따르므로 쓰지 않습니다(UTC면 0~9시 KST에 하루 전 날짜가 됨).
- 삭제: 사용자가 지우는 기록은 하드 삭제를 기본으로 합니다(건강정보라 남길 이유가 적음). **[v0.2] R3 예외**: 진단(`user_diagnoses.deleted_at`)은 같은 병을 다시 고를 때 id를 되살리려고, 약 묶음 · 약(`deleted_on` · `removed_on`)은 지난 날짜 표시와 체크 기록을 지키려고 소프트 삭제합니다. 탈퇴하면 모두 하드 삭제됩니다.
- 로그 금지(공통 규칙): 약 이름 · 묶음 이름 · 질환 · 메모 · 질문 · 수치 · 열람 토큰 · OCR 원문 · 약 이름 검색어는 애플리케이션 로그, 에러 리포트에 남기지 않습니다. DB 감사 로그도 이 컬럼 값은 빼고 남깁니다.

## 0. ERD 요약

```
users ─┬─ auth_identities          (로그인 수단: Google / 카카오)
       ├─ auth_sessions            (기기별 세션 · 리프레시 토큰)
       ├─ user_profiles 1:1        (이름 · 생년월일 · 성별 · 혈액형)
       ├─ user_consents            (약관 · 개인정보 · 건강정보 · 의료진 열람)
       ├─ intake_answers           (문진 질문별 답: 6개 질문)
       ├─ user_diagnoses ── disease_master
       ├─ drug_reactions
       ├─ surgeries / admissions / implants
       ├─ med_bundles ─── medications ─┬─ medication_schedules (적용 기간별 먹는 일정)
       │                                └─ dose_checks
       ├─ ocr_jobs                 (약봉투 사진 글자 읽기)
       ├─ appointments ─┬─ appointment_memos 1:1
       │                ├─ vital_measurements
       │                └─ visit_summaries 1:1
       ├─ share_settings 1:1 / share_links
       ├─ notification_settings 1:1 / notifications / push_tokens(기기별)
consent_documents        (동의 문서 버전 · 사용자와 무관)
social_unlink_jobs       (탈퇴 뒤 카카오 연결 끊기 재시도 · 사용자 행과 무관)
```

## 1. 공통 열거형 (ENUM)

PostgreSQL `CREATE TYPE ... AS ENUM` 대신 `VARCHAR + CHECK`를 씁니다. 값이 아직 자주 바뀌는 단계라 마이그레이션이 쉽습니다.

| 이름 | 값 | 화면 표시 | 쓰는 곳 |
|---|---|---|---|
| `auth_provider` | `GOOGLE`, `KAKAO` | Google / 카카오 | 01-01 |
| `signup_step` | `CONSENT`, `PROFILE`, `DONE` | 동의 전 / 기본 정보 전 / 가입 완료 | 01-01 |
| `sex` | `M`, `F` | 남 / 여 | 01-03 |
| `blood_abo` 🔸 | `A`, `B`, `AB`, `O`, `UNKNOWN` | A / B / AB / O / 모름 | 01-03, 06-02 |
| `blood_rh` 🔸 | `POS`, `NEG`, `UNKNOWN` | RH+ / RH- / 모름 | 01-03, 06-02 |
| `consent_type` | `AGE_OVER_14`, `TERMS`, `PRIVACY`, `HEALTH_DATA`, `DOCTOR_VIEW` | 만 14세 이상 [v0.2] / 이용약관 / 개인정보 / 건강정보 / 의료진 열람 | 01-02, 05-03 |
| `intake_question` | `DIAGNOSIS`, `DRUG_REACTION`, `SURGERY`, `ADMISSION`, `IMPLANT`, `CURRENT_MEDS` | 01-05 / 01-07 / 01-08 / 01-09 / 01-10 / 01-12 | 01-04 |
| `intake_answer` | `YES`, `NO`, `DONT_KNOW`, `SKIPPED` | 있어요 / 없어요 / 잘 몰라요 / 건너뜀 (행 없음 = 미응답) | 01-05~01-12 |
| `period_type` 🔸 | `YEAR`, `WITHIN_5Y`, `Y5_TO_10`, `OVER_10Y`, `UNKNOWN` | 2024년 / 최근 5년 안 / 5~10년 전 / 10년 지남 / 시기 모름 | 01-06, 01-08~01-11 |
| `treatment_status` | `TREATING`, `NOT_TREATING`, `UNKNOWN` | 치료 중 / 치료 안 함 / 잘 모르겠어요 | 01-06 |
| `dose_slot` | `MORNING`, `LUNCH`, `DINNER`, `BEDTIME`, `PRN` | 아침 / 점심 / 저녁 / 취침 전 / 필요할 때 | 02-01, 04-01, 04-06 |
| `ocr_status` | `PENDING`, `DONE`, `FAILED` | 읽는 중 / 완료 / 실패 | 04-04 |
| `ocr_error` [v0.2] | `UNREADABLE`, `NOT_ENVELOPE`, `TIMEOUT`, `ENGINE_ERROR` | 모두 "글자를 읽지 못했어요" | 04-04 |
| `med_storage` [v0.3] | `ROOM_TEMP`, `ROOM_TEMP_LIGHT_PROTECTED` | 실온보관 / 차광실온보관 (주의사항 칩) | 04-06 |
| `disease_choice` [v0.3] | `HTN`, `DM`, `OTHER` | 고혈압 / 당뇨병 / 그 밖의 진료 (NULL = 안 고름) | 03-02 |
| `meal_relation` | `BEFORE`, `AFTER`, `WITH`, `ANY` | 식전 / 식후 / 식중 / 식사무관 | 04-06 |
| `bundle_source` | `PHOTO`, `MANUAL` | 약봉투 사진 / 직접 입력 | 04-04 |
| `appt_kind` | `VISIT`, `TEST` | 진료 / 검사 | 03-02 |
| `measurement_type` | `BP`, `GLUCOSE` | 혈압 / 혈당 | 03-02, 03-07, 03-08 |
| `glucose_context` | `FASTING`, `POSTPRANDIAL` | 공복 / 식후 | 03-08 |
| `med_change` | `CHANGED`, `SAME`, `UNKNOWN` | 바뀌었어요 / 그대로예요 / 모르겠어요 | 03-09 |
| `next_appt_known` | `KNOWN`, `UNKNOWN` | 날짜를 알아요 / 아직 몰라요 | 03-09 |
| `notification_type` | `APPOINTMENT`, `MEDICATION`, `MEDICATION_NO_CHECK` | 진료 / 복약 / 복약 체크 없음([v0.3] 06-04 최종에서 MVP 제외. 값만 남겨 둠) | 06-04 |

진료 상태(`BEFORE_MEMO / MEMO_WRITTEN / TODAY / STARTED / SUMMARIZED / PAST_NO_SUMMARY`[v0.2])와 문진 항목 상태(`ANSWERED / SKIPPED / UNANSWERED`), 날짜별 복용 진행도(`due_count / checked_count`, [v0.2] `ALL/PARTIAL/NONE` 대신)는 **저장하지 않고 조회할 때 계산**합니다. 저장하면 두 곳이 어긋날 수 있기 때문입니다.

## 2. 계정 · 인증

### users
| 컬럼 | 타입 | NULL | 기본값 | 설명 |
|---|---|---|---|---|
| id | BIGINT | N | identity | PK |
| signup_step | VARCHAR(10) | N | `'CONSENT'` | `signup_step`. 가입 중단 시 이어갈 단계(01-01) |
| created_at | TIMESTAMPTZ | N | now() | |
| updated_at | TIMESTAMPTZ | N | now() | |

탈퇴(06-02)는 `users` 행 삭제 → 모든 하위 테이블 `ON DELETE CASCADE`. 🔸보관 기간이 정해지면 `withdrawn_at` + 배치 삭제로 바꿉니다.

### auth_identities
| 컬럼 | 타입 | NULL | 설명 |
|---|---|---|---|
| id | BIGINT | N | PK |
| user_id | BIGINT | N | FK users |
| provider | VARCHAR(10) | N | `auth_provider` |
| provider_subject | VARCHAR(255) | N | Google `sub` / 카카오 회원번호 |
| created_at | TIMESTAMPTZ | N | |
- UNIQUE(provider, provider_subject). Google과 카카오 계정은 서로 잇지 않음(01-01) → 다른 user가 됨.
- 이메일 · 프로필 사진은 받지 않음(화면에서 쓰지 않음).

### auth_sessions [v0.2 A2 · A4]
| 컬럼 | 타입 | NULL | 설명 |
|---|---|---|---|
| id | BIGINT | N | PK. 액세스 토큰 `sid` 클레임 |
| user_id | BIGINT | N | FK |
| device_id | UUID | N | 앱이 만든 기기 id(A4) |
| refresh_token_hash | BYTEA | N | 지금 리프레시 토큰의 SHA-256. 원문 저장 안 함. UNIQUE |
| prev_refresh_token_hash | BYTEA | Y | 직전 리프레시 토큰 해시. 유예 시간 동안만 의미 있음 |
| rotated_at | TIMESTAMPTZ | Y | 마지막 교체 시각. 유예 = rotated_at + 🔸 30초 |
| grace_token_enc | BYTEA | Y | 유예 시간 동안 같은 새 리프레시 토큰을 다시 주려고 보관하는 암호문(AES-GCM, 서버 키). 30초 지나면 배치 · 다음 갱신 때 NULL |
| expires_at | TIMESTAMPTZ | N | 🔸 60일. 갱신할 때마다 연장 |
| revoked_at | TIMESTAMPTZ | Y | 로그아웃 · 재로그인 · 탈취 의심 · 탈퇴 |
| revoke_reason | VARCHAR(20) | Y | `LOGOUT` / `RELOGIN` / `REUSED` / `WITHDRAW` |
| created_at | TIMESTAMPTZ | N | |
- 갱신 처리(A2): ① `refresh_token_hash`가 맞으면 새 토큰 발급, `prev_*` ← 현재 값, `rotated_at`=now, `grace_token_enc`=새 토큰 암호문. ② `prev_refresh_token_hash`가 맞고 유예 안이면 `grace_token_enc`를 풀어 같은 리프레시 토큰을 다시 주고 액세스 토큰만 새로 서명. ③ `prev_refresh_token_hash`가 맞는데 유예가 지났으면 `revoked_at`, `revoke_reason='REUSED'` → 401 `REFRESH_TOKEN_REUSED`. 행은 `SELECT ... FOR UPDATE`로 잠가 동시 갱신을 한 줄로 세웁니다.
- 같은 `device_id`로 다시 로그인하면 그 기기의 이전 세션은 `RELOGIN`으로 폐기(사용자가 달라도).
- INDEX(device_id) WHERE revoked_at IS NULL.

### user_profiles (01-03, 06-02)
| 컬럼 | 타입 | NULL | 설명 |
|---|---|---|---|
| user_id | BIGINT | N | PK, FK users |
| name | VARCHAR(50) | N | 🔸 화면 최대 20자, DB는 여유 |
| birth_date | DATE | N | CHECK(birth_date <= CURRENT_DATE) |
| sex | CHAR(1) | N | `sex` |
| blood_abo | VARCHAR(7) | Y | 🔸 선택. NULL = 입력 안 함 |
| blood_rh | VARCHAR(7) | Y | 🔸 선택 |
| updated_at | TIMESTAMPTZ | N | 건강 카드 "마지막 수정일" 계산에 포함 |

### user_consents (01-02, 05-03, 06-01)
| 컬럼 | 타입 | NULL | 설명 |
|---|---|---|---|
| id | BIGINT | N | PK |
| user_id | BIGINT | N | FK |
| consent_type | VARCHAR(20) | N | `consent_type` |
| doc_version | VARCHAR(20) | N | 동의한 문서 버전(예: `2026-12-01`) |
| agreed_at | TIMESTAMPTZ | N | |
| withdrawn_at | TIMESTAMPTZ | Y | 철회 시각 |
- 철회 후 다시 동의하면 새 행. "현재 동의" = withdrawn_at IS NULL인 최신 행.
- [v0.2] 가입 동의는 `AGE_OVER_14`(01-02 "만 14세 이상입니다 (필수)") 포함 4개. `AGE_OVER_14`는 문서가 없어 `doc_version='n/a'`.
- INDEX(user_id, consent_type, agreed_at DESC).
- `DOCTOR_VIEW` 철회 시 같은 트랜잭션에서 `share_links.revoked_at` 일괄 설정(05-03).

### consent_documents [v0.2] — 동의 문서 버전 (`GET /consent-docs`)
| 컬럼 | 타입 | NULL | 설명 |
|---|---|---|---|
| consent_type | VARCHAR(20) | N | PK(consent_type, version) |
| version | VARCHAR(20) | N | 예: `2026-12-01` |
| title | VARCHAR(100) | N | |
| url | VARCHAR(255) | Y | 본문 웹 주소 |
| required | BOOLEAN | N | 가입 필수 |
| effective_at | TIMESTAMPTZ | N | 이 시각부터 현재 버전 |
- 현재 버전 = 타입별 `effective_at ≤ now()`인 최신 행. 문서가 바뀌면 행 추가(지난 동의의 버전 기록을 지키려고 고치지 않음).

## 3. 문진 (01-04 ~ 01-13, 05-01 편집)

### intake_answers — 질문별 답
| 컬럼 | 타입 | NULL | 설명 |
|---|---|---|---|
| user_id | BIGINT | N | PK(user_id, question) |
| question | VARCHAR(20) | N | `intake_question` |
| answer | VARCHAR(10) | N | `intake_answer`. `DONT_KNOW`는 CURRENT_MEDS만 허용(CHECK) |
| answered_at | TIMESTAMPTZ | N | |
- 행이 없으면 "미응답".
- 체크리스트 4개 항목 상태(계산): DIAGNOSIS · DRUG_REACTION · CURRENT_MEDS는 해당 행 하나로, "수술·입원 경험"은 SURGERY · ADMISSION · IMPLANT 세 행으로 판단. **[v0.2 R4]** 세 행 중 없는 것이 있으면 미응답, 셋 다 `SKIPPED`면 건너뜀, 그 외 작성 완료.
- **[v0.2 R4] 건너뛰기**: 01-08에서 건너뛰면 SURGERY 행을 SKIPPED로, ADMISSION · IMPLANT는 **행이 없을 때만** SKIPPED로 넣습니다(`INSERT ... ON CONFLICT DO NOTHING`). 01-09는 ADMISSION과 없는 IMPLANT만. 어느 경우든 기존 행 · 하위 기록을 지우지 않고, 답이 YES인 행은 SKIPPED로 바꾸지 않습니다. 이 규칙은 다른 문진 질문에도 같습니다.
- [v0.2] 약 묶음을 등록하면 CURRENT_MEDS 행이 없거나 SKIPPED일 때 YES로 바꿉니다. **[v0.3.1]** NO · DONT_KNOW일 때도 YES로 바꿉니다(YES가 아니면 모두 YES).
- **[v0.3.1] 건강 카드 · 웹 레포트의 먹는 약 상태**(조회 때 계산, 저장 안 함): ① 지금 먹는 약(지우지 않은 묶음에서 끝나는 날 ≥ 오늘 KST, 계속, 필요할 때) 있음 → ENTERED ② 지우지 않은 묶음이 있고 약이 모두 끝남 → NONE ③ CURRENT_MEDS = NO → NONE ④ 그 밖 → NOT_ENTERED.
- **[v0.3] 01-12 삭제 확인**: 살아 있는 묶음이 있는데 CURRENT_MEDS를 NO · DONT_KNOW로 바꾸려면 앱이 `delete_registered_bundles=true`를 보내야 합니다. 그때 한 트랜잭션에서 그 사용자의 살아 있는 묶음 전부 `deleted_on = 오늘(KST)` + 답 UPSERT. 플래그가 없으면 409 `BUNDLES_EXIST`.
- "4개 항목 중 n개 입력 완료"(01-13, 05-01)는 🔸 작성 완료 + 건너뜀을 셈(결정 필요).

### disease_master — 01-05 병명 칩
| 컬럼 | 타입 | NULL | 설명 |
|---|---|---|---|
| code | VARCHAR(20) | N | PK. `HTN`, `DM`, `DYSLIPIDEMIA`, `HF`, `MI`, `ARRHYTHMIA`, `ASTHMA`, `COPD`, `PNEUMONIA`, `CKD`, `STROKE` |
| name_ko | VARCHAR(50) | N | 고혈압, 당뇨병, … |
| measurement_type | VARCHAR(10) | Y | HTN=`BP`, DM=`GLUCOSE`, 나머지 NULL (03-02 수치 칸 결정) |
| sort_order | SMALLINT | N | |
- 시드 데이터. 앱은 `GET /diseases`로 받아 칩을 그림(문구를 앱에 박지 않음).

### user_diagnoses — 01-05 선택 + 01-06 병별 기록
| 컬럼 | 타입 | NULL | 설명 |
|---|---|---|---|
| id | BIGINT | N | PK |
| user_id | BIGINT | N | FK |
| disease_code | VARCHAR(20) | Y | FK disease_master. 직접 입력이면 NULL |
| custom_name | VARCHAR(50) | Y | 직접 입력 병명. CHECK(disease_code IS NOT NULL OR custom_name IS NOT NULL) |
| period_type | VARCHAR(10) | Y | 진단 시기 `period_type` |
| period_year | SMALLINT | Y | period_type=`YEAR`일 때만. CHECK(태어난 해 ≤ 값 ≤ 올해는 앱 검증) |
| hospital_name | VARCHAR(100) | Y | |
| hospital_unknown | BOOLEAN | N | 기본 false. "병원을 몰라요" |
| treatment_status | VARCHAR(15) | Y | `treatment_status` |
| created_at / updated_at | TIMESTAMPTZ | N | |
| deleted_at | TIMESTAMPTZ | Y | [v0.2 R3] 숨김. 목록에서 빠지거나 답을 NO로 바꾸면 설정 |
- UNIQUE(user_id, disease_code) WHERE disease_code IS NOT NULL — 숨긴 행 포함. 같은 병을 다시 고르면 새 행을 만들지 않고 그 행을 되살립니다(`deleted_at=NULL`). 직접 입력 병은 같은 이름(공백 제거 후 비교)이면 되살림.
- 01-06 카드의 "입력 완료 / 작성 중"은 계산(period · 병원(또는 `hospital_unknown`) · 치료 여부 셋 다 있으면 입력 완료).
- [v0.2 R5] PUT에서 기존 항목의 **보내지 않은 칸은 UPDATE 대상에서 뺍니다**(null을 보낸 칸만 NULL로). `hospital_unknown=true`면 `hospital_name`은 NULL.

### drug_reactions — 01-07
| 컬럼 | 타입 | NULL | 설명 |
|---|---|---|---|
| id | BIGINT | N | PK |
| user_id | BIGINT | N | FK |
| drug_name | VARCHAR(100) | Y | 비워 둘 수 있음 |
| symptom | VARCHAR(500) | N | 적은 문장 그대로 |
| created_at / updated_at | TIMESTAMPTZ | N | |

### surgeries — 01-08 / admissions — 01-09 / implants — 01-10
| 테이블 | 컬럼 |
|---|---|
| surgeries | id, user_id, **name** VARCHAR(100) NOT NULL, period_type, period_year, created_at, updated_at |
| admissions | id, user_id, **reason** VARCHAR(200) NOT NULL, period_type, period_year, hospital_name VARCHAR(100) NULL, created_at, updated_at |
| implants | id, user_id, **device_type** VARCHAR(50) NOT NULL(칩 값 "스텐트 / 심박동기 / 인공관절 / 인공판막" 또는 직접 입력), period_type, period_year, note VARCHAR(200) NULL, created_at, updated_at |

- 01-07~01-10은 "고친 내용과 삭제는 [다음으로]를 누를 때 함께 저장" → API는 항목 단위 전체 교체(PUT). **[v0.2 R3]** 서버는 지우고 다시 넣지 않고 **id 기준으로 차이만** 반영합니다(INSERT 새 항목 / UPDATE id 있는 항목 / DELETE 목록에 없는 항목). R5(생략한 칸 유지)도 같습니다.
- 답을 `NO`로 바꾸면 그 질문의 하위 기록 삭제. **[v0.2 R4]** `SKIPPED`는 하위 기록을 지우지 않습니다.

## 4. 약 · 복약

### med_bundles — 약봉투(묶음) (04-04, 04-05, 04-02)
| 컬럼 | 타입 | NULL | 설명 |
|---|---|---|---|
| id | BIGINT | N | PK |
| user_id | BIGINT | N | FK |
| name | VARCHAR(30) | N | 🔸 묶음 이름 최대 길이. 사용자가 적은 말 그대로 |
| start_date | DATE | N | 먹기 시작한 날. [v0.3] 기본값: 촬영했으면 조제일, 못 읽었으면 촬영한 날(`ocr_jobs.captured_on`), 직접 입력이면 오늘(KST). 수정은 정정으로 보고 지난 날짜에도 반영 |
| notify | BOOLEAN | N | 묶음별 복약 알림. PRN만 있는 묶음은 false 고정 |
| source | VARCHAR(10) | N | `bundle_source`. 등록 뒤 바뀌지 않음(M5) |
| ocr_job_id | BIGINT | Y | FK ocr_jobs ON DELETE SET NULL |
| dispensing_date | DATE | Y | [v0.2 OCR] 조제일(OCR dispensing_date) |
| hospital_name | VARCHAR(100) | Y | [v0.2 OCR] 처방 병원. 화면 표시 🔸 미정 |
| pharmacy_name | VARCHAR(100) | Y | [v0.2 OCR] 약국 |
| created_at / updated_at | TIMESTAMPTZ | N | |
| deleted_on | DATE | Y | [v0.2 R3] 삭제한 날(KST). 이 날부터 안 보이고, 그 전 날짜에는 그대로 보임 |
- INDEX(user_id) WHERE deleted_on IS NULL.
- [v0.3] 01-12에서 약을 등록한 뒤 "없어요" · "잘 몰라요"로 바꾸면 삭제 확인 팝업 → [삭제]면 묶음을 지웁니다(3절 intake_answers).
- [v0.3] `prescription_date` 삭제: 10/24 OCR 결과 형식에 처방일 · 환자 이름이 없습니다. 환자 이름 비교(`patient_name_match`)도 없앴습니다.

### medications — 묶음 안의 약 (04-05, 04-06)
약의 **정체와 표시용 값**만 둡니다. 먹는 일정은 `medication_schedules`에 기간별로 둡니다([v0.2 R3]).

| 컬럼 | 타입 | NULL | 설명 |
|---|---|---|---|
| id | BIGINT | N | PK. 수정해도 유지(R3) |
| bundle_id | BIGINT | N | FK med_bundles ON DELETE CASCADE |
| user_id | BIGINT | N | 조회 · 권한 확인용 비정규화 |
| name | VARCHAR(100) | N | 약 이름. 정정은 지난 날짜에도 반영 |
| dose_text | VARCHAR(30) | N | 한 번에 먹는 양 "1알" (글자 그대로) |
| meal_relation | VARCHAR(10) | Y | `meal_relation` |
| caution | VARCHAR(300) | Y | 주의사항 글자. 적은 문장 그대로([v0.3] 기본값 = OCR precautions[]를 줄바꿈으로 합친 것) |
| storage | VARCHAR(30) | Y | [v0.3] `med_storage`. 주의사항 칩(04-06). OCR 주의사항에 보관 문구가 있으면 기본값 |
| mfds_item_seq | VARCHAR(20) | Y | [v0.3] 04-06 약 이름 검색에서 고른 식약처 품목일련번호(🔸 칸 이름 확인 필요). 적은 그대로 저장하면 NULL |
| image_url | VARCHAR(500) | Y | [v0.3] 고른 후보의 낱알 이미지 주소(04-02 · 04-05 · 04-06 이름 왼쪽). 없으면 기본 아이콘. [v0.3.1] 항상 https: 식약처 주소가 http면 서버가 이미지를 받아 잇담 저장소에 두고 그 https 주소를 저장 |
| ingredient_name | VARCHAR(300) | Y | [v0.3 OCR] 성분명(ingredient_name). 보관만 |
| strength | VARCHAR(50) | Y | [v0.2 OCR] 함량(strength) |
| instruction_raw | VARCHAR(500) | Y | [v0.3 OCR] 복용 시점 문장 원문(administration_timing, 예 "저녁식사와 함께"). 04-05 원문 병기 · 정규화 재검토용 |
| dose_columns_raw | JSONB | Y | [v0.3 OCR] 약봉투 표 숫자 원문 `{투약량, 횟수, 일수}`(문자열). 보관만 |
| ocr_index | SMALLINT | Y | [v0.2 OCR] 등록에 쓴 OCR 결과 안 순서 |
| sort_order | SMALLINT | N | |
| removed_on | DATE | Y | [v0.2 R3] 묶음 수정에서 뺀 날(KST). 이 날부터 안 보임 |
| created_at / updated_at | TIMESTAMPTZ | N | |
- [v0.3] 약 그림 출처: 식약처 '의약품 낱알식별 정보' 공개 API(04-02 · 04-06 최종). 이름 · 이미지 외 값(분류 · 효능)은 저장하지 않습니다.
- [v0.3] v0.2의 `route` · `prn_condition` · `prn_interval` · `prn_daily_max` · `effect` · `total_quantity`는 10/24 OCR 결과 형식에 없어 뺐습니다. 필요할 때 조건 같은 말은 `instruction_raw`에 원문으로 남습니다.
- [v0.3] 끝난 약(04-02 "끝난 약")은 따로 저장하지 않고 조회 때 `끝나는 날 < 오늘(KST)`로 계산합니다.
- OCR 칸은 앱이 보낸 값이 이기고, 앱이 안 보낸 칸만 `ocr_index`로 OCR 결과에서 채운 뒤 OCR 결과는 지웁니다.

### medication_schedules [v0.2 R3] — 먹는 일정(적용 기간별)
v0.1의 `medication_slots` 테이블과 `medications.daily_times · duration_days · continuous · end_date · is_prn`을 옮겼습니다.

| 컬럼 | 타입 | NULL | 설명 |
|---|---|---|---|
| id | BIGINT | N | PK |
| medication_id | BIGINT | N | FK medications ON DELETE CASCADE |
| valid_from | DATE | N | 이 일정이 적용되는 첫날. 첫 일정은 `0001-01-01`(묶음 start_date부터 적용) |
| valid_to | DATE | Y | 마지막 날. NULL = 지금 일정 |
| slots | VARCHAR(10)[] | N | `dose_slot` 배열. PRN은 혼자만(04-06 최종) |
| duration_days | SMALLINT | Y | 투약일수. continuous=true면 NULL. [v0.3] PRN이면 NULL(서버가 continuous=true로 저장) |
| continuous | BOOLEAN | N | "계속 먹어요" |
| is_prn | BOOLEAN | N | 생성 컬럼: `'PRN' = ANY(slots)` |
| daily_times | SMALLINT | Y | 생성 컬럼: PRN이면 NULL, 아니면 시간대 수(04-06에 횟수 칸이 없음) |
| created_at | TIMESTAMPTZ | N | |
- UNIQUE(medication_id, valid_from). 한 약의 기간은 겹치지 않게 서버가 관리.
- **일정을 바꿀 때**(오늘 = KST D): 지금 일정의 `valid_from = D`면 그 행을 고침. 아니면 `valid_to = D-1`로 닫고 `valid_from = D`인 새 행. 일정 칸이 그대로면 아무것도 안 함.
- 끝나는 날 = 묶음 `start_date + duration_days - 1`(계속 먹으면 없음). 조회 때 계산합니다(start_date 정정이 바로 반영되게).
- **그 날짜에 먹는 칸**(d): `schedules.valid_from ≤ d ≤ COALESCE(valid_to, ∞)` AND `bundle.start_date ≤ d` AND (continuous OR d ≤ 끝나는 날) AND (`bundle.deleted_on` IS NULL OR d < deleted_on) AND (`med.removed_on` IS NULL OR d < removed_on). 칸 = 그 일정의 slots 중 PRN 아닌 것.

### dose_checks — 복약 체크 (02-01, 02-03, 04-01)
| 컬럼 | 타입 | NULL | 설명 |
|---|---|---|---|
| id | BIGINT | N | PK |
| user_id | BIGINT | N | FK |
| medication_id | BIGINT | N | FK medications |
| dose_date | DATE | N | 화면에서 보고 있던 날짜(KST) |
| slot | VARCHAR(10) | N | `dose_slot`. 필요할 때 먹는 약은 `PRN` |
| quantity | SMALLINT | Y | 🔸 PRN 개수 확장용. MVP는 NULL(=1회분) |
| checked_at | TIMESTAMPTZ | N | 서버 시각. 화면에 보여주지 않음 |
- UNIQUE(medication_id, dose_date, slot) → 체크는 "있으면 체크됨". 체크 해제는 행 삭제. 멱등.
- INDEX(user_id, dose_date).
- **[v0.2 R2] 날짜별 진행도**(계산): `due_count` = 그 날짜에 먹는 칸 수(약 × 시간대, PRN 제외), `checked_count` = 그 칸 중 dose_checks 행이 있는 수. 먹는 칸이 아닌 체크는 세지 않음.
- **[v0.2 M4]** PRN 체크는 팝업 답을 약 id 목록(`prn_medication_ids`)으로 받아 약마다 `slot='PRN'` 행을 넣거나 지웁니다.
- 앞날짜 체크 금지: `dose_date <= (now() AT TIME ZONE 'Asia/Seoul')::date`([v0.2 R1]). 🔸 지난 날짜 수정은 허용.

### ocr_jobs — 약봉투 사진 글자 읽기 (04-04, 04-05) · 서버에서 실행
| 컬럼 | 타입 | NULL | 설명 |
|---|---|---|---|
| id | BIGINT | N | PK |
| user_id | BIGINT | N | FK |
| status | VARCHAR(10) | N | `ocr_status` |
| image_object_key | VARCHAR(255) | Y | 오브젝트 스토리지 키. 지운 뒤 NULL |
| result | JSONB | Y | [v0.3] OcrJob 응답의 `envelope` · `medications`(10/24 OCR 결과 + 복용 시점 문장 정규화 결과 `timing_parse` + 칸별 `needs_check`). 지운 뒤 NULL |
| captured_on | DATE | N | [v0.3] 촬영한 날(앱이 보낸 값, 없으면 받은 날 KST). 조제일을 못 읽었을 때 먹기 시작한 날 기본값 |
| normalizer_version | VARCHAR(20) | Y | [v0.3] 복용 시점 문장을 나눈 규칙 묶음 버전(예 `timing-1`) |
| error_code | VARCHAR(20) | Y | `ocr_error` |
| created_at | TIMESTAMPTZ | N | |
| finished_at | TIMESTAMPTZ | Y | [v0.2] DONE · FAILED 시각 |
| expires_at | TIMESTAMPTZ | N | 사진 · 결과 삭제 예정 시각(🔸 created_at + 24시간) |
| purged_at | TIMESTAMPTZ | Y | [v0.2] 사진 · 결과를 지운 시각(등록 · `DELETE` · 만료) |
- [v0.2] 🔸 60초 안에 끝나지 않으면 `FAILED`/`TIMEOUT`.
- [v0.3] 복용 시점 문장 정규화 규칙은 03_openapi.yaml 공통 규칙 "복용 시점 문장 → 시간대 · 용법"에 있습니다. 서버 로그에는 규칙별로 맞은 횟수만 남기고 문장은 남기지 않습니다.
- `med_bundles.source='PHOTO'` 등록 시 같은 트랜잭션에서 `purged_at` 설정, 사진 삭제는 커밋 뒤 비동기(실패하면 정리 배치가 다시 지움).

## 5. 진료 (03-01 ~ 03-10)

### appointments
| 컬럼 | 타입 | NULL | 설명 |
|---|---|---|---|
| id | BIGINT | N | PK |
| user_id | BIGINT | N | FK |
| kind | VARCHAR(5) | N | `appt_kind` |
| hospital_text | VARCHAR(100) | N | 병원 또는 진료과(🔸 목록 · 직접 입력 방식 결정 전이라 글자) |
| appt_date | DATE | N | 생성 · 수정 시 오늘 이후만(03-02) |
| appt_time | TIME | Y | 선택 |
| disease_choice | VARCHAR(10) | Y | [v0.3] `disease_choice`. 03-02 최종의 고정 선택지 고혈압 / 당뇨병 / 그 밖의 진료. NULL = 안 고름. v0.2의 `diagnosis_id`(FK user_diagnoses)를 대신함 |
| custom_disease_name | VARCHAR(50) | Y | [v0.2 A6] 그 밖의 진료일 때 직접 적은 병명(🔸 50자). [v0.3] CHECK(custom_disease_name IS NULL OR disease_choice = 'OTHER'). 수치 칸 · 카드 · 알림에 쓰지 않음 |
| measurement_type | VARCHAR(10) | Y | [v0.3] 생성 · 병 변경 시 서버가 정함: HTN → BP, DM → GLUCOSE, OTHER · NULL → NULL |
| prep_note | VARCHAR(1000) | Y | 준비할 것. [v0.2] 03-09 검사 · 준비사항(1000자)이 복사되므로 500 → 1000 |
| started_at | TIMESTAMPTZ | Y | [진료 시작] · [맞아요] 누른 시각 |
| created_at / updated_at | TIMESTAMPTZ | N | |
- INDEX(user_id, appt_date).
- 진료 상태(계산, 오늘 = KST): summary 있음 → `SUMMARIZED`; appt_date < 오늘 → `PAST_NO_SUMMARY`[v0.2]; started_at 있음 → `STARTED`; appt_date = 오늘 → `TODAY`; memo 있음 → `MEMO_WRITTEN`; 그 외 `BEFORE_MEMO`.
- 다가오는 진료 = appt_date > 오늘 OR (appt_date = 오늘 AND summary 없음), 지난 진료 = appt_date < 오늘 OR summary 있음.
- 일정 삭제(03-02) · 기록 삭제(03-09)는 하드 삭제 → memo · vitals · summary CASCADE. [v0.2] 약 묶음은 진료와 연결이 없으므로 "약 묶음은 남김" 문장은 뺐습니다.
- [v0.2] 병을 바꿔 `measurement_type`이 달라져도 저장된 다른 종류 수치(`vital_measurements`)는 🔸 지우지 않고 숨깁니다.

### appointment_memos — 커닝페이퍼 (03-05)
| 컬럼 | 타입 | NULL | 설명 |
|---|---|---|---|
| appointment_id | BIGINT | N | PK, FK ON DELETE CASCADE |
| questions | TEXT | Y | 여러 줄. 🔸 최대 1000자 |
| memo | TEXT | Y | 여러 줄. 🔸 최대 1000자 |
| updated_at | TIMESTAMPTZ | N | |

### vital_measurements — 03-07 혈압 / 03-08 혈당
| 컬럼 | 타입 | NULL | 설명 |
|---|---|---|---|
| id | BIGINT | N | PK |
| appointment_id | BIGINT | N | FK ON DELETE CASCADE |
| type | VARCHAR(10) | N | `measurement_type` |
| systolic | SMALLINT | Y | mmHg. type=BP면 필수 |
| diastolic | SMALLINT | Y | mmHg |
| glucose | SMALLINT | Y | mg/dL. type=GLUCOSE에서도 비워 둘 수 있음(03-08) |
| glucose_context | VARCHAR(15) | Y | `glucose_context` |
| measured_at | TIMESTAMPTZ | Y | 혈압은 필수(기본 지금), 혈당은 화면에 없음 |
| updated_at | TIMESTAMPTZ | N | |
- UNIQUE(appointment_id, type): 진료 단위로 하나(03-05 "진료 단위로 저장").
- 🔸 입력 범위: 앱 · 서버 모두 systolic 40~300, diastolic 20~200, glucose 10~1000으로 오타만 막음(높다 · 낮다 판단 아님).

### visit_summaries — 진료 요약 (03-09)
| 컬럼 | 타입 | NULL | 설명 |
|---|---|---|---|
| appointment_id | BIGINT | N | PK, FK ON DELETE CASCADE |
| heard_explanation | TEXT | Y | 들은 설명. 적은 문장 그대로 |
| med_change | VARCHAR(10) | Y | `med_change` |
| next_appt_known | VARCHAR(10) | Y | `next_appt_known` |
| next_appointment_id | BIGINT | Y | "날짜를 알아요"로 서버가 만든 일정. FK appointments ON DELETE SET NULL. [v0.2 M3] 앱이 보내지 않음 |
| todo_note | TEXT | Y | 검사 · 준비사항(1000자) |
| saved_at | TIMESTAMPTZ | N | 처음 저장 시각 |
| updated_at | TIMESTAMPTZ | N | |
- "중간에 나감 → 값이 남음"(03-05, 03-09)은 🔸 앱 로컬 임시 저장으로 처리 제안. 서버는 [저장] 때만 행을 만듭니다(행이 있어야 "진료 요약 있음").
- **[v0.2 M3] 요약 저장 트랜잭션**: ① 진료 행 `FOR UPDATE` ② 요약 UPSERT ③ KNOWN + 날짜 있음: `next_appointment_id`가 살아 있으면 그 진료의 날짜 · 시각 · prep_note 수정(시작 전일 때만), 없으면 이 진료의 hospital_text · disease_choice · custom_disease_name · measurement_type을 복사해 새 진료 INSERT(kind 🔸 VISIT, prep_note = todo_note) 후 연결 ④ 커밋. 다시 저장해도 ①의 잠금과 ③의 연결 확인으로 중복이 생기지 않습니다.

## 6. 건강 카드 공유 (05-01 ~ 05-03, 03-06)

### share_settings — 05-03
| 컬럼 | 타입 | NULL | 기본값 | 설명 |
|---|---|---|---|---|
| user_id | BIGINT | N | | PK |
| show_blood_type | BOOLEAN | N | 🔸 true | |
| show_medications | BOOLEAN | N | 🔸 true | |
| show_drug_reactions | BOOLEAN | N | 🔸 true | |
| show_diagnoses | BOOLEAN | N | 🔸 true | |
| show_history | BOOLEAN | N | 🔸 true | 수술 · 입원 · 몸속 기구 |
| updated_at | TIMESTAMPTZ | N | | |
- 열람 동의 자체는 `user_consents(DOCTOR_VIEW)`. QR 유효 시간은 서버 설정값(🔸 10분)이라 컬럼 없음.
- [v0.2] 05-01 건강 카드의 약 반응은 `drug_reactions.drug_name`만(이름 없는 행은 개수), 05-02 웹 레포트는 이름 + 증상.

### share_links — QR 열람 링크
| 컬럼 | 타입 | NULL | 설명 |
|---|---|---|---|
| id | BIGINT | N | PK |
| user_id | BIGINT | N | FK |
| token_hash | BYTEA | N | UNIQUE. 토큰 원문(32바이트 랜덤, base64url)은 응답으로 한 번만 내려주고 저장하지 않음 |
| issued_at | TIMESTAMPTZ | N | |
| expires_at | TIMESTAMPTZ | N | 열기 전: issued_at + 10분. 처음 열리면 opened_at + 30분으로 바뀜 |
| opened_at | TIMESTAMPTZ | Y | 웹 레포트를 처음 연 시각(11-9). NULL이면 아직 안 연 QR |
| revoked_at | TIMESTAMPTZ | Y | 동의 철회 시 모두, 새 링크 발급 시 아직 안 연 링크만 |
- INDEX(user_id) WHERE revoked_at IS NULL.
- 🔸 05-01은 화면에 들어올 때마다, 03-06은 시트가 열릴 때마다 새로 발급 → 아직 안 연 이전 링크는 revoke. 이미 연 레포트는 열람 시간이 끝날 때까지 유지.
- 만료된 행은 하루 1번 배치로 삭제.
- 웹 레포트 열람 로그는 남기지 않음(🔸 남기려면 토큰 없이 user_id · 시각만).

## 7. 알림 (06-03, 06-04)

### notification_settings
| 컬럼 | 타입 | NULL | 기본값 | 설명 |
|---|---|---|---|---|
| user_id | BIGINT | N | | PK |
| medication_enabled | BOOLEAN | N | 🔸 true | 끄면 묶음 notify와 상관없이 안 보냄 |
| appointment_enabled | BOOLEAN | N | 🔸 true | |
| updated_at | TIMESTAMPTZ | N | | |
- 시간대별 알림 시각(08:00 · 12:30 · 18:30 · 22:00)은 사용자가 못 바꾸므로 서버 설정값.

### push_tokens [v0.2 A4]
| 컬럼 | 타입 | NULL | 설명 |
|---|---|---|---|
| id | BIGINT | N | PK |
| device_id | UUID | N | 앱이 만든 기기 id. UNIQUE — 기기당 한 행 |
| user_id | BIGINT | N | FK. 지금 이 기기에 로그인한 사용자 |
| platform | VARCHAR(10) | N | `ANDROID` / `IOS` |
| token | TEXT | N | FCM 토큰. UNIQUE |
| updated_at | TIMESTAMPTZ | N | |
- `PUT /push-tokens`: 같은 token을 가진 다른 기기 행 삭제 → `INSERT ... ON CONFLICT (device_id) DO UPDATE SET user_id, platform, token`.
- 로그인: 이 `device_id` 행의 user_id가 다르면 삭제(앱이 곧 다시 등록). 로그아웃: (user_id, device_id) 행 삭제. 탈퇴: CASCADE.
- FCM이 `UNREGISTERED`를 돌려주면 그 행 삭제.

### notifications — 알림 내역 (🔸 서버 보관 30일)
| 컬럼 | 타입 | NULL | 설명 |
|---|---|---|---|
| id | BIGINT | N | PK |
| user_id | BIGINT | N | FK |
| type | VARCHAR(25) | N | `notification_type` |
| title | VARCHAR(100) | N | 목록 표시 문구. 묶음 · 병원 이름 포함 가능(앱 안 목록이라 허용) |
| body | VARCHAR(200) | N | |
| target_date | DATE | Y | 복약 알림을 눌렀을 때 홈에서 고를 날짜 |
| appointment_id | BIGINT | Y | FK ON DELETE SET NULL |
| sent_at | TIMESTAMPTZ | N | |
| read_at | TIMESTAMPTZ | Y | 🔸 읽음 표시 결정 전, 컬럼만 둠 |
- [v0.2 A3] 푸시(잠금화면)로 나가는 문구는 이 테이블의 title/body와 **별도로** 약 · 묶음 · 병 · 병원 이름과 수치를 뺀 고정 문구를 쓰고, `data`에는 `type` · `notification_id` · `target_date` · `slot` · `appointment_id`만 넣습니다. FCM 서버로 건강정보가 가지 않습니다.
- INDEX(user_id, sent_at DESC).

### social_unlink_jobs [v0.2 A5] — 탈퇴 뒤 카카오 연결 끊기 재시도
| 컬럼 | 타입 | NULL | 설명 |
|---|---|---|---|
| id | BIGINT | N | PK |
| provider | VARCHAR(10) | N | MVP는 `KAKAO`만 |
| provider_subject | VARCHAR(255) | N | 카카오 회원번호. 성공하면 행 삭제 |
| attempts | SMALLINT | N | |
| next_attempt_at | TIMESTAMPTZ | N | 🔸 1분 · 10분 · 1시간 · 6시간 · 24시간 |
| last_status | SMALLINT | Y | 마지막 HTTP 상태 |
| created_at | TIMESTAMPTZ | N | |
- 탈퇴 트랜잭션에서 users 삭제와 함께 이 행을 넣고, 커밋 뒤 바로 한 번 시도합니다. users와 FK가 없어 탈퇴 뒤에도 남습니다.
- 카카오 API: `POST https://kapi.kakao.com/v1/user/unlink`, 헤더 `Authorization: KakaoAK {서비스 앱 어드민 키}`, 본문 `target_id_type=user_id&target_id={회원번호}`. 성공 응답 `{"id": 회원번호}`.
- 🔸 5번 실패하면 멈추고 운영자 알림. 회원번호는 건강정보가 아니지만 30일 뒤 지웁니다.

## 8. DDL (PostgreSQL)

```sql
CREATE TABLE users (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  signup_step VARCHAR(10) NOT NULL DEFAULT 'CONSENT' CHECK (signup_step IN ('CONSENT','PROFILE','DONE')),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE auth_identities (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  provider VARCHAR(10) NOT NULL CHECK (provider IN ('GOOGLE','KAKAO')),
  provider_subject VARCHAR(255) NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (provider, provider_subject)
);

CREATE TABLE auth_sessions (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  device_id UUID NOT NULL,
  refresh_token_hash BYTEA NOT NULL UNIQUE,
  prev_refresh_token_hash BYTEA,
  rotated_at TIMESTAMPTZ,
  grace_token_enc BYTEA,
  expires_at TIMESTAMPTZ NOT NULL,
  revoked_at TIMESTAMPTZ,
  revoke_reason VARCHAR(20) CHECK (revoke_reason IN ('LOGOUT','RELOGIN','REUSED','WITHDRAW')),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_sessions_device ON auth_sessions (device_id) WHERE revoked_at IS NULL;
CREATE INDEX ix_sessions_prev ON auth_sessions (prev_refresh_token_hash) WHERE prev_refresh_token_hash IS NOT NULL;

CREATE TABLE user_profiles (
  user_id BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  name VARCHAR(50) NOT NULL,
  birth_date DATE NOT NULL,
  sex CHAR(1) NOT NULL CHECK (sex IN ('M','F')),
  blood_abo VARCHAR(7) CHECK (blood_abo IN ('A','B','AB','O','UNKNOWN')),
  blood_rh VARCHAR(7) CHECK (blood_rh IN ('POS','NEG','UNKNOWN')),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE user_consents (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  consent_type VARCHAR(20) NOT NULL CHECK (consent_type IN ('AGE_OVER_14','TERMS','PRIVACY','HEALTH_DATA','DOCTOR_VIEW')),
  doc_version VARCHAR(20) NOT NULL,
  agreed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  withdrawn_at TIMESTAMPTZ
);
CREATE INDEX ix_consents_user ON user_consents (user_id, consent_type, agreed_at DESC);

CREATE TABLE consent_documents (
  consent_type VARCHAR(20) NOT NULL CHECK (consent_type IN ('TERMS','PRIVACY','HEALTH_DATA','DOCTOR_VIEW')),
  version VARCHAR(20) NOT NULL,
  title VARCHAR(100) NOT NULL,
  url VARCHAR(255),
  required BOOLEAN NOT NULL,
  effective_at TIMESTAMPTZ NOT NULL,
  PRIMARY KEY (consent_type, version)
);

CREATE TABLE intake_answers (
  user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  question VARCHAR(20) NOT NULL CHECK (question IN ('DIAGNOSIS','DRUG_REACTION','SURGERY','ADMISSION','IMPLANT','CURRENT_MEDS')),
  answer VARCHAR(10) NOT NULL CHECK (answer IN ('YES','NO','DONT_KNOW','SKIPPED')),
  answered_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (user_id, question),
  CHECK (answer <> 'DONT_KNOW' OR question = 'CURRENT_MEDS')
);

CREATE TABLE disease_master (
  code VARCHAR(20) PRIMARY KEY,
  name_ko VARCHAR(50) NOT NULL,
  measurement_type VARCHAR(10) CHECK (measurement_type IN ('BP','GLUCOSE')),
  sort_order SMALLINT NOT NULL
);
INSERT INTO disease_master VALUES
 ('HTN','고혈압','BP',1),('DM','당뇨병','GLUCOSE',2),('DYSLIPIDEMIA','이상지질혈증',NULL,3),
 ('HF','심부전',NULL,4),('MI','심근경색',NULL,5),('ARRHYTHMIA','부정맥',NULL,6),
 ('ASTHMA','천식',NULL,7),('COPD','COPD',NULL,8),('PNEUMONIA','폐렴',NULL,9),
 ('CKD','신부전',NULL,10),('STROKE','뇌졸중',NULL,11);

-- 시기 컬럼 묶음: period_type + period_year
CREATE TABLE user_diagnoses (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  disease_code VARCHAR(20) REFERENCES disease_master(code),
  custom_name VARCHAR(50),
  period_type VARCHAR(10) CHECK (period_type IN ('YEAR','WITHIN_5Y','Y5_TO_10','OVER_10Y','UNKNOWN')),
  period_year SMALLINT,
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
CREATE UNIQUE INDEX ux_diag_code ON user_diagnoses (user_id, disease_code) WHERE disease_code IS NOT NULL;  -- 숨긴 행 포함(되살려 씀)
CREATE INDEX ix_diag_user ON user_diagnoses (user_id) WHERE deleted_at IS NULL;

CREATE TABLE drug_reactions (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  drug_name VARCHAR(100),
  symptom VARCHAR(500) NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE surgeries (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name VARCHAR(100) NOT NULL,
  period_type VARCHAR(10) CHECK (period_type IN ('YEAR','WITHIN_5Y','Y5_TO_10','OVER_10Y','UNKNOWN')),
  period_year SMALLINT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE admissions (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  reason VARCHAR(200) NOT NULL,
  period_type VARCHAR(10) CHECK (period_type IN ('YEAR','WITHIN_5Y','Y5_TO_10','OVER_10Y','UNKNOWN')),
  period_year SMALLINT,
  hospital_name VARCHAR(100),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE implants (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  device_type VARCHAR(50) NOT NULL,
  period_type VARCHAR(10) CHECK (period_type IN ('YEAR','WITHIN_5Y','Y5_TO_10','OVER_10Y','UNKNOWN')),
  period_year SMALLINT,
  note VARCHAR(200),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE ocr_jobs (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  status VARCHAR(10) NOT NULL CHECK (status IN ('PENDING','DONE','FAILED')),
  image_object_key VARCHAR(255),
  result JSONB,
  error_code VARCHAR(20) CHECK (error_code IN ('UNREADABLE','NOT_ENVELOPE','TIMEOUT','ENGINE_ERROR')),
  captured_on DATE NOT NULL,
  normalizer_version VARCHAR(20),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  finished_at TIMESTAMPTZ,
  expires_at TIMESTAMPTZ NOT NULL,
  purged_at TIMESTAMPTZ,
  CHECK ((status = 'FAILED') = (error_code IS NOT NULL))
);
CREATE INDEX ix_ocr_expire ON ocr_jobs (expires_at) WHERE purged_at IS NULL;

CREATE TABLE med_bundles (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name VARCHAR(30) NOT NULL,
  start_date DATE NOT NULL,
  notify BOOLEAN NOT NULL,
  source VARCHAR(10) NOT NULL CHECK (source IN ('PHOTO','MANUAL')),
  ocr_job_id BIGINT REFERENCES ocr_jobs(id) ON DELETE SET NULL,
  dispensing_date DATE,
  hospital_name VARCHAR(100),
  pharmacy_name VARCHAR(100),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  deleted_on DATE
);
CREATE INDEX ix_bundles_user ON med_bundles (user_id) WHERE deleted_on IS NULL;

CREATE TABLE medications (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  bundle_id BIGINT NOT NULL REFERENCES med_bundles(id) ON DELETE CASCADE,
  user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name VARCHAR(100) NOT NULL,
  dose_text VARCHAR(30) NOT NULL,
  meal_relation VARCHAR(10) CHECK (meal_relation IN ('BEFORE','AFTER','WITH','ANY')),
  caution VARCHAR(300),
  storage VARCHAR(30) CHECK (storage IN ('ROOM_TEMP','ROOM_TEMP_LIGHT_PROTECTED')),
  mfds_item_seq VARCHAR(20),
  image_url VARCHAR(500),
  ingredient_name VARCHAR(300),
  strength VARCHAR(50),
  instruction_raw VARCHAR(500),
  dose_columns_raw JSONB,
  ocr_index SMALLINT,
  sort_order SMALLINT NOT NULL DEFAULT 0,
  removed_on DATE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_meds_bundle ON medications (bundle_id);

CREATE TABLE medication_schedules (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  medication_id BIGINT NOT NULL REFERENCES medications(id) ON DELETE CASCADE,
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
  CHECK (NOT ('PRN' = ANY (slots)) OR (continuous AND duration_days IS NULL))
);
CREATE INDEX ix_sched_current ON medication_schedules (medication_id) WHERE valid_to IS NULL;

CREATE TABLE dose_checks (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  medication_id BIGINT NOT NULL REFERENCES medications(id) ON DELETE CASCADE,
  dose_date DATE NOT NULL,
  slot VARCHAR(10) NOT NULL CHECK (slot IN ('MORNING','LUNCH','DINNER','BEDTIME','PRN')),
  quantity SMALLINT CHECK (quantity > 0),
  checked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (medication_id, dose_date, slot)
);
CREATE INDEX ix_checks_user_date ON dose_checks (user_id, dose_date);

CREATE TABLE appointments (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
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
  CHECK (measurement_type IS NOT DISTINCT FROM (CASE disease_choice WHEN 'HTN' THEN 'BP' WHEN 'DM' THEN 'GLUCOSE' END))
);
CREATE INDEX ix_appt_user_date ON appointments (user_id, appt_date);

CREATE TABLE appointment_memos (
  appointment_id BIGINT PRIMARY KEY REFERENCES appointments(id) ON DELETE CASCADE,
  questions TEXT CHECK (char_length(questions) <= 1000),
  memo TEXT CHECK (char_length(memo) <= 1000),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE vital_measurements (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  appointment_id BIGINT NOT NULL REFERENCES appointments(id) ON DELETE CASCADE,
  type VARCHAR(10) NOT NULL CHECK (type IN ('BP','GLUCOSE')),
  systolic SMALLINT CHECK (systolic BETWEEN 40 AND 300),
  diastolic SMALLINT CHECK (diastolic BETWEEN 20 AND 200),
  glucose SMALLINT CHECK (glucose BETWEEN 10 AND 1000),
  glucose_context VARCHAR(15) CHECK (glucose_context IN ('FASTING','POSTPRANDIAL')),
  measured_at TIMESTAMPTZ,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (appointment_id, type),
  CHECK (type <> 'BP' OR (systolic IS NOT NULL AND diastolic IS NOT NULL AND measured_at IS NOT NULL))
);

CREATE TABLE visit_summaries (
  appointment_id BIGINT PRIMARY KEY REFERENCES appointments(id) ON DELETE CASCADE,
  heard_explanation TEXT,
  med_change VARCHAR(10) CHECK (med_change IN ('CHANGED','SAME','UNKNOWN')),
  next_appt_known VARCHAR(10) CHECK (next_appt_known IN ('KNOWN','UNKNOWN')),
  next_appointment_id BIGINT REFERENCES appointments(id) ON DELETE SET NULL,
  todo_note TEXT CHECK (char_length(todo_note) <= 1000),
  saved_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE share_settings (
  user_id BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  show_blood_type BOOLEAN NOT NULL DEFAULT true,
  show_medications BOOLEAN NOT NULL DEFAULT true,
  show_drug_reactions BOOLEAN NOT NULL DEFAULT true,
  show_diagnoses BOOLEAN NOT NULL DEFAULT true,
  show_history BOOLEAN NOT NULL DEFAULT true,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE share_links (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  token_hash BYTEA NOT NULL UNIQUE,
  issued_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  expires_at TIMESTAMPTZ NOT NULL,
  revoked_at TIMESTAMPTZ
);
CREATE INDEX ix_links_active ON share_links (user_id) WHERE revoked_at IS NULL;

CREATE TABLE notification_settings (
  user_id BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  medication_enabled BOOLEAN NOT NULL DEFAULT true,
  appointment_enabled BOOLEAN NOT NULL DEFAULT true,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE push_tokens (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  device_id UUID NOT NULL UNIQUE,
  user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  platform VARCHAR(10) NOT NULL CHECK (platform IN ('ANDROID','IOS')),
  token TEXT NOT NULL UNIQUE,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_push_user ON push_tokens (user_id);

CREATE TABLE notifications (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  type VARCHAR(25) NOT NULL CHECK (type IN ('APPOINTMENT','MEDICATION','MEDICATION_NO_CHECK')),
  title VARCHAR(100) NOT NULL,
  body VARCHAR(200) NOT NULL,
  target_date DATE,
  appointment_id BIGINT REFERENCES appointments(id) ON DELETE SET NULL,
  sent_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  read_at TIMESTAMPTZ
);
CREATE INDEX ix_noti_user ON notifications (user_id, sent_at DESC);

-- users와 FK 없음: 탈퇴 뒤에도 남아 재시도
CREATE TABLE social_unlink_jobs (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  provider VARCHAR(10) NOT NULL CHECK (provider IN ('KAKAO')),
  provider_subject VARCHAR(255) NOT NULL,
  attempts SMALLINT NOT NULL DEFAULT 0,
  next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_status SMALLINT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_unlink_next ON social_unlink_jobs (next_attempt_at);
```

## 9. 서버 배치 · 내부 작업

| 작업 | 주기 | 내용 |
|---|---|---|
| 복약 알림 | 시간대 시각(08:00 · 12:30 · 18:30 · 22:00 KST) | medication_enabled AND 묶음 notify AND 그날(KST) 먹는 칸(PRN 제외)이 그 시간대에 있는 사용자에게 푸시 + notifications 저장. 잠금화면은 이름 없는 고정 문구 + data(id)만(A3) |
| 진료 알림 | 진료 당일 08:00 KST([v0.3] 06-03 최종) | appointment_enabled AND appt_date = 오늘 |
| 복약 체크 없음 알림 | [v0.3] MVP 제외(06-04 최종) | 보내지 않음 |
| 약 이름 검색 캐시 [v0.3] | 🔸 24시간 | `GET /drug-search` 공개 API 응답 캐시(메모리 · Redis). DB 테이블 없음 |
| 링크 정리 | 매일 | 만료 · 철회된 share_links 삭제 |
| 사진 정리 | 매시간 | `purged_at IS NULL AND expires_at < now()`인 ocr_jobs의 사진 오브젝트 삭제, image_object_key · result NULL, purged_at 설정. 등록 · DELETE 때 비동기 삭제가 실패한 사진도 다시 지움 |
| OCR 시간 초과 [v0.2] | 매분 | `status='PENDING' AND created_at < now() - 60초` → FAILED / TIMEOUT |
| 세션 정리 [v0.2] | 매시간 | rotated_at + 30초 지난 grace_token_enc NULL, 만료 · 폐기 30일 지난 auth_sessions 삭제 |
| 카카오 연결 끊기 재시도 [v0.2] | 매분 | `next_attempt_at ≤ now()`인 social_unlink_jobs 처리 |
| 알림 내역 정리 | 매일 | 30일 지난 notifications 삭제 |

### 참고: 날짜별 진행도 쿼리 [v0.2 R2 · R3]
`GET /doses/progress`의 `due_count` · `checked_count`. 12/10 임시 PostgreSQL 16에서 일정 변경 · PRN · 체크 데이터로 실행해 확인했습니다(일정이 바뀌기 전 체크는 세지 않고 PRN은 빠짐).

```sql
SELECT d::date AS date, count(*) AS due_count, count(c.id) AS checked_count
FROM generate_series(:from::date, :to::date, interval '1 day') d
JOIN med_bundles b ON b.user_id = :uid AND b.start_date <= d AND (b.deleted_on IS NULL OR d < b.deleted_on)
JOIN medications m ON m.bundle_id = b.id AND (m.removed_on IS NULL OR d < m.removed_on)
JOIN medication_schedules s ON s.medication_id = m.id
  AND s.valid_from <= d AND d <= COALESCE(s.valid_to, 'infinity') AND NOT s.is_prn
  AND (s.continuous OR d <= b.start_date + s.duration_days - 1)
CROSS JOIN LATERAL unnest(s.slots) AS sl
LEFT JOIN dose_checks c ON c.medication_id = m.id AND c.dose_date = d AND c.slot = sl
GROUP BY 1 ORDER BY 1;
-- 결과에 없는 날짜는 due_count = 0. has_appointment는 appointments를 따로 조회해 합침
```

## 10. 화면 ↔ 테이블 대응

| 화면 | 읽기 | 쓰기 |
|---|---|---|
| 01-01 로그인 | auth_identities, users.signup_step | users, auth_identities, auth_sessions, push_tokens(다른 계정 행 삭제) |
| 01-02 동의 | consent_documents | user_consents, users.signup_step |
| 01-03 · 06-02 기본 정보 | user_profiles | user_profiles, users.signup_step |
| 01-04 · 01-13 체크리스트 | intake_answers (계산) | – |
| 01-05 · 01-06 진단받은 병 | disease_master, user_diagnoses, intake_answers | user_diagnoses, intake_answers |
| 01-07 약 반응 | drug_reactions | drug_reactions, intake_answers |
| 01-08~01-10 수술 · 입원 · 의료기구 | surgeries / admissions / implants | 같은 테이블, intake_answers |
| 01-12 지금 먹는 약 | med_bundles, medications | intake_answers, med_bundles(삭제 확인 팝업 [삭제] → deleted_on, [v0.3]) |
| 02-01 홈 · 04-01 복약 기록(주 · 달 달력) | appointments(+memo, summary), med_bundles, medications, medication_schedules, dose_checks | dose_checks |
| 02-03 필요할 때 팝업 | – | dose_checks |
| 03-01~03-10 진료 | appointments, appointment_memos, vital_measurements, visit_summaries | 같은 테이블 |
| 04-02 먹는 약 | med_bundles, medications(끝난 약 계산 · image_url), medication_schedules | medications · medication_schedules(R3) |
| 04-04~04-07 약 등록 | ocr_jobs, (식약처 낱알식별 API · 캐시) | ocr_jobs, med_bundles, medications, medication_schedules, intake_answers(CURRENT_MEDS) |
| 05-01 건강 카드 · 03-06 QR | user_profiles, intake_answers, user_diagnoses, drug_reactions, surgeries, admissions, implants, medications, appointments(오늘), user_consents | share_links |
| 05-02 웹 레포트 | share_links → 위 테이블 + share_settings | – |
| 05-03 공개 설정 | user_consents, share_settings | user_consents, share_settings, share_links(철회) |
| 06-03 알림 설정 | notification_settings | notification_settings |
| 06-04 알림 | notifications | (🔸 read_at) |
| 06-02 로그아웃 · 탈퇴 | – | auth_sessions, push_tokens, social_unlink_jobs, users(삭제) |
