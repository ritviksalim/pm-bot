"""Kalshi API-key auth: RSA-PSS/SHA-256 over `timestamp + METHOD + path`
(path stripped of query params), base64 signature in KALSHI-ACCESS-* headers.
Scheme per docs.kalshi.com (accessed 2026-07-06)."""

import base64

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from arb.kalshi_auth import KalshiSigner, load_credentials


@pytest.fixture(scope="module")
def keypair():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    return key, pem


def _verify(public_key, signature_b64: str, message: str) -> None:
    public_key.verify(
        base64.b64decode(signature_b64),
        message.encode(),
        padding.PSS(mgf=padding.MGF1(hashes.SHA256()),
                    salt_length=padding.PSS.DIGEST_LENGTH),
        hashes.SHA256(),
    )


def test_headers_shape_and_signature_verifies(keypair):
    key, pem = keypair
    signer = KalshiSigner(key_id="my-key-id", private_key_pem=pem)
    headers = signer.headers("GET", "/trade-api/v2/portfolio/balance",
                             timestamp_ms=1234567890000)
    assert headers["KALSHI-ACCESS-KEY"] == "my-key-id"
    assert headers["KALSHI-ACCESS-TIMESTAMP"] == "1234567890000"
    _verify(key.public_key(), headers["KALSHI-ACCESS-SIGNATURE"],
            "1234567890000GET/trade-api/v2/portfolio/balance")


def test_query_params_stripped_from_signed_path(keypair):
    key, pem = keypair
    signer = KalshiSigner(key_id="k", private_key_pem=pem)
    headers = signer.headers("GET", "/trade-api/v2/markets?limit=100",
                             timestamp_ms=1000)
    _verify(key.public_key(), headers["KALSHI-ACCESS-SIGNATURE"],
            "1000GET/trade-api/v2/markets")


def test_ws_handshake_headers(keypair):
    key, pem = keypair
    signer = KalshiSigner(key_id="k", private_key_pem=pem)
    headers = signer.ws_headers(timestamp_ms=42)
    _verify(key.public_key(), headers["KALSHI-ACCESS-SIGNATURE"],
            "42GET/trade-api/ws/v2")


def test_load_credentials_from_env_and_file(tmp_path, keypair, monkeypatch):
    _, pem = keypair
    key_file = tmp_path / "kalshi.pem"
    key_file.write_bytes(pem)
    monkeypatch.setenv("KALSHI_API_KEY_ID", "abc-123")
    monkeypatch.setenv("KALSHI_PRIVATE_KEY_PATH", str(key_file))
    key_id, loaded_pem = load_credentials()
    assert key_id == "abc-123"
    assert loaded_pem == pem


def test_load_credentials_missing_raises(monkeypatch):
    monkeypatch.delenv("KALSHI_API_KEY_ID", raising=False)
    monkeypatch.delenv("KALSHI_PRIVATE_KEY_PATH", raising=False)
    with pytest.raises(SystemExit, match="KALSHI_API_KEY_ID"):
        load_credentials(dotenv_path="/nonexistent/.env")
