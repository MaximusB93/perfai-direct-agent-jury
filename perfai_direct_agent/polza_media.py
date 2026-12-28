"""Polza AI raster image and short MP4 video generation with SSRF checks and safe fallbacks."""

from __future__ import annotations

import base64
import inspect
import ipaddress
import json
import os
import socket
import ssl
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

import httpcore
import httpx

POLZA_IMAGE_URL = "https://polza.ai/api/v1/images/generations"
POLZA_VIDEO_URL = "https://polza.ai/api/v1/videos/generations"
DEFAULT_IMAGE_MODEL = "black-forest-labs/flux-1-schnell"
DEFAULT_VIDEO_MODEL = "kwaivgi/kling-v2-master"

MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_INLINE_IMAGE_BYTES = 1 * 1024 * 1024  # 1 MB inline data URL guard for chat envelopes
MAX_VIDEO_BYTES = 20 * 1024 * 1024  # 20 MB
MAX_INLINE_VIDEO_BYTES = 2 * 1024 * 1024  # 2 MB inline data URL guard for chat envelopes
IMAGE_TIMEOUT_SEC = 20.0
VIDEO_TIMEOUT_SEC = 30.0
DOWNLOAD_TIMEOUT_SEC = 10.0


def resolve_polza_media_key(execution: dict[str, Any] | None = None) -> str:
    """Resolve dedicated Polza media key without reusing unrelated voice or user secrets."""
    if isinstance(execution, dict):
        injected = str(execution.get("media_polza_key") or "").strip()
        if injected:
            return injected
    return (
        os.getenv("PORTAL_AI_MEDIA_POLZA_KEY", "").strip()
        or os.getenv("PORTAL_POLZA_MEDIA_KEY", "").strip()
    )


def _is_public_ip(ip_str: str) -> bool:
    raw = str(ip_str or "").strip()
    if not raw or "%" in raw:
        return False
    try:
        addr = ipaddress.ip_address(raw)
    except ValueError:
        return False
    if (
        getattr(addr, "ipv4_mapped", None) is not None
        or getattr(addr, "sixtofour", None) is not None
        or getattr(addr, "teredo", None) is not None
    ):
        return False
    return bool(addr.is_global) and not (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    )


def _resolve_public_ips(
    host: str,
    port: int,
    resolve_host: Callable[[str], list[str]] | None = None,
) -> list[str]:
    if resolve_host is not None:
        ips = list(dict.fromkeys(str(ip).strip() for ip in (resolve_host(host) or []) if str(ip).strip()))
    else:
        try:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError:
            raise ValueError("media_download_failed") from None
        ips = list(dict.fromkeys(info[4][0] for info in infos if info and len(info) >= 5 and info[4]))
    if not ips or not all(_is_public_ip(ip) for ip in ips):
        raise ValueError("media_url_private_ip")
    return sorted(ips, key=lambda a: (ipaddress.ip_address(a).version != 4, a))


class _PinnedPublicSyncBackend(httpcore.SyncBackend):
    """Pin DNS resolution to validated public IPs on every TCP connect (prevents DNS rebinding)."""

    def __init__(self, resolve_host: Callable[[str], list[str]] | None = None) -> None:
        self._resolve_host = resolve_host

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        addresses = _resolve_public_ips(str(host), int(port), self._resolve_host)[:4]
        last_exc: Exception | None = None
        budget = float(timeout) if timeout is not None else 5.0
        deadline = time.monotonic() + max(0.5, budget)
        for index, address in enumerate(addresses):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            left = len(addresses) - index
            step_timeout = remaining if left == 1 else min(remaining, max(1.0, remaining / left))
            try:
                return super().connect_tcp(
                    address,
                    port,
                    timeout=step_timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except Exception as exc:
                last_exc = exc
        raise last_exc or ValueError("media_download_failed")


def _validate_media_url_sync(
    url: str,
    *,
    resolve_host: Callable[[str], list[str]] | None = None,
) -> tuple[str, list[str]]:
    raw = str(url or "").strip()
    if not raw or len(raw) > 2048:
        raise ValueError("media_url_invalid")
    parts = urlsplit(raw)
    if parts.scheme.lower() != "https" or not parts.hostname:
        raise ValueError("media_url_scheme_forbidden")
    if parts.username or parts.password:
        raise ValueError("media_url_userinfo_forbidden")
    host = parts.hostname.strip().lower().rstrip(".")
    if host in {"localhost", "metadata.google.internal"} or host.endswith((".local", ".internal")):
        raise ValueError("media_url_private_host")
    if "%" in host:
        raise ValueError("media_url_private_ip")

    try:
        ipaddress.ip_address(host)
    except ValueError:
        ips = _resolve_public_ips(host, parts.port or 443, resolve_host)
        return raw, ips

    if not _is_public_ip(host):
        raise ValueError("media_url_private_ip")
    return raw, [host]


def validate_media_url(
    url: str,
    *,
    resolve_host: Callable[[str], list[str]] | None = None,
) -> str:
    """Enforce strict HTTPS public-host URL policy before any outbound media fetch."""
    safe_url, _ = _validate_media_url_sync(url, resolve_host=resolve_host)
    return safe_url


def _detect_image_mime(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _is_mp4_bytes(data: bytes) -> bool:
    return len(data) >= 12 and data[4:8] == b"ftyp"


def _decode_b64_media(raw_b64: str, max_bytes: int) -> bytes:
    compact = str(raw_b64 or "").strip()
    if compact.startswith("data:") and "," in compact:
        compact = compact.split(",", 1)[1].strip()
    if len(compact) > (max_bytes * 4 // 3) + 16:
        raise ValueError("media_too_large")
    decoded = base64.b64decode(compact, validate=True)
    if not decoded or len(decoded) > max_bytes:
        raise ValueError("media_too_large")
    return decoded


async def _post_json(
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    *,
    timeout_sec: float,
    transport: Callable[..., Any] | None,
) -> tuple[int, dict[str, Any]]:
    if transport is not None:
        resp = transport(url=url, headers=headers, json_body=payload, timeout=timeout_sec)
        if inspect.isawaitable(resp):
            resp = await resp
        if isinstance(resp, tuple) and len(resp) == 2:
            status_code, body = int(resp[0]), resp[1]
            if isinstance(body, (bytes, bytearray)):
                return status_code, json.loads(body.decode("utf-8"))
            if isinstance(body, str):
                return status_code, json.loads(body)
            return status_code, body if isinstance(body, dict) else {}
        if hasattr(resp, "status_code"):
            status_code = int(resp.status_code)
            body = resp.json() if hasattr(resp, "json") else {}
            return status_code, body if isinstance(body, dict) else {}
        raise ValueError("media_transport_invalid")

    async with httpx.AsyncClient(timeout=timeout_sec, follow_redirects=False) as client:
        resp = await client.post(url, headers=headers, json=payload)
        return resp.status_code, resp.json()


def _download_pinned_sync(
    safe_url: str,
    *,
    max_bytes: int,
    pinned_ips: list[str],
) -> bytes:
    """Download HTTPS media with TCP connect pinned strictly to validated public IPs."""
    ctx = ssl.create_default_context()
    ctx.keylog_filename = None
    transport = httpx.HTTPTransport(verify=ctx, http1=True, http2=False, trust_env=False)
    transport._pool._network_backend = _PinnedPublicSyncBackend(resolve_host=lambda _h: pinned_ips)
    buf = bytearray()
    with httpx.Client(
        transport=transport,
        follow_redirects=False,
        trust_env=False,
        timeout=httpx.Timeout(DOWNLOAD_TIMEOUT_SEC, connect=min(5.0, DOWNLOAD_TIMEOUT_SEC)),
    ) as client:
        with client.stream("GET", safe_url) as resp:
            if resp.status_code < 200 or resp.status_code >= 300:
                raise ValueError("media_download_failed")
            declared = resp.headers.get("content-length")
            if declared and declared.isdigit() and int(declared) > max_bytes:
                raise ValueError("media_too_large")
            for chunk in resp.iter_bytes():
                buf.extend(chunk)
                if len(buf) > max_bytes:
                    raise ValueError("media_too_large")
    if not buf:
        raise ValueError("media_download_empty")
    return bytes(buf)


async def _download_public_media(
    url: str,
    *,
    max_bytes: int,
    resolve_host: Callable[[str], list[str]] | None,
    url_fetcher: Callable[..., Any] | None,
) -> tuple[str, bytes]:
    import asyncio

    safe_url, pinned_ips = await asyncio.to_thread(_validate_media_url_sync, url, resolve_host=resolve_host)
    if url_fetcher is not None:
        data = url_fetcher(url=safe_url, max_bytes=max_bytes, timeout=DOWNLOAD_TIMEOUT_SEC)
        if inspect.isawaitable(data):
            data = await data
        if not isinstance(data, (bytes, bytearray)) or not data:
            raise ValueError("media_download_empty")
        if len(data) > max_bytes:
            raise ValueError("media_too_large")
        return safe_url, bytes(data)

    raw_bytes = await asyncio.to_thread(
        _download_pinned_sync,
        safe_url,
        max_bytes=max_bytes,
        pinned_ips=pinned_ips,
    )
    return safe_url, raw_bytes


def _extract_first_media_entry(body: dict[str, Any]) -> tuple[str | None, str | None]:
    items = body.get("data")
    first = items[0] if isinstance(items, list) and items and isinstance(items[0], dict) else body
    b64 = first.get("b64_json") or first.get("image_b64") or first.get("video_b64")
    url = first.get("url") or first.get("video_url") or first.get("image_url")
    return (str(b64) if b64 else None), (str(url) if url else None)


async def generate_polza_image(
    *,
    prompt: str,
    api_key: str,
    size: str = "1024x1024",
    model: str = DEFAULT_IMAGE_MODEL,
    transport: Callable[..., Any] | None = None,
    url_fetcher: Callable[..., Any] | None = None,
    resolve_host: Callable[[str], list[str]] | None = None,
) -> dict[str, Any]:
    """Generate a raster banner via Polza AI with strict validation; never raises on fallback."""
    key = str(api_key or "").strip()
    if not key:
        return {"ok": False, "reason": "media_not_configured"}

    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "Accept": "application/json"}
    payload = {"model": model, "prompt": str(prompt or "")[:1200], "size": size, "n": 1}

    try:
        status, body = await _post_json(
            POLZA_IMAGE_URL, headers, payload, timeout_sec=IMAGE_TIMEOUT_SEC, transport=transport
        )
        if status < 200 or status >= 300:
            return {"ok": False, "reason": "media_provider_error"}
        b64_raw, url_raw = _extract_first_media_entry(body)
        raw_bytes: bytes
        safe_url: str | None = None
        if b64_raw:
            raw_bytes = _decode_b64_media(b64_raw, MAX_IMAGE_BYTES)
        elif url_raw:
            safe_url, raw_bytes = await _download_public_media(
                url_raw, max_bytes=MAX_IMAGE_BYTES, resolve_host=resolve_host, url_fetcher=url_fetcher
            )
        else:
            return {"ok": False, "reason": "media_invalid_response"}

        mime = _detect_image_mime(raw_bytes)
        if not mime:
            return {"ok": False, "reason": "media_invalid_format"}

        ext = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}[mime]
        b64_clean = base64.b64encode(raw_bytes).decode("ascii") if len(raw_bytes) <= MAX_INLINE_IMAGE_BYTES else None
        data_url = f"data:{mime};base64,{b64_clean}" if b64_clean else None
        if not data_url and not safe_url:
            return {"ok": False, "reason": "media_too_large_inline"}

        return {
            "ok": True,
            "preview_kind": "raster_image",
            "filename": f"rsya_creative_ai.{ext}",
            "mime": mime,
            "size_bytes": len(raw_bytes),
            "data_url": data_url,
            "url": safe_url,
            "source": "polza_ai",
        }
    except ValueError as exc:
        code = str(exc)
        return {"ok": False, "reason": code if code.startswith("media_") else "media_validation_failed"}
    except Exception:
        return {"ok": False, "reason": "media_provider_error"}


async def generate_polza_video(
    *,
    prompt: str,
    api_key: str,
    duration_sec: int = 8,
    aspect_ratio: str = "9:16",
    model: str = DEFAULT_VIDEO_MODEL,
    transport: Callable[..., Any] | None = None,
    url_fetcher: Callable[..., Any] | None = None,
    resolve_host: Callable[[str], list[str]] | None = None,
) -> dict[str, Any]:
    """Generate a short MP4 video via Polza AI with strict validation; never raises on fallback."""
    key = str(api_key or "").strip()
    if not key:
        return {"ok": False, "reason": "media_not_configured"}

    clamped_sec = max(5, min(10, int(duration_sec or 8)))
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "Accept": "application/json"}
    payload = {
        "model": model,
        "prompt": str(prompt or "")[:1200],
        "duration": clamped_sec,
        "aspect_ratio": aspect_ratio,
    }

    try:
        status, body = await _post_json(
            POLZA_VIDEO_URL, headers, payload, timeout_sec=VIDEO_TIMEOUT_SEC, transport=transport
        )
        if status < 200 or status >= 300:
            return {"ok": False, "reason": "media_provider_error"}
        b64_raw, url_raw = _extract_first_media_entry(body)
        safe_url: str | None = None
        if b64_raw:
            raw_bytes = _decode_b64_media(b64_raw, MAX_VIDEO_BYTES)
        elif url_raw:
            safe_url, raw_bytes = await _download_public_media(
                url_raw, max_bytes=MAX_VIDEO_BYTES, resolve_host=resolve_host, url_fetcher=url_fetcher
            )
        else:
            return {"ok": False, "reason": "media_invalid_response"}

        if not _is_mp4_bytes(raw_bytes):
            return {"ok": False, "reason": "media_invalid_format"}

        b64_clean = base64.b64encode(raw_bytes).decode("ascii") if len(raw_bytes) <= MAX_INLINE_VIDEO_BYTES else None
        data_url = f"data:video/mp4;base64,{b64_clean}" if b64_clean else None
        if not data_url and not safe_url:
            return {"ok": False, "reason": "media_too_large_inline"}

        return {
            "ok": True,
            "preview_kind": "video_mp4",
            "filename": f"rsya_video_{clamped_sec}s.mp4",
            "mime": "video/mp4",
            "size_bytes": len(raw_bytes),
            "duration_sec": clamped_sec,
            "data_url": data_url,
            "url": safe_url,
            "source": "polza_ai",
        }
    except ValueError as exc:
        code = str(exc)
        return {"ok": False, "reason": code if code.startswith("media_") else "media_validation_failed"}
    except Exception:
        return {"ok": False, "reason": "media_provider_error"}
