# itdam-server

잇담 백엔드 API 서버입니다. Python 3.12 · FastAPI · Supabase(PostgreSQL) · Vercel.

## 처음 한 번: 로컬 세팅 (Windows, VS Code 터미널)

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
copy .env.example .env
```

`.env`의 `DATABASE_URL`을 채웁니다(설명은 `.env.example` 안에 있습니다).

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

## 폴더 구조

```
app/
  main.py          FastAPI 앱 (Vercel이 이 파일의 app을 찾습니다)
  core/config.py   환경변수(.env) 읽기
  db/session.py    DB 연결, RLS용 사용자 트랜잭션
  api/routers/     엔드포인트 (기능별 파일)
  schemas/         요청·응답 모델 (Pydantic)
  services/        비즈니스 로직
sql/               DB 세팅 SQL v0.6 (11-1 → 11-4 순서로 실행, Supabase에 이미 적용됨)
tests/
```

## 배포 (Vercel)

저장소를 Vercel에 연결하면 `requirements.txt`와 `.python-version`(3.12)을 보고 자동으로 빌드합니다.
Vercel 프로젝트 설정의 Environment Variables에 `DATABASE_URL`, `APP_ENV=production`을 넣습니다.
