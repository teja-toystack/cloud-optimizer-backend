from apps.accounts.throttling import FailOpenUserRateThrottle


class _BrokenCache:
    def get(self, *args, **kwargs):
        raise TimeoutError("redis")


class _User:
    is_authenticated = True
    pk = 1


class _Request:
    user = _User()
    META = {}


def test_user_throttle_allows_request_when_cache_fails():
    throttle = FailOpenUserRateThrottle()
    throttle.cache = _BrokenCache()
    assert throttle.allow_request(_Request(), view=None) is True
