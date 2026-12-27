# itdam-server

잇담 백엔드 API 서버입니다. Python 3.12 · FastAPI · Supabase(PostgreSQL) · Vercel.

처음 이어받는다면 [docs/HANDOFF.md](docs/HANDOFF.md)(현재 상태 · 결정사항 · 다음 작업)부터 읽어 주세요. 명세는 [docs/openapi.yaml](docs/openapi.yaml)(API v0.3.1)과 [docs/DB_명세서_v0.3.1.md](docs/DB_명세서_v0.3.1.md)(DB v0.3.1)입니다.

## 처음 한 번: 로컬 세팅 (Windows, VS Code 터미널)

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
copy .env.example .env
```

`.env`의 값을 채웁니다(칸마다 설명이 `.env.example` 안에 있습니다).
`DATABASE_URL`, `JWT_SECRET`은 꼭 필요하고, Google·카카오 키가 아직 없으면 `DEV_LOGIN=true`로 두고 테스트합니다.

PowerShell에서 Activate.ps1 실행이 막히면 한 번만 실행합니다:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

## 실행

```powershell
uvicorn app.main:app --reload
```

- http://127.0.0.1:8000/health → `{"status":"ok"}`
- http://127.0.0.1:8000/health/db → DB 연결 확인 (`db_user`가 `itdam_api`이면 정상)
- http://127.0.0.1:8000/docs → API 문서

## 테스트

```powershell
pytest
```

로그인 흐름 통합 테스트(`tests/test_auth_db.py`)는 `TEST_DATABASE_URL`이 있을 때만 돕니다.
테스트용 사용자를 실제로 만들기 때문에 **로컬 테스트 DB 주소만** 넣고, Supabase 운영 DB 주소는 넣지 않습니다.

PR을 올리면 GitHub Actions가 같은 방식으로 전체 테스트를 돌립니다(`.github/workflows/test.yml`).

로컬 테스트 DB(Docker Desktop 필요)는 이렇게 만들고 테스트합니다:

```powershell
docker run -d --name itdam-test-db -e POSTGRES_PASSWORD=local -p 127.0.0.1:54329:5432 -v "${PWD}/sql:/sql:ro" postgres:17-alpine
docker exec itdam-test-db psql -U postgres -f /sql/check/setup_local.sql
$env:TEST_DATABASE_URL = "postgresql://itdam_api:local@127.0.0.1:54329/postgres"
pytest
```

## 지금 있는 API

| 메서드 | 경로 | 내용 |
|---|---|---|
| GET | `/health`, `/health/db` | 서버·DB 연결 확인 |
| POST | `/auth/{google\|kakao}/login` | 소셜 로그인 → 자체 토큰 발급 (`sec.login`) |
| POST | `/auth/refresh` | 리프레시 토큰 교체, 30초 동시 갱신 유예, 재사용 감지 (`sec.rotate_session`) |
| POST | `/auth/logout` | 이 기기 세션 폐기, 푸시 토큰 삭제 |
| GET | `/me` | 가입 단계·기본 정보 |
| PUT | `/me/profile` | 기본 정보 저장, 가입 완료 |
| GET | `/consent-docs` | 동의 문서 현재 버전 (로그인 없음) |
| GET · POST | `/me/consents` | 현재 동의 조회 · 동의 저장 |
| PUT | `/push-tokens` | 이 기기의 푸시 토큰 등록·갱신 (`sec.register_push_token`) |
| GET | `/diseases`, `/intake` | 병명 목록 · 문진 4개 항목 상태 |
| GET · PUT | `/intake/{diagnoses\|drug-reactions\|surgeries\|admissions\|implants}` | 문진 답과 기록 |
| GET · POST · PUT · DELETE | `/med-bundles`, `/med-bundles/{id}` | 약 묶음 등록·조회·수정·삭제 |
| PUT | `/medications/{id}` | 약 하나 수정 |
| GET · PUT | `/intake/current-meds` | 지금 먹는 약 답 |
| POST | `/drug-search` | 약 이름 검색 (`MFDS_API_KEY` 필요). 예전 GET은 검색어가 접속 로그에 남아 앱이 바꾸면 삭제 |
| GET | `/doses`, `/doses/progress` | 날짜별 약과 체크 · 기간 진행도 |
| PUT | `/doses/checks` | 복약 체크 저장·취소 |
| GET · POST · PUT · DELETE | `/appointments`, `/appointments/{id}` | 진료 일정 |
| POST | `/appointments/{id}/start` | 진료 시작 기록 |
| PUT | `/appointments/{id}/{memo\|vitals/bp\|vitals/glucose\|summary}` | 질문·메모, 혈압, 혈당, 진료 요약(다음 진료 일정 생성) |
| DELETE | `/me/consents/{type}` | 의료진 열람 동의 철회 |
| GET | `/home`, `/health-card` | 홈 · 건강 카드 |
| POST | `/share-links` | QR 열람 링크 발급 |
| GET · PUT | `/share-settings` | 공개 항목 설정 |
| GET | `/public/reports/{token}` | 웹 레포트 (로그인 없음, `WEB_DATABASE_URL` 필요) |
| GET · PUT | `/notification-settings` | 알림 설정 |
| GET | `/notifications` | 알림 내역 |
| DELETE | `/me` | 회원탈퇴 (`sec.withdraw`) |

명세 57개 중 약봉투 사진 읽기(`/ocr-jobs` 3개)만 아직 없습니다. OCR 엔진과 사진 저장소가 정해지지 않았습니다.

에러 본문은 명세 A1 형식(`{"code", "message", "fields"?, "details"?}`)입니다.

## 폴더 구조

```
app/
  main.py          FastAPI 앱 (Vercel이 이 파일의 app을 찾습니다)
  core/config.py   환경변수(.env) 읽기
  core/errors.py   명세 A1 에러 형식
  core/security.py 액세스 JWT, 리프레시 토큰
  api/deps.py      인증(Bearer 토큰 → 사용자), 세션·가입 단계 확인
  db/session.py    DB 연결, RLS용 사용자 트랜잭션
  api/routers/     엔드포인트 (기능별 파일)
  schemas/         요청·응답 모델 (Pydantic)
  services/        비즈니스 로직
sql/               DB 세팅 SQL v0.6 (11-1~11-4는 Supabase에 적용됨, 11-5 · 11-6은 미실행. sql/README.md)
docs/              인수인계 문서, API 명세 openapi.yaml · DB 명세서 v0.3.1
tests/
```

## Git 규칙

`main`에 push하면 실제 서버에 바로 배포됩니다. **`main`과 `develop`에 직접 push하지 않고 PR로만 합칩니다.**

1. 최신 `develop`에서 브랜치를 만듭니다: `종류/작업이름` (예: `feat/push-tokens`)
2. `develop`으로 PR을 올리고, 테스트가 통과하면 **Create a merge commit**으로 머지합니다.
3. 배포할 때만 `develop` → `main`으로 PR을 올립니다.

커밋 메시지는 `종류: 한국어 설명`으로 씁니다. 브랜치와 같은 종류를 씁니다.

| 종류 | 쓰는 때 | 예 |
|---|---|---|
| `feat` | 기능 추가·변경 | `feat: 푸시 토큰 등록 API 추가` |
| `fix` | 버그 수정 | `fix: 가입 완료한 사용자의 탈퇴 오류 수정` |
| `docs` | 문서만 수정 | `docs: README에 Git 규칙 추가` |
| `chore` | 설정, 패키지, 테스트 등 그 밖의 작업 | `chore: PR 자동 테스트 설정` |

## 배포 (Vercel)

저장소를 Vercel에 연결하면 `requirements.txt`와 `.python-version`(3.12)을 보고 자동으로 빌드합니다.
Vercel 프로젝트 설정의 Environment Variables에 `DATABASE_URL`, `APP_ENV=production`, `JWT_SECRET`(로컬과 다른 값),
`GOOGLE_CLIENT_IDS`, `KAKAO_APP_ID`, `KAKAO_ADMIN_KEY`, `WORKER_DATABASE_URL`, `WEB_DATABASE_URL`, `SHARE_BASE_URL`, `MFDS_API_KEY`를 넣습니다. 바꾼 뒤에는 Redeploy해야 반영됩니다.
