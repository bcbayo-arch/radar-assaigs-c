"""Client HTTP educat: pausa mínima per servidor, reintents amb espera i errors clars."""
from __future__ import annotations

import json
import logging
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

log = logging.getLogger(__name__)

USER_AGENT = "radar-assaigs/1.0 (eina local de recerca; peticions pausades)"
RETRY_CODES = {429, 500, 502, 503, 504}


class HttpError(RuntimeError):
    pass


class Client:
    def __init__(self, min_interval: float = 1.0, timeout: float = 60.0, retries: int = 3):
        self.min_interval = min_interval
        self.timeout = timeout
        self.retries = retries
        self._last_call: dict[str, float] = {}

    def _wait_turn(self, host: str) -> None:
        last = self._last_call.get(host)
        if last is not None:
            delay = self.min_interval - (time.monotonic() - last)
            if delay > 0:
                time.sleep(delay)
        self._last_call[host] = time.monotonic()

    def request(self, method: str, url: str, params: dict | None = None, body: dict | None = None,
                timeout: float | None = None) -> bytes:
        if params:
            url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params, doseq=True)
        host = urllib.parse.urlsplit(url).netloc
        headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        short = url if len(url) < 140 else url[:137] + "..."
        for attempt in range(self.retries + 1):
            self._wait_turn(host)
            req = urllib.request.Request(url, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(req, timeout=timeout or self.timeout) as resp:
                    return resp.read()
            except urllib.error.HTTPError as exc:
                if exc.code in RETRY_CODES and attempt < self.retries:
                    wait = 2 ** attempt * 3
                    log.warning("%s %s: HTTP %s, reintent en %ss", method, short, exc.code, wait)
                    time.sleep(wait)
                    continue
                raise HttpError(f"{method} {short}: HTTP {exc.code}") from exc
            except (urllib.error.URLError, TimeoutError, socket.timeout, ConnectionError) as exc:
                if attempt < self.retries:
                    wait = 2 ** attempt * 3
                    log.warning("%s %s: %s, reintent en %ss", method, short, exc, wait)
                    time.sleep(wait)
                    continue
                raise HttpError(f"{method} {short}: {exc}") from exc
        raise HttpError(f"{method} {short}: sense resposta")

    def get_json(self, url: str, params: dict | None = None, timeout: float | None = None):
        return _parse_json(self.request("GET", url, params=params, timeout=timeout), url)

    def post_json(self, url: str, body: dict, timeout: float | None = None):
        return _parse_json(self.request("POST", url, body=body, timeout=timeout), url)


def _parse_json(raw: bytes, url: str):
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HttpError(f"{url}: la resposta no és JSON vàlid") from exc
