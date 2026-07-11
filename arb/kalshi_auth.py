"""Kalshi API-key authentication (read-only use here).

Scheme (docs.kalshi.com, accessed 2026-07-06): sign
`timestamp_ms + HTTP_METHOD + path-without-query` with RSA-PSS/SHA-256,
base64 the signature, send KALSHI-ACCESS-{KEY,SIGNATURE,TIMESTAMP} headers.
The WebSocket handshake signs `GET /trade-api/ws/v2` the same way.

Credentials come from the environment (or a local .env file, never
committed): KALSHI_API_KEY_ID and KALSHI_PRIVATE_KEY_PATH (PEM file).
"""

from __future__ import annotations

import base64
import os
import time
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

WS_PATH = "/trade-api/ws/v2"
WS_URL = "wss://external-api-ws.kalshi.com" + WS_PATH


class KalshiSigner:
    def __init__(self, key_id: str, private_key_pem: bytes):
        self.key_id = key_id
        self._key = serialization.load_pem_private_key(private_key_pem, password=None)

    def headers(self, method: str, path: str, timestamp_ms: int | None = None) -> dict[str, str]:
        ts = str(timestamp_ms if timestamp_ms is not None else int(time.time() * 1000))
        message = ts + method.upper() + path.split("?", 1)[0]
        signature = self._key.sign(
            message.encode(),
            padding.PSS(mgf=padding.MGF1(hashes.SHA256()),
                        salt_length=padding.PSS.DIGEST_LENGTH),
            hashes.SHA256(),
        )
        return {
            "KALSHI-ACCESS-KEY": self.key_id,
            "KALSHI-ACCESS-TIMESTAMP": ts,
            "KALSHI-ACCESS-SIGNATURE": base64.b64encode(signature).decode(),
        }

    def ws_headers(self, timestamp_ms: int | None = None) -> dict[str, str]:
        return self.headers("GET", WS_PATH, timestamp_ms)


def _load_dotenv(path: str | Path) -> None:
    """Minimal .env loader (KEY=VALUE lines); never overrides real env vars."""
    p = Path(path)
    if not p.is_file():
        return
    for line in p.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


def load_credentials(dotenv_path: str | Path = ".env") -> tuple[str, bytes]:
    _load_dotenv(dotenv_path)
    key_id = os.environ.get("KALSHI_API_KEY_ID")
    key_path = os.environ.get("KALSHI_PRIVATE_KEY_PATH")
    if not key_id or not key_path:
        raise SystemExit(
            "missing credentials: set KALSHI_API_KEY_ID and KALSHI_PRIVATE_KEY_PATH "
            "in the environment or a .env file (see arb/README.md)"
        )
    return key_id, Path(key_path).read_bytes()
