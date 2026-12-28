"""Single-attempt calls. A retry of a paid request could spend credits twice."""
import json
import time
from datetime import datetime, timezone

import requests

from .bdl_client import CallRecord, BDLError, _int

EVENTS = "/v4/sports/basketball_nba/events"


class Feeds:
    def __init__(self, key, audit, session=None, paced=False):
        self.key = key
        self.audit = audit
        self.session = session or requests.Session()
        self.paced = paced

    def get(self, endpoint, params=None):
        odds = endpoint.startswith(EVENTS)
        if odds and not self.key:
            raise ValueError("ODDS_API_KEY missing")
        url = "https://api.the-odds-api.com" + endpoint if odds else endpoint
        if odds and (self.key in url or self.key in str(params)):
            raise ValueError("unsafe request")
        headers = {"x-api-key": self.key} if odds else {}
        if self.paced:
            time.sleep(0.5)
        start = time.monotonic()
        rec = CallRecord(endpoint, list((params or {}).items()), datetime.now(timezone.utc),
                         None, None, 1, None, provider="odds_api" if odds else "nba")
        payload = None
        try:
            response = self.session.get(url, params=params, headers=headers, timeout=30, allow_redirects=False)
            rec.http_status = response.status_code
            h = {k.lower(): v for k, v in response.headers.items()}
            for field in ("requests_remaining", "requests_used", "requests_last"):
                setattr(rec, field, _int(h.get("x-" + field.replace("_", "-"))))
            if rec.http_status == 200:
                if odds and self.key.encode() in response.content:
                    raise ValueError()
                if odds:
                    payload = json.loads(response.content)
                    rec.n_records = len(payload)
                rec.body = response.content
            elif odds or rec.http_status != 403:
                rec.error = "HTTP failure"
        except Exception:
            rec.error = "request or decoding failed"
        rec.latency_ms = round((time.monotonic()-start)*1000)
        rec.fetched_at = datetime.now(timezone.utc)
        self.audit(rec)
        if rec.error:
            raise BDLError(rec)
        return rec, payload
