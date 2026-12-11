"""Read-only JSON client for Sleeper's public API, and for ESPN's public scoreboard (the game
clock). No credentials, no login."""
from __future__ import annotations

import gzip
import json
import os
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

V1 = "https://api.sleeper.app/v1"
# Undocumented host the Sleeper web app uses for stats, projections and the schedule.
WEB = "https://api.sleeper.com"
# ESPN's public scoreboard: the game clock, which Sleeper's public data lacks. No key.
ESPN = "https://site.api.espn.com/apis/site/v2/sports/football/nfl"

USER_AGENT = "sleeper-league-tool (personal, read-only)"


class ApiError(RuntimeError):
    pass


def _ssl_context():
    """Default TLS context, plus a CA bundle when this Python has none of its own (the
    python.org macOS build before 'Install Certificates.command' has been run)."""
    ctx = ssl.create_default_context()
    paths = ssl.get_default_verify_paths()
    if paths.cafile or paths.capath:
        return ctx
    try:
        import certifi
        ctx.load_verify_locations(cafile=certifi.where())
        return ctx
    except ImportError:
        pass
    if os.path.exists("/etc/ssl/cert.pem"):
        ctx.load_verify_locations(cafile="/etc/ssl/cert.pem")
    return ctx


class SleeperApi:
    """GETs JSON, throttled well under Sleeper's 1000 calls/min, with retries."""

    def __init__(self, max_calls_per_minute=300, timeout=60.0):
        self.min_interval = 60.0 / max_calls_per_minute
        self.timeout = timeout
        self.calls = 0
        self._last_call = 0.0
        self._ssl = _ssl_context()

    def get(self, url, params=None, timeout=None, attempts=4):
        if params:
            url = url + "?" + urllib.parse.urlencode(params, doseq=True)
        last_error = None
        for attempt in range(attempts):
            self._throttle()
            req = urllib.request.Request(
                url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"})
            try:
                with urllib.request.urlopen(req, timeout=timeout or self.timeout, context=self._ssl) as resp:
                    body = resp.read()
                    if resp.headers.get("Content-Encoding", "") == "gzip":
                        body = gzip.decompress(body)
                self.calls += 1
                text = body.decode("utf-8").strip()
                return json.loads(text) if text else None
            except urllib.error.HTTPError as e:
                self.calls += 1
                last_error = e
                if e.code == 429 or e.code >= 500:
                    time.sleep(2 * (attempt + 1) ** 2)
                    continue
                raise ApiError(f"HTTP {e.code} for {url}") from e
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                last_error = e
                time.sleep(2 * (attempt + 1))
        raise ApiError(f"giving up on {url}: {last_error}")

    def _throttle(self):
        wait = self._last_call + self.min_interval - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self._last_call = time.monotonic()
