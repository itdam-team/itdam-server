from datetime import timedelta

import pytest
from pydantic import ValidationError

from app.core.kst import today_kst
from app.schemas.me import Profile

OK = {"name": " 홍길동 ", "birth_date": "1958-03-02", "sex": "M"}


def test_profile_ok():
    assert Profile(**OK).name == "홍길동"
    Profile(**OK | {"birth_date": today_kst()})


@pytest.mark.parametrize("bad", [{"name": "  "}, {"name": "가" * 21}, {"sex": "X"}, {"blood_abo": "C"},
                                 {"birth_date": today_kst() + timedelta(days=1)}])
def test_profile_rejects(bad):
    with pytest.raises(ValidationError):
        Profile(**OK | bad)
