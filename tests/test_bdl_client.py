import json

import pytest
import requests

from nba_research.bdl_client import BDLClient, BDLError


class FakeResp:
    def __init__(self, status, payload=None, headers=None):
        self.status_code = status
        self.content = json.dumps(payload).encode() if payload is not None else b""
        self.headers = headers or {}


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, params=None, timeout=None, headers=None, **kwargs):
        self.calls.append(params)
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def make(responses):
    calls = []
    c = BDLClient("k", session=FakeSession(responses), on_call=calls.append, sleep=lambda s: None)
    return c, calls


def test_retries_429_then_succeeds():
    c, calls = make([FakeResp(429, {}, {"retry-after": "1"}), FakeResp(200, {"data": [1]})])
    assert c.get("/v1/x") == {"data": [1]}
    assert [r.http_status for r in calls] == [429, 200]
    assert calls[-1].attempts == 2 and calls[-1].ok


def test_gives_up_after_max_attempts_and_records_failure():
    c, calls = make([FakeResp(503)] * 4)
    with pytest.raises(BDLError):
        c.get("/v1/x")
    assert calls[-1].http_status == 503 and not calls[-1].ok


def test_network_error_retried():
    c, _ = make([requests.ConnectionError("down"), FakeResp(200, {"data": []})])
    assert c.get("/v1/x") == {"data": []}


def test_pagination_follows_cursor():
    c, _ = make([FakeResp(200, {"data": [1, 2], "meta": {"next_cursor": 9}}),
                 FakeResp(200, {"data": [3], "meta": {}})])
    assert c.get_all("/v1/x") == [1, 2, 3]
    assert ("cursor", "9") in c.session.calls[1]


def test_failed_page_raises_instead_of_returning_partial_list():
    c, _ = make([FakeResp(200, {"data": [1], "meta": {"next_cursor": 2}}), FakeResp(401, {})])
    with pytest.raises(BDLError):
        c.get_all("/v1/x")
