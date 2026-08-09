from __future__ import annotations

import time

import requests


class HttpError(RuntimeError):
    def __init__(self, method: str, url: str, status: int):
        super().__init__(f"{method} {url} failed with HTTP {status}")
        self.status = status


class JsonHttpClient:
    def __init__(self, session=None, timeout: int = 120, max_attempts: int = 4):
        self.session = session or requests.Session()
        self.timeout = timeout
        self.max_attempts = max_attempts

    def request_json(self, method, url, token, *, params=None, payload=None):
        for attempt in range(1, self.max_attempts + 1):
            response = self.session.request(
                method,
                url,
                headers={"Authorization": token},
                params=params,
                json=payload,
                timeout=self.timeout,
            )
            if response.status_code < 400:
                return response.json()
            if response.status_code != 429 and response.status_code < 500:
                raise HttpError(method, url, response.status_code)
            if attempt == self.max_attempts:
                raise HttpError(method, url, response.status_code)
            delay = float(response.headers.get("Retry-After") or (61 if response.status_code == 429 else 2 ** (attempt - 1)))
            time.sleep(delay)
        raise AssertionError("unreachable")

