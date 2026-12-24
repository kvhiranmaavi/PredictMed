"""AES-GCM credential storage and generic HTTPS JSON healthcare-feed connector."""
import base64
import ipaddress
import json
import os
import socket
from urllib.parse import urlparse

import httpx
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class IntegrationError(RuntimeError):
    pass


def _key() -> bytes:
    configured = os.getenv("PREDICTMED_INTEGRATION_ENCRYPTION_KEY", "").strip()
    if not configured:
        raise IntegrationError("Set PREDICTMED_INTEGRATION_ENCRYPTION_KEY to a base64-encoded 32-byte key")
    try:
        decoded = base64.urlsafe_b64decode(configured + "=" * (-len(configured) % 4))
    except Exception as exc:
        raise IntegrationError("Integration encryption key is not valid base64") from exc
    if len(decoded) != 32:
        raise IntegrationError("Integration encryption key must decode to exactly 32 bytes")
    return decoded


def encrypt_credential(value: str | None) -> bytes | None:
    if value is None or not value:
        return None
    nonce = os.urandom(12)
    ciphertext = AESGCM(_key()).encrypt(nonce, value.encode("utf-8"), b"predictmed-data-source-v1")
    return nonce + ciphertext


def decrypt_credential(encrypted: bytes | None) -> str | None:
    if encrypted is None:
        return None
    try:
        return AESGCM(_key()).decrypt(encrypted[:12], encrypted[12:], b"predictmed-data-source-v1").decode("utf-8")
    except IntegrationError:
        raise
    except Exception as exc:
        raise IntegrationError("Stored integration credential could not be decrypted") from exc


def validate_url(value: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
        raise IntegrationError("External source URL must be an HTTPS URL without embedded credentials or fragments")
    if len(value) > 2048:
        raise IntegrationError("External source URL exceeds 2048 characters")
    host = parsed.hostname.casefold()
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".local"):
        raise IntegrationError("Local and link-local source URLs are blocked")
    try:
        ip = ipaddress.ip_address(host)
        if not ip.is_global:
            raise IntegrationError("Private or reserved source IP addresses are blocked")
    except ValueError:
        pass
    return value.rstrip("/")


def _check_public_dns(host: str, port: int) -> None:
    try:
        addresses = {item[4][0] for item in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    except OSError as exc:
        raise IntegrationError("Source hostname could not be resolved") from exc
    if not addresses or any(not ipaddress.ip_address(address).is_global for address in addresses):
        raise IntegrationError("Source hostname resolves to a private or reserved address")


async def request_json(url: str, token: str | None) -> object:
    safe_url = validate_url(url)
    parsed = urlparse(safe_url)
    _check_public_dns(parsed.hostname or "", parsed.port or 443)
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(12.0), follow_redirects=False) as client:
            response = await client.get(safe_url, headers=headers)
    except httpx.HTTPError as exc:
        raise IntegrationError("External source connection failed") from exc
    if not 200 <= response.status_code < 300:
        raise IntegrationError(f"External source returned HTTP {response.status_code}")
    if len(response.content) > 20 * 1024 * 1024:
        raise IntegrationError("External source response exceeds the 20 MiB limit")
    try:
        return response.json()
    except ValueError as exc:
        raise IntegrationError("External source response must be JSON") from exc
