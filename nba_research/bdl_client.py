"""BallDontLie HTTP client: retries, 429 handling, pagination and a per-call audit record."""
from __future__ import annotations

import hashlib
import json
import random
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

import requests

RETRY_STATUSES = {429, 500, 502, 503, 504}


@dataclass
class CallRecord:
    endpoint: str
    params: list[tuple[str, str]]
    fetched_at: datetime
    http_status: int | None
    latency_ms: int | None
    attempts: int
    body: bytes | None
    rate_limit: int | None = None
    rate_remaining: int | None = None
    error: str | None = None
    n_records: int | None = None

    provider: str = "bdl"
    requests_remaining: int | None = None
    requests_used: int | None = None
    requests_last: int | None = None

    @property
    def sha256(self) -> str | None:
        return hashlib.sha256(self.body).hexdigest() if self.body is not None else None

    @property
    def ok(self) -> bool:
        return self.http_status == 200 and self.error is None


class BDLError(RuntimeError):
    def __init__(self, record: CallRecord):
        super().__init__(f"{record.endpoint} failed: status={record.http_status} error={record.error}")
        self.record = record


@dataclass
class BDLClient:
    api_key: str = field(repr=False)
    base_url: str = "https://api.balldontlie.io"
    max_attempts: int = 4
    timeout_s: float = 30.0
    on_call: Callable[[CallRecord], None] | None = None   # audit hook, called for every HTTP call
    session: requests.Session = field(default_factory=requests.Session)
    sleep: Callable[[float], None] = time.sleep

    paced: bool = False

    def _request(self, endpoint: str, params: list[tuple[str, str]]) -> tuple[CallRecord, Any]:
        url = self.base_url + endpoint
        if self.api_key and (self.api_key in url or any(self.api_key in str(v) for pair in params for v in pair)):
            raise ValueError("unsafe request")
        attempts = 0
        while True:
            if self.paced:
                self.sleep(0.5)
            attempts += 1
            fetched_at = datetime.now(timezone.utc)
            t0 = time.monotonic()
            status = body = error = None
            headers: dict[str, str] = {}
            try:
                resp = self.session.get(url, params=params, timeout=self.timeout_s,
                                        headers={"Authorization": self.api_key}, allow_redirects=False)
                status, body, headers = resp.status_code, resp.content, dict(resp.headers)
            except Exception as exc:
                error = type(exc).__name__
            if body and self.api_key and self.api_key.encode() in body:
                body, error = None, "unsafe response"
            record = CallRecord(
                endpoint=endpoint, params=params, fetched_at=fetched_at, http_status=status,
                latency_ms=round((time.monotonic() - t0) * 1000), attempts=attempts, body=body,
                rate_limit=_int(headers.get("x-ratelimit-limit")),
                rate_remaining=_int(headers.get("x-ratelimit-remaining")), error=error,
            )
            retryable = error is not None or status in RETRY_STATUSES
            if retryable and attempts < self.max_attempts:
                if self.on_call:
                    record.error = error or f"HTTP {status}"
                    self.on_call(record)
                self.sleep(_backoff(attempts, headers))
                continue
            payload = None
            if status == 200 and body is not None:
                try:
                    payload = json.loads(body)
                except ValueError:
                    record.error = "invalid JSON"
            elif record.error is None:
                record.error = f"HTTP {status}"
            if isinstance(payload, dict) and isinstance(payload.get("data"), list):
                record.n_records = len(payload["data"])
            if self.on_call:
                self.on_call(record)
            if not record.ok:
                raise BDLError(record)
            return record, payload

    def get(self, endpoint: str, params: list[tuple[str, str]] | None = None) -> Any:
        return self._request(endpoint, list(params or []))[1]

    def get_all(self, endpoint: str, params: list[tuple[str, str]] | None = None,
                per_page: int = 100, max_pages: int = 200) -> list[dict]:
        """Follow meta.next_cursor until exhausted. Raises if any page fails, so callers never
        mistake a partial list for a complete one."""
        base = [p for p in (params or []) if p[0] not in ("cursor", "per_page")]
        out: list[dict] = []
        cursor = None
        for _ in range(max_pages):
            page = base + [("per_page", str(per_page))] + ([("cursor", str(cursor))] if cursor else [])
            payload = self.get(endpoint, page)
            if not isinstance(payload.get("data"), list):
                raise ValueError("invalid page")
            out.extend(payload["data"])
            cursor = (payload.get("meta") or {}).get("next_cursor")
            if not cursor:
                return out
        raise RuntimeError(f"{endpoint}: exceeded {max_pages} pages")


def _int(value: str | None) -> int | None:
    try:
        return int(value) if value is not None else None
    except ValueError:
        return None


def _backoff(attempt: int, headers: dict[str, str]) -> float:
    retry_after = _int(headers.get("retry-after") or headers.get("Retry-After"))
    if retry_after is not None:
        return min(float(retry_after), 60.0)
    reset = _int(headers.get("x-ratelimit-reset"))
    if reset is not None and headers.get("x-ratelimit-remaining") == "0":
        return max(1.0, min(reset - time.time(), 60.0))
    return min(2 ** attempt + random.random(), 30.0)
