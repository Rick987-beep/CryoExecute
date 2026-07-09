"""
Coincall Authentication — HMAC-SHA256 request signing (API v2.0.1).

Coincall options are quoted in USD; this module handles transport only.
Signing prehash for POST:
  METHOD + ENDPOINT + ?sorted_params&uuid=key&ts=ts&x-req-ts-diff=diff
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
from typing import Any, Dict, Optional

import requests

from cryoexecute.exchanges.base import ExchangeAuth
from cryoexecute.exchanges.coincall.urls import get_coincall_base_url
from cryoexecute.retry import retry

logger = logging.getLogger(__name__)

DEFAULT_REQUEST_TIMEOUT = 30.0


class CoincallAuth(ExchangeAuth):
    """HMAC-signed REST client for Coincall."""

    _UNREACHABLE_THRESHOLD = 3
    _SESSION_REFRESH_THRESHOLD = 5

    def __init__(
        self,
        api_key: str,
        api_secret: str,
        base_url: Optional[str] = None,
        environment: str = "testnet",
    ):
        if not api_key or not api_secret:
            raise ValueError("Coincall api_key and api_secret are required")
        self.api_key = api_key
        self.api_secret = api_secret
        self.base_url = base_url or get_coincall_base_url(environment)
        self.session = requests.Session()
        self._consecutive_failures = 0

    @property
    def reachable(self) -> bool:
        return self._consecutive_failures < self._UNREACHABLE_THRESHOLD

    def _record_success(self) -> None:
        if self._consecutive_failures > 0:
            logger.info(
                "Coincall connection restored after %s failure(s)",
                self._consecutive_failures,
            )
        self._consecutive_failures = 0

    def _record_failure(self) -> None:
        self._consecutive_failures += 1
        if self._consecutive_failures == self._UNREACHABLE_THRESHOLD:
            logger.warning(
                "Coincall marked UNREACHABLE after %s consecutive failures",
                self._consecutive_failures,
            )
        if self._consecutive_failures >= self._SESSION_REFRESH_THRESHOLD:
            logger.warning("Refreshing HTTP session to drop stale connections")
            try:
                self.session.close()
            except Exception:
                pass
            self.session = requests.Session()

    def _create_signature(
        self,
        method: str,
        endpoint: str,
        ts: int,
        x_req_ts_diff: int = 5000,
        data: Optional[Dict[str, Any]] = None,
    ) -> str:
        def flatten_params(d: Dict[str, Any]):
            items = []
            for k, v in sorted(d.items()):
                if v is None:
                    continue
                if isinstance(v, (dict, list)):
                    v = json.dumps(v, separators=(",", ":"))
                items.append((k, str(v)))
            return items

        prehash = f"{method}{endpoint}"
        if method.upper() == "POST" and data:
            param_list = flatten_params(data)
            if param_list:
                prehash += "?" + "&".join(f"{k}={v}" for k, v in param_list)

        auth_suffix = f"uuid={self.api_key}&ts={ts}&x-req-ts-diff={x_req_ts_diff}"
        prehash += ("&" if "?" in prehash else "?") + auth_suffix

        return hmac.new(
            self.api_secret.encode("utf-8"),
            prehash.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest().upper()

    def _get_headers(
        self,
        method: str,
        endpoint: str,
        data: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, str]:
        ts = int(time.time() * 1000)
        x_req_ts_diff = 5000
        signature = self._create_signature(method, endpoint, ts, x_req_ts_diff, data)
        return {
            "X-CC-APIKEY": self.api_key,
            "sign": signature,
            "ts": str(ts),
            "X-REQ-TS-DIFF": str(x_req_ts_diff),
            "Content-Type": "application/json",
        }

    @retry(
        max_attempts=3,
        backoff_factor=1.0,
        exceptions=(requests.ConnectionError, requests.Timeout),
    )
    def _request_with_timeout(
        self,
        method: str,
        url: str,
        headers: Dict[str, str],
        data: Optional[Dict[str, Any]] = None,
        use_form_data: bool = False,
        timeout: float = DEFAULT_REQUEST_TIMEOUT,
    ) -> requests.Response:
        if method.upper() == "GET":
            return self.session.get(url, headers=headers, timeout=timeout)
        if method.upper() == "POST":
            if use_form_data and data:
                headers = dict(headers)
                headers["Content-Type"] = "application/x-www-form-urlencoded"
                return self.session.post(url, data=data, headers=headers, timeout=timeout)
            return self.session.post(url, json=data, headers=headers, timeout=timeout)
        raise ValueError(f"Unsupported HTTP method: {method}")

    def request(
        self,
        method: str,
        endpoint: str,
        data: Optional[Dict[str, Any]] = None,
        use_form_data: bool = False,
        timeout: float = DEFAULT_REQUEST_TIMEOUT,
    ) -> Dict[str, Any]:
        headers = self._get_headers(method, endpoint, data)
        url = f"{self.base_url}{endpoint}"
        try:
            response = self._request_with_timeout(
                method=method,
                url=url,
                headers=headers,
                data=data,
                use_form_data=use_form_data,
                timeout=timeout,
            )
            response.raise_for_status()
            self._record_success()
            return response.json()
        except requests.HTTPError as e:
            if e.response is not None and e.response.status_code < 500:
                self._record_success()
            else:
                self._record_failure()
            logger.error("HTTP error %s: %s", e.response.status_code if e.response else "?", e)
            return {"code": e.response.status_code if e.response else 500, "msg": str(e), "data": None}
        except requests.Timeout as e:
            self._record_failure()
            logger.error("API request timeout after %ss: %s", timeout, e)
            return {"code": 408, "msg": "Request timeout", "data": None}
        except requests.RequestException as e:
            self._record_failure()
            logger.error("API request failed (after retries): %s", e)
            return {"code": 500, "msg": str(e), "data": None}

    def get(self, endpoint: str, **kwargs) -> dict:
        return self.request("GET", endpoint)

    def post(self, endpoint: str, data: Any = None, **kwargs) -> dict:
        return self.request("POST", endpoint, data=data or {})

    def is_successful(self, response: dict) -> bool:
        return response.get("code") == 0
