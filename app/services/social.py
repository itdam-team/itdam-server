"""소셜 토큰 검증. 반환값은 provider_subject(Google sub, 카카오 회원번호)."""
import json
import urllib.error
import urllib.request
from functools import lru_cache

import jwt

from app.core.config import get_settings
from app.core.errors import ApiError

GOOGLE_CERTS_URL = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = ("accounts.google.com", "https://accounts.google.com")
KAKAO_TOKEN_INFO_URL = "https://kapi.kakao.com/v1/user/access_token_info"


def _invalid(message: str) -> ApiError:
    return ApiError(401, "SOCIAL_TOKEN_INVALID", message)


@lru_cache
def _google_jwks() -> jwt.PyJWKClient:
    return jwt.PyJWKClient(GOOGLE_CERTS_URL, cache_keys=True)


def verify_google(id_token: str) -> str:
    audiences = get_settings().google_audiences
    if not audiences:
        raise _invalid("GOOGLE_CLIENT_IDS 미설정")
    try:
        key = _google_jwks().get_signing_key_from_jwt(id_token)
        claims = jwt.decode(id_token, key.key, algorithms=["RS256"], audience=audiences,
                            options={"require": ["sub", "iss", "aud", "exp"]})
    except (jwt.InvalidTokenError, jwt.PyJWKClientError) as exc:
        raise _invalid(f"Google ID 토큰 검증 실패: {type(exc).__name__}")
    if claims["iss"] not in GOOGLE_ISSUERS:
        raise _invalid("Google ID 토큰 발급자 불일치")
    return str(claims["sub"])


def verify_kakao(access_token: str) -> str:
    app_id = get_settings().kakao_app_id
    if not app_id:
        raise _invalid("KAKAO_APP_ID 미설정")
    req = urllib.request.Request(KAKAO_TOKEN_INFO_URL, headers={"Authorization": f"Bearer {access_token}"})
    try:
        with urllib.request.urlopen(req, timeout=5) as res:
            info = json.load(res)
    except urllib.error.HTTPError as exc:
        if exc.code in (400, 401):
            raise _invalid("카카오 토큰 검증 실패")
        raise ApiError(503, "SERVICE_UNAVAILABLE", "카카오 응답 오류")
    except (urllib.error.URLError, TimeoutError):
        raise ApiError(503, "SERVICE_UNAVAILABLE", "카카오 연결 실패")
    if str(info.get("app_id")) != app_id:
        raise _invalid("다른 앱의 카카오 토큰")
    return str(info["id"])


def verify(provider: str, token: str) -> str:
    """provider는 google|kakao. 개발용 로그인이 켜져 있으면 'dev:<아무 값>'을 그 값으로 받는다."""
    if get_settings().dev_login_enabled and token.startswith("dev:") and len(token) > 4:
        return token
    return verify_google(token) if provider == "google" else verify_kakao(token)
