"""Polza AI raster image and short MP4 video generation via /api/v1/media with fallbacks."""

from __future__ import annotations

import asyncio
import base64
import inspect
import ipaddress
import json
import os
import re
import socket
import ssl
import time
from collections.abc import Callable, Sequence
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpcore
import httpx

POLZA_MEDIA_URL = "https://polza.ai/api/v1/media"
POLZA_IMAGE_URL = POLZA_MEDIA_URL
POLZA_VIDEO_URL = POLZA_MEDIA_URL

DEFAULT_IMAGE_MODEL = "google/gemini-nano-banana-3"
DEFAULT_IMAGE_FALLBACK_MODELS: tuple[str, ...] = (
    "bytedance/seedream-5-5",
    "black-forest-labs/flux-3-image-klein",
)
DEFAULT_VIDEO_MODEL = "google/veo-3.1-lite"
DEFAULT_VIDEO_FALLBACK_MODELS: tuple[str, ...] = (
    "grok-imagine-video-1-5",
    "bytedance/seedance-2-mini",
)

MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_INLINE_IMAGE_BYTES = 2 * 1024 * 1024  # 2 MB inline data URL guard for PRIVATE_HTML_CSP compatibility
MAX_VIDEO_BYTES = 20 * 1024 * 1024  # 20 MB
MAX_INLINE_VIDEO_BYTES = 2 * 1024 * 1024  # 2 MB inline data URL guard for chat envelopes

IMAGE_REQUEST_TIMEOUT_SEC = 20.0
IMAGE_PRIMARY_ATTEMPT_SEC = 55.0
IMAGE_FALLBACK_ATTEMPT_SEC = 35.0
IMAGE_TIMEOUT_SEC = 25.0
IMAGE_TOTAL_TIMEOUT_SEC = 95.0
IMAGE_POLL_INTERVAL_SEC = 1.5

VIDEO_REQUEST_TIMEOUT_SEC = 20.0
VIDEO_PRIMARY_ATTEMPT_SEC = 55.0
VIDEO_FALLBACK_ATTEMPT_SEC = 30.0
VIDEO_TOTAL_TIMEOUT_SEC = 105.0
VIDEO_TIMEOUT_SEC = VIDEO_TOTAL_TIMEOUT_SEC
VIDEO_POLL_INTERVAL_SEC = 3.0

DOWNLOAD_TIMEOUT_SEC = 10.0
MAX_MEDIA_REDIRECTS = 3

# Verified Polza unit prices (RUB) used ONLY when a completed generation omits cost in JSON.
MEDIA_ESTIMATED_COST_RUB: dict[str, str] = {
    "google/gemini-nano-banana-3": "3.00",
    "bytedance/seedream-5-5": "2.50",
    "black-forest-labs/flux-3-image-klein": "1.50",
    "google/veo-3.1-lite": "15.00",
    "grok-imagine-video-1-5": "15.00",
    "bytedance/seedance-2-mini": "12.00",
}

FATAL_HTTP_STATUSES = frozenset({401, 402, 403})
REDIRECT_HTTP_STATUSES = frozenset({301, 302, 303, 307, 308})
FAILED_JOB_STATUSES = frozenset({"failed", "error", "cancelled", "canceled"})
JOB_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
ALLOWED_IMAGE_RESOLUTIONS = frozenset({"1K", "1.5K", "2K", "4K"})

_SIZE_TO_ASPECT_RATIO: dict[str, str] = {
    "1024x1024": "1:1",
    "1280x720": "16:9",
    "1920x1080": "16:9",
    "1080x1440": "3:4",
    "1080x1920": "9:16",
    "720x1280": "9:16",
}


def _parse_model_list(raw: str | Sequence[str] | None) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        items = raw.split(",")
    else:
        items = [str(item) for item in raw]
    return [item.strip() for item in items if item and item.strip()]


def resolve_media_model_chain(
    kind: str,
    model: str | None = None,
    fallback_models: Sequence[str] | None = None,
) -> tuple[str, ...]:
    """Return deduplicated primary + fallback Polza AI media model IDs for image or video."""
    norm_kind = str(kind or "").strip().lower()
    if norm_kind == "image":
        primary_env = "PORTAL_AI_IMAGE_MODEL"
        fallback_env = "PORTAL_AI_IMAGE_FALLBACK_MODELS"
        default_primary = DEFAULT_IMAGE_MODEL
        default_fallbacks = DEFAULT_IMAGE_FALLBACK_MODELS
    elif norm_kind == "video":
        primary_env = "PORTAL_AI_VIDEO_MODEL"
        fallback_env = "PORTAL_AI_VIDEO_FALLBACK_MODELS"
        default_primary = DEFAULT_VIDEO_MODEL
        default_fallbacks = DEFAULT_VIDEO_FALLBACK_MODELS
    else:
        raise ValueError(f"Unsupported media kind: {kind!r}")

    primary = str(model or "").strip() or os.getenv(primary_env, "").strip() or default_primary
    if fallback_models is not None:
        fallbacks = _parse_model_list(fallback_models)
    else:
        env_fallbacks = os.getenv(fallback_env, "").strip()
        fallbacks = _parse_model_list(env_fallbacks) if env_fallbacks else list(default_fallbacks)
    return tuple(dict.fromkeys([primary, *fallbacks]))


def _size_to_aspect_ratio(size: str, aspect_ratio: str | None = None) -> str:
    explicit = str(aspect_ratio or "").strip()
    if explicit:
        return explicit
    norm = str(size or "").strip().lower().replace("×", "x")
    return _SIZE_TO_ASPECT_RATIO.get(norm, "1:1")


def _build_image_input(
    model_id: str,
    *,
    prompt: str,
    aspect_ratio: str,
    image_resolution: str = "1K",
) -> dict[str, Any]:
    norm_model = str(model_id or "").strip().lower()
    res = str(image_resolution or "1K").strip()
    if res not in ALLOWED_IMAGE_RESOLUTIONS:
        res = "1K"
    ratio = str(aspect_ratio or "1:1").strip() or "1:1"
    base: dict[str, Any] = {
        "prompt": str(prompt or "")[:1200],
        "aspect_ratio": ratio,
        "output_format": "png",
    }
    if norm_model.startswith("google/"):
        base["image_resolution"] = res
    return base


def _build_video_input(
    model_id: str,
    *,
    prompt: str,
    duration_sec: int,
    aspect_ratio: str,
) -> dict[str, Any]:
    norm_model = str(model_id or "").strip().lower()
    raw_prompt = str(prompt or "")[:1200]
    ratio = str(aspect_ratio or "9:16").strip()

    if norm_model == "google/veo-3.1-lite":
        clamped = max(4, min(8, int(duration_sec or 8)))
        snapped = min((4, 6, 8), key=lambda v: (abs(v - clamped), -v))
        veo_ratio = ratio if ratio in {"16:9", "9:16", "Auto"} else "Auto"
        return {
            "prompt": raw_prompt,
            "duration": snapped,
            "aspect_ratio": veo_ratio,
            "resolution": "720p",
            "generation_type": "TEXT_2_VIDEO",
        }
    if norm_model == "grok-imagine-video-1-5":
        clamped = max(1, min(15, int(duration_sec or 8)))
        grok_ratio = ratio if ratio in {"1:1", "16:9", "9:16", "3:2", "2:3", "auto"} else "auto"
        return {
            "prompt": raw_prompt,
            "duration": clamped,
            "aspect_ratio": grok_ratio,
            "resolution": "720p",
        }
    if norm_model == "bytedance/seedance-2-mini":
        clamped = max(4, min(15, int(duration_sec or 8)))
        sd_ratio = ratio if ratio in {"16:9", "4:3", "1:1", "3:4", "9:16", "21:9", "auto"} else "auto"
        return {
            "prompt": raw_prompt,
            "duration": clamped,
            "aspect_ratio": sd_ratio,
            "resolution": "720p",
            "generate_audio": "false",
        }
    if norm_model == "kling/v3":
        clamped = max(3, min(15, int(duration_sec or 8)))
        kling_ratio = ratio if ratio in {"16:9", "9:16", "1:1"} else "9:16"
        return {
            "prompt": raw_prompt,
            "duration": clamped,
            "aspect_ratio": kling_ratio,
            "mode": "std",
            "sound": "false",
        }

    clamped = max(5, min(10, int(duration_sec or 8)))
    return {
        "prompt": raw_prompt,
        "duration": clamped,
        "aspect_ratio": ratio or "9:16",
        "resolution": "720p",
    }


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


def _compress_image_for_inline(raw_bytes: bytes, mime: str, max_bytes: int) -> tuple[bytes, str] | None:
    """Best-effort resize/re-encode for oversized raster images so they stay inline under CSP."""
    try:
        from io import BytesIO

        from PIL import Image
    except ImportError:
        return None
    try:
        with Image.open(BytesIO(raw_bytes)) as img:
            if img.width * img.height > 25_000_000:
                return None
            if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                rgba = img.convert("RGBA")
                bg = Image.new("RGB", rgba.size, (255, 255, 255))
                bg.paste(rgba, mask=rgba.split()[-1])
                work = bg
            else:
                work = img.convert("RGB")
            if max(work.size) > 1440:
                work.thumbnail((1440, 1440))
            for quality in (84, 72, 60):
                buf = BytesIO()
                work.save(buf, format="JPEG", quality=quality, optimize=True)
                encoded = buf.getvalue()
                if len(encoded) <= max_bytes:
                    return encoded, "image/jpeg"
    except Exception:
        return None
    return None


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


def _transport_accepts_method(transport: Callable[..., Any]) -> bool:
    try:
        sig = inspect.signature(transport)
    except (TypeError, ValueError):
        return False
    for param in sig.parameters.values():
        if param.kind == inspect.Parameter.VAR_KEYWORD or param.name == "method":
            return True
    return False


async def _request_json(
    method: str,
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any] | None,
    *,
    timeout_sec: float,
    transport: Callable[..., Any] | None,
) -> tuple[int, dict[str, Any]]:
    if transport is not None:
        kwargs: dict[str, Any] = {
            "url": url,
            "headers": headers,
            "json_body": payload,
            "timeout": timeout_sec,
        }
        if _transport_accepts_method(transport):
            kwargs["method"] = method
        resp = transport(**kwargs)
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
        if method.upper() == "GET":
            resp = await client.get(url, headers=headers)
        else:
            resp = await client.post(url, headers=headers, json=payload)
        parsed = resp.json() if resp.content else {}
        return resp.status_code, parsed if isinstance(parsed, dict) else {}


def _download_pinned_sync(
    safe_url: str,
    *,
    max_bytes: int,
    pinned_ips: list[str],
    resolve_host: Callable[[str], list[str]] | None = None,
) -> tuple[str, bytes]:
    """Download HTTPS media with SSRF-safe redirects and TCP pinned to validated public IPs."""
    current_url = safe_url
    current_ips = pinned_ips
    deadline = time.monotonic() + DOWNLOAD_TIMEOUT_SEC
    ctx = ssl.create_default_context()
    ctx.keylog_filename = None

    for hop in range(MAX_MEDIA_REDIRECTS + 1):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError("media_timeout")
        transport = httpx.HTTPTransport(verify=ctx, http1=True, http2=False, trust_env=False)
        transport._pool._network_backend = _PinnedPublicSyncBackend(resolve_host=lambda _h, ips=current_ips: ips)
        buf = bytearray()
        with httpx.Client(
            transport=transport,
            follow_redirects=False,
            trust_env=False,
            timeout=httpx.Timeout(remaining, connect=min(5.0, remaining)),
        ) as client:
            with client.stream("GET", current_url) as resp:
                if resp.status_code in REDIRECT_HTTP_STATUSES:
                    if hop >= MAX_MEDIA_REDIRECTS:
                        raise ValueError("media_download_failed")
                    location = str(resp.headers.get("location") or "").strip()
                    if not location:
                        raise ValueError("media_download_failed")
                    next_url = urljoin(current_url, location)
                    current_url, current_ips = _validate_media_url_sync(next_url, resolve_host=resolve_host)
                    continue
                if resp.status_code < 200 or resp.status_code >= 300:
                    raise ValueError("media_download_failed")
                declared = resp.headers.get("content-length")
                if declared and declared.isdigit() and int(declared) > max_bytes:
                    raise ValueError("media_too_large")
                for chunk in resp.iter_bytes():
                    if time.monotonic() >= deadline:
                        raise ValueError("media_timeout")
                    buf.extend(chunk)
                    if len(buf) > max_bytes:
                        raise ValueError("media_too_large")
        if not buf:
            raise ValueError("media_download_empty")
        return current_url, bytes(buf)

    raise ValueError("media_download_failed")


async def _download_public_media(
    url: str,
    *,
    max_bytes: int,
    resolve_host: Callable[[str], list[str]] | None,
    url_fetcher: Callable[..., Any] | None,
) -> tuple[str, bytes]:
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

    return await asyncio.to_thread(
        _download_pinned_sync,
        safe_url,
        max_bytes=max_bytes,
        pinned_ips=pinned_ips,
        resolve_host=resolve_host,
    )


def _extract_entry_from_dict(entry: dict[str, Any]) -> tuple[str | None, str | None]:
    b64 = entry.get("b64_json") or entry.get("image_b64") or entry.get("video_b64")
    url = (
        entry.get("url")
        or entry.get("video_url")
        or entry.get("image_url")
        or entry.get("file_url")
        or entry.get("media_url")
        or entry.get("output_url")
    )
    if not url:
        urls = entry.get("urls")
        if isinstance(urls, list) and urls and isinstance(urls[0], str):
            url = urls[0]
    b64_str = str(b64).strip() if isinstance(b64, str) and b64.strip() else None
    url_str = str(url).strip() if isinstance(url, str) and url.strip() else None
    return b64_str, url_str


_MEDIA_CONTAINER_KEYS = ("data", "result", "output", "images", "videos", "media", "files")


def _extract_first_media_entry(body: Any, _depth: int = 0) -> tuple[str | None, str | None]:
    if _depth > 4:
        return None, None
    if isinstance(body, str):
        cand = body.strip()
        if cand.startswith(("https://", "http://")):
            return None, cand
        if cand.startswith("data:"):
            return cand, None
        return None, None
    if isinstance(body, list):
        for item in body[:8]:
            pair = _extract_first_media_entry(item, _depth + 1)
            if pair[0] or pair[1]:
                return pair
        return None, None
    if not isinstance(body, dict):
        return None, None

    direct = _extract_entry_from_dict(body)
    if direct[0] or direct[1]:
        return direct

    for key in _MEDIA_CONTAINER_KEYS:
        if key in body and body[key] is not None:
            pair = _extract_first_media_entry(body[key], _depth + 1)
            if pair[0] or pair[1]:
                return pair

    return None, None


def _parse_cost_rub(raw: Any) -> str | None:
    if raw is None or isinstance(raw, bool):
        return None
    try:
        dec = Decimal(str(raw).strip())
    except (InvalidOperation, ValueError, TypeError):
        return None
    if not dec.is_finite() or dec < 0 or dec > Decimal("100000"):
        return None
    text = format(dec, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _extract_media_cost_rub(body: dict[str, Any]) -> str | None:
    if not isinstance(body, dict):
        return None
    candidates: list[Any] = []
    for key in ("usage", "billing"):
        nested = body.get(key)
        if isinstance(nested, dict):
            candidates.extend([nested.get("cost_rub"), nested.get("cost"), nested.get("price_rub")])
    candidates.extend([body.get("cost_rub"), body.get("cost"), body.get("price_rub")])
    for container_key in ("data", "result"):
        nested = body.get(container_key)
        if isinstance(nested, dict):
            candidates.extend([nested.get("cost_rub"), nested.get("cost"), nested.get("price_rub")])
    for cand in candidates:
        parsed = _parse_cost_rub(cand)
        if parsed is not None:
            return parsed
    return None


def _resolve_media_cost(model_id: str, body: dict[str, Any]) -> tuple[str | None, str]:
    extracted = _extract_media_cost_rub(body)
    if extracted is not None:
        return extracted, "provider"
    catalog = MEDIA_ESTIMATED_COST_RUB.get(str(model_id or "").strip().lower())
    if catalog is not None:
        return catalog, "catalog_estimate"
    return None, "unknown"


def _is_valid_job_id(job_id: str) -> bool:
    return bool(job_id) and ".." not in job_id and bool(JOB_ID_RE.fullmatch(job_id))


async def _run_polza_media_attempt(
    *,
    headers: dict[str, str],
    model_id: str,
    model_input: dict[str, Any],
    async_mode: bool,
    request_timeout_sec: float,
    attempt_deadline: float,
    poll_interval_sec: float,
    transport: Callable[..., Any] | None,
) -> dict[str, Any]:
    """Submit a media generation task to Polza /api/v1/media and poll if async/pending."""
    payload: dict[str, Any] = {"model": model_id, "input": model_input}
    if async_mode:
        payload["async"] = True

    remaining = attempt_deadline - time.monotonic()
    if remaining <= 0:
        return {"ok": False, "reason": "media_timeout", "stop_chain": False}

    try:
        status, body = await _request_json(
            "POST",
            POLZA_MEDIA_URL,
            headers,
            payload,
            timeout_sec=min(request_timeout_sec, remaining),
            transport=transport,
        )
    except (httpx.TimeoutException, TimeoutError):
        return {"ok": False, "reason": "media_timeout", "stop_chain": False}
    if status in FATAL_HTTP_STATUSES:
        return {"ok": False, "reason": "media_provider_error", "stop_chain": True}
    if status < 200 or status >= 300:
        return {"ok": False, "reason": "media_provider_error", "stop_chain": False}

    job_status = str(body.get("status") or "").strip().lower()
    if job_status in FAILED_JOB_STATUSES:
        return {"ok": False, "reason": "media_provider_error", "stop_chain": False}

    job_id = str(body.get("id") or "").strip()
    b64_raw, url_raw = _extract_first_media_entry(body)
    if b64_raw or url_raw:
        cost_rub, cost_source = _resolve_media_cost(model_id, body)
        return {
            "ok": True,
            "b64_raw": b64_raw,
            "url_raw": url_raw,
            "request_id": job_id or None,
            "cost_rub": cost_rub,
            "cost_source": cost_source,
        }

    if not job_id or not _is_valid_job_id(job_id):
        return {"ok": False, "reason": "media_invalid_response", "stop_chain": False}

    poll_url = f"{POLZA_MEDIA_URL}/{job_id}"
    while True:
        remaining = attempt_deadline - time.monotonic()
        if remaining <= 0:
            return {"ok": False, "reason": "media_timeout", "stop_chain": False}
        sleep_sec = min(max(0.0, poll_interval_sec), remaining)
        if sleep_sec > 0:
            await asyncio.sleep(sleep_sec)
        remaining = attempt_deadline - time.monotonic()
        if remaining <= 0:
            return {"ok": False, "reason": "media_timeout", "stop_chain": False}

        try:
            poll_status, poll_body = await _request_json(
                "GET",
                poll_url,
                headers,
                None,
                timeout_sec=min(request_timeout_sec, remaining),
                transport=transport,
            )
        except (httpx.TimeoutException, TimeoutError):
            return {"ok": False, "reason": "media_timeout", "stop_chain": False}
        if poll_status in FATAL_HTTP_STATUSES:
            return {"ok": False, "reason": "media_provider_error", "stop_chain": True}
        if poll_status < 200 or poll_status >= 300:
            return {"ok": False, "reason": "media_provider_error", "stop_chain": False}

        cur_status = str(poll_body.get("status") or "").strip().lower()
        if cur_status in FAILED_JOB_STATUSES:
            return {"ok": False, "reason": "media_provider_error", "stop_chain": False}

        b64_raw, url_raw = _extract_first_media_entry(poll_body)
        if b64_raw or url_raw:
            cost_rub, cost_source = _resolve_media_cost(model_id, poll_body)
            return {
                "ok": True,
                "b64_raw": b64_raw,
                "url_raw": url_raw,
                "request_id": job_id,
                "cost_rub": cost_rub,
                "cost_source": cost_source,
            }


async def generate_polza_image(
    *,
    prompt: str,
    api_key: str,
    size: str = "1024x1024",
    aspect_ratio: str | None = None,
    image_resolution: str = "1K",
    model: str | None = None,
    fallback_models: Sequence[str] | None = None,
    poll_interval_sec: float | None = None,
    total_timeout_sec: float | None = None,
    transport: Callable[..., Any] | None = None,
    url_fetcher: Callable[..., Any] | None = None,
    resolve_host: Callable[[str], list[str]] | None = None,
) -> dict[str, Any]:
    """Generate a raster banner via Polza AI /api/v1/media with fallback models and SSRF checks."""
    key = str(api_key or "").strip()
    if not key:
        return {"ok": False, "reason": "media_not_configured"}

    models = resolve_media_model_chain("image", model=model, fallback_models=fallback_models)
    ratio = _size_to_aspect_ratio(size, aspect_ratio)
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "Accept": "application/json"}
    interval = IMAGE_POLL_INTERVAL_SEC if poll_interval_sec is None else max(0.0, float(poll_interval_sec))
    total_budget = IMAGE_TOTAL_TIMEOUT_SEC if total_timeout_sec is None else max(0.5, float(total_timeout_sec))
    total_deadline = time.monotonic() + total_budget

    attempted: list[str] = []
    provider_costs: list[dict[str, Any]] = []
    last_reason = "media_provider_error"

    for idx, model_id in enumerate(models):
        remaining = total_deadline - time.monotonic()
        if remaining <= 0:
            last_reason = "media_timeout"
            break
        attempted.append(model_id)
        attempt_cap = IMAGE_PRIMARY_ATTEMPT_SEC if idx == 0 else IMAGE_FALLBACK_ATTEMPT_SEC
        attempt_deadline = min(total_deadline, time.monotonic() + attempt_cap)
        model_input = _build_image_input(
            model_id,
            prompt=prompt,
            aspect_ratio=ratio,
            image_resolution=image_resolution,
        )
        try:
            attempt = await _run_polza_media_attempt(
                headers=headers,
                model_id=model_id,
                model_input=model_input,
                async_mode=True,
                request_timeout_sec=IMAGE_REQUEST_TIMEOUT_SEC,
                attempt_deadline=attempt_deadline,
                poll_interval_sec=interval,
                transport=transport,
            )
            if not attempt.get("ok"):
                last_reason = str(attempt.get("reason") or "media_provider_error")
                if attempt.get("stop_chain"):
                    break
                continue

            cost_rub = attempt.get("cost_rub")
            cost_source = str(attempt.get("cost_source") or "unknown")
            request_id = attempt.get("request_id")
            if cost_rub is not None:
                provider_costs.append({
                    "model": model_id,
                    "cost_rub": cost_rub,
                    "cost_source": cost_source,
                    "request_id": request_id,
                })

            b64_raw = attempt.get("b64_raw")
            url_raw = attempt.get("url_raw")
            safe_url: str | None = None
            if b64_raw:
                raw_bytes = _decode_b64_media(b64_raw, MAX_IMAGE_BYTES)
            elif url_raw:
                safe_url, raw_bytes = await _download_public_media(
                    url_raw, max_bytes=MAX_IMAGE_BYTES, resolve_host=resolve_host, url_fetcher=url_fetcher
                )
            else:
                last_reason = "media_invalid_response"
                continue

            mime = _detect_image_mime(raw_bytes)
            if not mime:
                last_reason = "media_invalid_format"
                continue

            if len(raw_bytes) > MAX_INLINE_IMAGE_BYTES:
                compressed = _compress_image_for_inline(raw_bytes, mime, MAX_INLINE_IMAGE_BYTES)
                if compressed is not None:
                    raw_bytes, mime = compressed

            ext = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}[mime]
            b64_clean = base64.b64encode(raw_bytes).decode("ascii") if len(raw_bytes) <= MAX_INLINE_IMAGE_BYTES else None
            data_url = f"data:{mime};base64,{b64_clean}" if b64_clean else None
            if not data_url and not safe_url:
                last_reason = "media_too_large_inline"
                continue

            return {
                "ok": True,
                "preview_kind": "raster_image",
                "filename": f"rsya_creative_ai.{ext}",
                "mime": mime,
                "size_bytes": len(raw_bytes),
                "aspect_ratio": ratio,
                "data_url": data_url,
                "url": safe_url,
                "source": "polza_ai",
                "model": model_id,
                "used_fallback": idx > 0,
                "attempted_models": attempted,
                "request_id": request_id,
                "cost_rub": cost_rub,
                "cost_source": cost_source,
                "provider_costs": provider_costs,
            }
        except ValueError as exc:
            code = str(exc)
            last_reason = code if code.startswith("media_") else "media_validation_failed"
            continue
        except (httpx.TimeoutException, TimeoutError):
            last_reason = "media_timeout"
            continue
        except Exception:
            last_reason = "media_provider_error"
            continue

    return {
        "ok": False,
        "reason": last_reason,
        "attempted_models": attempted,
        "provider_costs": provider_costs,
    }


async def generate_polza_video(
    *,
    prompt: str,
    api_key: str,
    duration_sec: int = 8,
    aspect_ratio: str = "9:16",
    model: str | None = None,
    fallback_models: Sequence[str] | None = None,
    poll_interval_sec: float | None = None,
    total_timeout_sec: float | None = None,
    transport: Callable[..., Any] | None = None,
    url_fetcher: Callable[..., Any] | None = None,
    resolve_host: Callable[[str], list[str]] | None = None,
) -> dict[str, Any]:
    """Generate a short MP4 video via Polza AI async /api/v1/media with fallback models."""
    key = str(api_key or "").strip()
    if not key:
        return {"ok": False, "reason": "media_not_configured"}

    models = resolve_media_model_chain("video", model=model, fallback_models=fallback_models)
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "Accept": "application/json"}
    interval = VIDEO_POLL_INTERVAL_SEC if poll_interval_sec is None else max(0.0, float(poll_interval_sec))
    total_budget = VIDEO_TOTAL_TIMEOUT_SEC if total_timeout_sec is None else max(0.5, float(total_timeout_sec))
    total_deadline = time.monotonic() + total_budget

    attempted: list[str] = []
    provider_costs: list[dict[str, Any]] = []
    last_reason = "media_provider_error"

    for idx, model_id in enumerate(models):
        remaining = total_deadline - time.monotonic()
        if remaining <= 0:
            last_reason = "media_timeout"
            break
        attempted.append(model_id)
        attempt_cap = VIDEO_PRIMARY_ATTEMPT_SEC if idx == 0 else VIDEO_FALLBACK_ATTEMPT_SEC
        attempt_deadline = min(total_deadline, time.monotonic() + attempt_cap)
        model_input = _build_video_input(
            model_id,
            prompt=prompt,
            duration_sec=duration_sec,
            aspect_ratio=aspect_ratio,
        )
        effective_duration = int(model_input.get("duration") or max(4, min(15, int(duration_sec or 8))))

        try:
            attempt = await _run_polza_media_attempt(
                headers=headers,
                model_id=model_id,
                model_input=model_input,
                async_mode=True,
                request_timeout_sec=VIDEO_REQUEST_TIMEOUT_SEC,
                attempt_deadline=attempt_deadline,
                poll_interval_sec=interval,
                transport=transport,
            )
            if not attempt.get("ok"):
                last_reason = str(attempt.get("reason") or "media_provider_error")
                if attempt.get("stop_chain"):
                    break
                continue

            cost_rub = attempt.get("cost_rub")
            cost_source = str(attempt.get("cost_source") or "unknown")
            request_id = attempt.get("request_id")
            if cost_rub is not None:
                provider_costs.append({
                    "model": model_id,
                    "cost_rub": cost_rub,
                    "cost_source": cost_source,
                    "request_id": request_id,
                })

            b64_raw = attempt.get("b64_raw")
            url_raw = attempt.get("url_raw")
            safe_url: str | None = None
            if b64_raw:
                raw_bytes = _decode_b64_media(b64_raw, MAX_VIDEO_BYTES)
            elif url_raw:
                safe_url, raw_bytes = await _download_public_media(
                    url_raw, max_bytes=MAX_VIDEO_BYTES, resolve_host=resolve_host, url_fetcher=url_fetcher
                )
            else:
                last_reason = "media_invalid_response"
                continue

            if not _is_mp4_bytes(raw_bytes):
                last_reason = "media_invalid_format"
                continue

            b64_clean = base64.b64encode(raw_bytes).decode("ascii") if len(raw_bytes) <= MAX_INLINE_VIDEO_BYTES else None
            data_url = f"data:video/mp4;base64,{b64_clean}" if b64_clean else None
            if not data_url and not safe_url:
                last_reason = "media_too_large_inline"
                continue

            return {
                "ok": True,
                "preview_kind": "video_mp4",
                "filename": f"rsya_video_{effective_duration}s.mp4",
                "mime": "video/mp4",
                "size_bytes": len(raw_bytes),
                "duration_sec": effective_duration,
                "data_url": data_url,
                "url": safe_url,
                "source": "polza_ai",
                "model": model_id,
                "used_fallback": idx > 0,
                "attempted_models": attempted,
                "request_id": request_id,
                "cost_rub": cost_rub,
                "cost_source": cost_source,
                "provider_costs": provider_costs,
            }
        except ValueError as exc:
            code = str(exc)
            last_reason = code if code.startswith("media_") else "media_validation_failed"
            continue
        except (httpx.TimeoutException, TimeoutError):
            last_reason = "media_timeout"
            continue
        except Exception:
            last_reason = "media_provider_error"
            continue

    return {
        "ok": False,
        "reason": last_reason,
        "attempted_models": attempted,
        "provider_costs": provider_costs,
    }
