from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "local"
    database_url: str = ""

    # 자체 토큰(A2)
    jwt_secret: str = ""
    access_token_ttl: int = 3600  # 1시간
    refresh_token_ttl: int = 60 * 24 * 3600  # 60일
    refresh_grace_seconds: int = 30

    # 소셜 로그인. GOOGLE_CLIENT_IDS는 쉼표로 여러 개(웹·안드로이드 클라이언트 ID)
    google_client_ids: str = ""
    kakao_app_id: str = ""

    # 탈퇴 뒤 카카오 연결 끊기. 둘 중 하나라도 비면 건너뛴다. WORKER_DATABASE_URL은 itdam_worker 역할로 접속한다
    kakao_admin_key: str = ""
    worker_database_url: str = ""

    # QR 웹 레포트. WEB_DATABASE_URL은 sec.open_report · sec.public_card만 부를 수 있는 itdam_web 역할로 접속한다
    web_database_url: str = ""
    share_base_url: str = "https://itdam.example"
    share_link_ttl_minutes: int = 10  # QR을 찍어야 하는 시간(발급부터)
    report_view_minutes: int = 30  # 레포트가 열려 있는 시간(처음 연 때부터)

    # 약 이름 검색(공공데이터포털 의약품 낱알식별 정보, 일반 인증키 Decoding)
    mfds_api_key: str = ""

    # 키 없이 테스트할 때만 켠다. production에서는 켜도 무시한다
    dev_login: bool = False

    @property
    def google_audiences(self) -> list[str]:
        return [x.strip() for x in self.google_client_ids.split(",") if x.strip()]

    @property
    def dev_login_enabled(self) -> bool:
        return self.dev_login and self.app_env != "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
