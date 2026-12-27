"""식약처 '의약품 낱알식별 정보' 공개 API(공공데이터포털). 검색어는 로그에 남기지 않는다."""
import http.client
import json
import urllib.parse
import urllib.request

from app.core.config import get_settings
from app.core.errors import ApiError
from app.schemas.medication import DrugCandidate

URL = "https://apis.data.go.kr/1471000/MdcinGrnIdntfcInfoService03/getMdcinGrnIdntfcInfoList03"


def search(q: str, limit: int) -> list[DrugCandidate]:
    return _fetch(item_name=q, numOfRows=limit)


def image_url(item_seq: str) -> str | None:
    """고른 약의 이미지. 공개 API가 안 되면 이미지 없이 저장한다."""
    try:
        return next((c.image_url for c in _fetch(item_seq=item_seq, numOfRows=1) if c.mfds_item_seq == item_seq), None)
    except ApiError:
        return None


def image_urls(item_seqs) -> dict[str, str | None]:
    """약 저장 전에 DB 트랜잭션 밖에서 미리 찾아 둔다(외부 API가 느려도 잠금을 오래 잡지 않게)."""
    return {seq: image_url(seq) for seq in dict.fromkeys(s for s in item_seqs if s)}


def _fetch(**params) -> list[DrugCandidate]:
    # shortcut: 캐시 없음(Vercel은 요청 사이 메모리가 남지 않음), 호출 한도에 걸리면 DB 캐시 표를 추가
    key = get_settings().mfds_api_key
    if not key:
        raise ApiError(503, "SERVICE_UNAVAILABLE", "MFDS_API_KEY 미설정")
    query = urllib.parse.urlencode({"serviceKey": key, "type": "json", "pageNo": 1} | params)
    try:
        with urllib.request.urlopen(f"{URL}?{query}", timeout=5) as res:
            items = json.load(res)["body"].get("items") or []
        return [DrugCandidate(mfds_item_seq=str(i["ITEM_SEQ"]), name=i["ITEM_NAME"], image_url=_https(i.get("ITEM_IMAGE")))
                for i in items]
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError):
        raise ApiError(503, "SERVICE_UNAVAILABLE", "식약처 공개 API 오류") from None


def _https(url: str | None) -> str | None:
    # shortcut: http 이미지는 버린다, 이미지를 옮겨 둘 저장소가 정해지면 https로 바꿔 준다
    return url if url and url.startswith("https://") else None
