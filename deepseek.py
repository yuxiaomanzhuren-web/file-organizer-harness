"""DeepSeek Chat Completions over a reusable, verified HTTPS connection."""
import http.client
import json
import os
import select
import socket
import ssl
from datetime import datetime, timezone

from ledger import Settings


class ProviderError(Exception):
    """Only fixed error codes leave the transport. The response body may contain secrets."""
    def __init__(self, code, *, unknown=True):
        super().__init__(code)
        self.code = code
        self.unknown = unknown


def receipt(payload):
    """Validate metering separately so malformed model text is still charged."""
    try:
        usage = payload["usage"]
        inputs, outputs = usage["prompt_tokens"], usage["completion_tokens"]
        created = payload["created"]
        details = usage.get("prompt_tokens_details") or {}
        hits = usage.get("prompt_cache_hit_tokens", details.get("cached_tokens"))
        misses = usage.get("prompt_cache_miss_tokens")
        if hits is None and type(misses) is int:
            hits = inputs - misses
        if any(type(n) is not int or n < 0 for n in (created, inputs, outputs, hits)):
            raise ValueError
        total = usage.get("total_tokens", inputs + outputs)
        if type(total) is not int or total != inputs + outputs or hits > inputs:
            raise ValueError
        if misses is not None and (type(misses) is not int or misses != inputs - hits):
            raise ValueError
        if details.get("cached_tokens", hits) != hits:
            raise ValueError
        # Reasoning is an optional breakdown of completion_tokens, never an extra charge.
        completion_details = usage.get("completion_tokens_details") or {}
        reasoning = completion_details.get("reasoning_tokens")
        if reasoning is not None and (type(reasoning) is not int or not 0 <= reasoning <= outputs):
            raise ValueError
        datetime.fromtimestamp(created, timezone.utc)
        return dict(inputs=inputs, outputs=outputs, cached=hits, created=created,
                    reasoning_tokens=reasoning)
    except (KeyError, TypeError, AttributeError, ValueError, OverflowError, OSError):
        raise ProviderError("INVALID_USAGE") from None


class DeepSeek:
    def __init__(self, api=None):
        key = os.environ.get("GENERATION_API_KEY", "").strip()
        if not key:
            raise ProviderError("MISSING_API_KEY", unknown=False)
        if not key.isascii() or not key.isprintable() or any(ch.isspace() for ch in key):
            raise ProviderError("INVALID_API_KEY", unknown=False)
        self._key = key
        self._api = api or Settings.load().api
        self._connection = None
        self.connect_attempts = 0

    def close(self):
        if self._connection is not None:
            self._connection.close()
            self._connection = None

    def _connect(self):
        self.connect_attempts = 0
        if self._connection is not None:
            sock = self._connection.sock
            if sock is not None and not self._idle_disconnected(sock):
                return self._connection
            self.close()
        # No HTTP request, auth header or billable input is sent during this loop.
        for _ in range(self._api.connect_attempts):
            self.connect_attempts += 1
            conn = http.client.HTTPSConnection("api.deepseek.com",
                                               timeout=self._api.connect_timeout_seconds)
            try:
                conn.connect()
            except ssl.SSLCertVerificationError:
                conn.close()
                break
            except OSError:
                conn.close()
                continue
            self._connection = conn
            return conn
        raise ProviderError("CONNECT_FAILED", unknown=False)

    @staticmethod
    def _idle_disconnected(sock):
        # There is no outstanding response. EOF or unexpected data makes reuse unsafe.
        if not isinstance(sock, socket.socket):
            return False
        try:
            readable, _, errors = select.select([sock], [], [sock], 0)
            return bool(readable or errors)
        except (OSError, ValueError):
            return True

    def complete(self, body, timeout):
        connection = self._connect()
        try:
            connection.sock.settimeout(timeout)
            connection.request("POST", "/chat/completions", body=body, headers={
                "Authorization": "Bearer " + self._key,
                "Content-Type": "application/json",
                "Accept": "application/json",
            })
            response = connection.getresponse()
            if response.status != 200:
                code = {400: "BAD_REQUEST", 401: "AUTH_FAILED", 402: "NO_BALANCE",
                        403: "ACCESS_DENIED", 422: "INVALID_REQUEST", 429: "RATE_LIMITED"}
                raise ProviderError(code.get(response.status, "PROVIDER_ERROR"),
                                    unknown=response.status not in code)
            try:
                payload = json.loads(response.read())
                if response.will_close is True:
                    self.close()
                return payload
            except (ValueError, RecursionError):
                raise ProviderError("INVALID_RESPONSE") from None
        except (http.client.HTTPException, OSError):
            self.close()
            raise ProviderError("NETWORK_ERROR") from None
        except ProviderError:
            self.close()
            raise
