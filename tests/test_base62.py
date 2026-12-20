import pytest

from app.services import base62


def test_known_values():
    assert base62.encode(0) == "0"
    assert base62.encode(61) == "Z"
    assert base62.encode(62) == "10"


@pytest.mark.parametrize("n", [0, 1, 61, 62, 63, 3843, 3844, 10_000_000, 2**40])
def test_roundtrip(n):
    assert base62.decode(base62.encode(n)) == n


def test_codes_are_unique_and_url_safe():
    codes = {base62.encode(i) for i in range(5000)}
    assert len(codes) == 5000
    assert all(c.isalnum() for c in codes)


def test_negative_rejected():
    with pytest.raises(ValueError):
        base62.encode(-1)
