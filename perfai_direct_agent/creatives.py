"""Pure-stdlib SVG banner renderer (1:1, 16:9, 3:4) and 5-10s mute-safe RSYA video storyboard."""

from __future__ import annotations

import re
import textwrap
from typing import Any
from xml.sax.saxutils import escape as xml_escape

CREATIVE_FORMATS: dict[str, tuple[int, int]] = {
    "1:1": (1080, 1080),
    "16:9": (1280, 720),
    "3:4": (1080, 1440),
}

FORMAT_FILENAMES: dict[str, str] = {
    "1:1": "banner_1_1.svg",
    "16:9": "banner_16_9.svg",
    "3:4": "banner_3_4.svg",
}

DEFAULT_BRAND_COLORS: tuple[str, str, str] = ("#1E40AF", "#0F172A", "#F59E0B")
_HEX_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
SHORT_UPPER_WHITELIST = frozenset({"РФ", "ООО", "ИП", "ЕПК", "РСЯ", "НДС", "CPA", "ROI", "B2B", "B2C", "ТОП", "VIP", "ЭДО", "ГОСТ", "КП"})
CLICKBAIT_PATTERNS = (
    r"\bшок\b",
    r"\bсенсац\w*\b",
    r"\bвы не поверите\b",
    r"\bтолько сегодня\b",
    r"\bуспей(?:те)?\s+купить\b",
    r"\b100%\s*гаранти\w*\b",
    r"\bхаляв\w*\b",
)


def normalize_brand_colors(raw_colors: list[str] | tuple[str, ...] | None) -> list[str]:
    """Validate #RGB/#RRGGBB colors and pad to 3 normalized #RRGGBB hex strings."""
    normalized: list[str] = []
    for raw in raw_colors or []:
        candidate = str(raw or "").strip()
        if not _HEX_RE.match(candidate):
            continue
        if len(candidate) == 4:
            candidate = "#" + "".join(ch * 2 for ch in candidate[1:])
        upper = candidate.upper()
        if upper not in normalized:
            normalized.append(upper)
        if len(normalized) >= 3:
            break
    for fallback in DEFAULT_BRAND_COLORS:
        if len(normalized) >= 3:
            break
        if fallback not in normalized:
            normalized.append(fallback)
    return normalized[:3]


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    cleaned = hex_color.lstrip("#")
    return int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16)


def _relative_luminance(rgb: tuple[int, int, int]) -> float:
    def _channel(val: int) -> float:
        s = val / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = rgb
    return 0.2126 * _channel(r) + 0.7152 * _channel(g) + 0.0722 * _channel(b)


def _contrast_hex(bg_hex: str) -> str:
    return "#0F172A" if _relative_luminance(_hex_to_rgb(bg_hex)) > 0.42 else "#FFFFFF"


def _norm_match(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").lower().replace("ё", "е")).strip()


def _yo_regex(phrase: str) -> re.Pattern[str]:
    parts: list[str] = []
    for ch in phrase.strip():
        if ch.isspace():
            if not parts or parts[-1] != r"\s+":
                parts.append(r"\s+")
        elif ch.lower() in {"е", "ё"}:
            parts.append("[её]")
        else:
            parts.append(re.escape(ch))
    return re.compile("".join(parts), flags=re.IGNORECASE)


def _contains_forbidden(text: str, forbidden_claims: list[str] | tuple[str, ...]) -> bool:
    norm_text = _norm_match(text)
    if not norm_text:
        return False
    for claim in forbidden_claims or []:
        norm_claim = _norm_match(claim)
        if not norm_claim:
            continue
        if norm_claim in norm_text:
            return True
        tokens = re.findall(r"[a-zа-я0-9]{3,}", norm_claim)
        if len(tokens) >= 2 and sum(1 for tok in tokens if tok in norm_text) >= 2:
            return True
    return False


_GEO_DANGLING_TOKENS = frozenset({"жк", "ул", "пр", "пр-т", "д", "к", "стр", "р-н", "м", "г", "пос", "с", "и", "в", "на", "по", "у"})


def _truncate_words(text: str, max_chars: int) -> str:
    clean = " ".join(str(text or "").split())
    if len(clean) <= max_chars:
        return clean
    sliced = clean[:max_chars].rsplit(" ", 1)[0].strip(" ,.;:-—–")
    return sliced or clean[:max_chars].strip()


def _format_geo_badge(geo: str, max_chars: int = 22) -> str:
    """Extract clean city/region segment for top banner badge without mid-phrase cuts like ', ЖК'."""
    raw = " ".join(str(geo or "").split()).strip(" ,.;:-—–·")
    if not raw:
        return ""
    segments = [seg.strip(" ,.;:-—–·") for seg in re.split(r"[,;(/]+", raw) if seg.strip(" ,.;:-—–·")]
    if not segments:
        return ""
    chosen = segments[0]
    if len(chosen) <= max_chars:
        return chosen
    words = chosen.split()
    acc: list[str] = []
    for w in words:
        cand = " ".join([*acc, w])
        if len(cand) <= max_chars:
            acc.append(w)
        else:
            break
    while acc and acc[-1].strip(".,;:-—–").lower() in _GEO_DANGLING_TOKENS:
        acc.pop()
    return " ".join(acc).strip(" ,.;:-—–·")


def sanitize_creative_text(
    text: str,
    forbidden_claims: list[str] | tuple[str, ...] | None = None,
    *,
    max_chars: int = 64,
    fallback: str = "Надёжное решение",
) -> str:
    """Strip forbidden claims (ё/е tolerant), clickbait, repeated !?, and excessive CAPS."""
    claims = list(forbidden_claims or [])
    result = " ".join(str(text or "").split())
    if not result:
        return _truncate_words(fallback, max_chars)

    for claim in claims:
        raw_claim = str(claim or "").strip()
        if raw_claim:
            result = _yo_regex(raw_claim).sub("", result)

    if _contains_forbidden(result, claims):
        clauses = [c.strip() for c in re.split(r"[.!?;,:—–]+", result) if c.strip()]
        kept = [c for c in clauses if not _contains_forbidden(c, claims)]
        result = ". ".join(kept) if kept else ""

    for pat in CLICKBAIT_PATTERNS:
        result = re.sub(pat, "", result, flags=re.IGNORECASE)

    result = re.sub(r"([!?])\1+", r"\1", result)

    def _fix_caps(match: re.Match[str]) -> str:
        word = match.group(0)
        if len(word) > 4 and word.isupper() and word.upper() not in SHORT_UPPER_WHITELIST:
            return word.lower()
        return word

    result = re.sub(r"[A-Za-zА-ЯЁа-яё]{2,}", _fix_caps, result)
    result = re.sub(r"\s+([!?.,;:])", r"\1", result)
    result = re.sub(r"\s+", " ", result).strip(" ,.;:-—–!?")
    if not result or _contains_forbidden(result, claims):
        return _truncate_words(fallback, max_chars)
    if result[0].islower():
        result = result[0].upper() + result[1:]
    return _truncate_words(result, max_chars)


def _xml_attr(value: str) -> str:
    return xml_escape(str(value), {'"': "&quot;", "'": "&apos;"})


def _xml_text(value: str) -> str:
    return xml_escape(str(value))


_SAFE_BG_DATA_URL_RE = re.compile(r"^data:image/(?:png|jpeg|webp);base64,[A-Za-z0-9+/=]+$")


def render_banner_svg(
    *,
    ratio: str,
    brand: str,
    headline: str,
    subline: str,
    cta: str,
    brand_colors: list[str] | tuple[str, ...] | None = None,
    geo: str = "",
    background_image_data_url: str | None = None,
) -> dict[str, Any]:
    """Render one clean, XML-escaped, zero-script SVG banner at exact Yandex Direct dimensions."""
    if ratio not in CREATIVE_FORMATS:
        raise ValueError(f"unsupported_ratio:{ratio}")
    width, height = CREATIVE_FORMATS[ratio]
    primary, dark, accent = normalize_brand_colors(brand_colors)
    fg = _contrast_hex(dark)
    accent_fg = _contrast_hex(accent)
    muted_fg = "#CBD5E1" if fg == "#FFFFFF" else "#334155"

    kicker = _truncate_words(brand, 28) or "PerfAI"
    geo_clean = _format_geo_badge(geo, 22)
    badge_text = f"{kicker} · {geo_clean}" if geo_clean and len(f"{kicker} · {geo_clean}") <= 38 else kicker
    head_clean = _truncate_words(headline, 54) or "Специальное предложение"
    sub_clean = _truncate_words(subline, 64)
    cta_clean = _truncate_words(cta, 26) or "Рассчитать цену"

    # Keep plate + top-left badge combined text area strictly <= 24.5% of canvas area.
    pad_x = int(width * 0.06)
    badge_h = 44
    badge_w = min(width - 2 * pad_x, max(180, len(badge_text) * 14 + 44))
    badge_y = int(height * 0.06)
    badge_area_pct = (badge_w * badge_h) / float(width * height) * 100.0
    max_plate_pct = max(14.0, 24.2 - badge_area_pct)
    plate_pct_target = min(19.5 if ratio != "16:9" else 19.0, max_plate_pct)
    plate_h = int(height * (plate_pct_target / 100.0))
    plate_y = height - plate_h
    text_area_pct = round(((plate_h * width) + (badge_w * badge_h)) / float(width * height) * 100.0, 1)

    if ratio == "16:9":
        head_size, sub_size, cta_size = 32, 18, 20
        wrap_width = 38
    elif ratio == "3:4":
        head_size, sub_size, cta_size = 40, 22, 24
        wrap_width = 25
    else:
        head_size, sub_size, cta_size = 38, 21, 24
        wrap_width = 27

    cta_w = min(int(width * 0.36), max(220, len(cta_clean) * int(cta_size * 0.72) + 54))
    cta_h = int(cta_size * 2.35)
    cta_x = width - pad_x - cta_w
    cta_y = plate_y + (plate_h - cta_h) // 2

    max_text_px = max(200, cta_x - pad_x - 24)
    head_wrap_est = max(wrap_width, int(max_text_px / max(1.0, head_size * 0.56)))
    raw_head_lines = textwrap.wrap(head_clean, width=head_wrap_est, break_long_words=True)
    if len(raw_head_lines) > 2:
        head_size = max(24, int(head_size * 0.84))
        head_wrap_est = max(wrap_width + 4, int(max_text_px / max(1.0, head_size * 0.56)))
        raw_head_lines = textwrap.wrap(head_clean, width=head_wrap_est, break_long_words=True)
    head_lines = raw_head_lines[:2]
    if len(raw_head_lines) > 2 and head_lines:
        head_lines[-1] = _truncate_words(head_lines[-1], max(6, head_wrap_est - 2)) + "…"

    head_svg_lines = []
    line_y_start = plate_y + int(plate_h * (0.31 if len(head_lines) == 1 else 0.25))
    for i, line in enumerate(head_lines):
        head_svg_lines.append(
            f'<text x="{pad_x}" y="{line_y_start + i * int(head_size * 1.12)}" '
            f'font-family="system-ui,-apple-system,Segoe UI,Arial,sans-serif" '
            f'font-size="{head_size}" font-weight="700" fill="{fg}">{_xml_text(line)}</text>'
        )

    sub_y_start = line_y_start + (len(head_lines) - 1) * int(head_size * 1.12) + int(sub_size * 1.4)
    sub_wrap_chars = max(18, int(max_text_px / max(1.0, sub_size * 0.58)))
    raw_sub_lines = textwrap.wrap(sub_clean, width=sub_wrap_chars, break_long_words=True) if sub_clean else []
    if len(raw_sub_lines) > 2:
        sub_size = max(15, int(sub_size * 0.86))
        sub_wrap_chars = max(20, int(max_text_px / max(1.0, sub_size * 0.58)))
        raw_sub_lines = textwrap.wrap(sub_clean, width=sub_wrap_chars, break_long_words=True)
    sub_lines = raw_sub_lines[:2]
    if len(raw_sub_lines) > 2 and sub_lines:
        sub_lines[-1] = _truncate_words(sub_lines[-1], max(8, sub_wrap_chars - 2)) + "…"

    grad_id = f"bg_{ratio.replace(':', '_')}"

    sub_svg = "".join(
        f'<text x="{pad_x}" y="{sub_y_start + i * int(sub_size * 1.18)}" '
        f'font-family="system-ui,-apple-system,Segoe UI,Arial,sans-serif" '
        f'font-size="{sub_size}" font-weight="500" fill="{muted_fg}">{_xml_text(line)}</text>'
        for i, line in enumerate(sub_lines)
    )

    valid_bg_url = (
        background_image_data_url.strip()
        if isinstance(background_image_data_url, str) and _SAFE_BG_DATA_URL_RE.fullmatch(background_image_data_url.strip())
        else None
    )
    if valid_bg_url:
        bg_layer = (
            f'<image href="{_xml_attr(valid_bg_url)}" x="0" y="0" width="{width}" height="{height}" '
            f'preserveAspectRatio="xMidYMid slice"/>'
            f'<rect width="{width}" height="{height}" fill="url(#{grad_id}_scrim)"/>'
        )
    else:
        bg_layer = (
            f'<rect width="{width}" height="{height}" fill="url(#{grad_id})"/>'
            f'<rect width="{width}" height="{height}" fill="url(#{grad_id}_grid)"/>'
            f'<polygon points="0,{int(height * 0.58)} {width},{int(height * 0.08)} {width},{plate_y} 0,{plate_y}" '
            f'fill="#FFFFFF" fill-opacity="0.05"/>'
            f'<rect x="{int(width * 0.62)}" y="{int(height * 0.08)}" width="{int(width * 0.34)}" height="{int(height * 0.56)}" '
            f'rx="28" fill="url(#{grad_id}_glow)" stroke="{accent}" stroke-opacity="0.28" stroke-width="2"/>'
            f'<line x1="{pad_x}" y1="{int(height * 0.24)}" x2="{int(width * 0.48)}" y2="{int(height * 0.24)}" '
            f'stroke="{accent}" stroke-opacity="0.45" stroke-width="3"/>'
        )

    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{_xml_attr(kicker + ": " + head_clean)}">'
        f'<defs>'
        f'<linearGradient id="{grad_id}" x1="0%" y1="0%" x2="100%" y2="100%">'
        f'<stop offset="0%" stop-color="{primary}"/>'
        f'<stop offset="55%" stop-color="{dark}"/>'
        f'<stop offset="100%" stop-color="{dark}"/>'
        f'</linearGradient>'
        f'<linearGradient id="{grad_id}_glow" x1="15%" y1="0%" x2="85%" y2="100%">'
        f'<stop offset="0%" stop-color="{accent}" stop-opacity="0.34"/>'
        f'<stop offset="100%" stop-color="{accent}" stop-opacity="0.04"/>'
        f'</linearGradient>'
        f'<linearGradient id="{grad_id}_scrim" x1="0%" y1="0%" x2="0%" y2="100%">'
        f'<stop offset="0%" stop-color="#0F172A" stop-opacity="0.35"/>'
        f'<stop offset="50%" stop-color="#0F172A" stop-opacity="0.05"/>'
        f'<stop offset="100%" stop-color="{dark}" stop-opacity="0.65"/>'
        f'</linearGradient>'
        f'<pattern id="{grad_id}_grid" width="48" height="48" patternUnits="userSpaceOnUse" patternTransform="rotate(25)">'
        f'<line x1="0" y1="0" x2="0" y2="48" stroke="#FFFFFF" stroke-opacity="0.05" stroke-width="1"/>'
        f'</pattern>'
        f'</defs>'
        f'{bg_layer}'
        f'<rect x="{pad_x}" y="{badge_y}" width="{badge_w}" height="{badge_h}" rx="22" fill="#0F172A" fill-opacity="0.46" stroke="#FFFFFF" stroke-opacity="0.28" stroke-width="1"/>'
        f'<text x="{pad_x + 22}" y="{badge_y + 29}" font-family="system-ui,-apple-system,Segoe UI,Arial,sans-serif" '
        f'font-size="20" font-weight="600" fill="#FFFFFF">{_xml_text(badge_text)}</text>'
        f'<rect x="0" y="{plate_y}" width="{width}" height="{plate_h}" fill="{dark}" fill-opacity="0.95"/>'
        f'<rect x="0" y="{plate_y}" width="{width}" height="4" fill="{accent}"/>'
        f'{"".join(head_svg_lines)}'
        f'{sub_svg}'
        f'<rect x="{cta_x}" y="{cta_y}" width="{cta_w}" height="{cta_h}" rx="12" fill="{accent}"/>'
        f'<text x="{cta_x + cta_w // 2}" y="{cta_y + int(cta_h * 0.64)}" text-anchor="middle" '
        f'font-family="system-ui,-apple-system,Segoe UI,Arial,sans-serif" '
        f'font-size="{cta_size}" font-weight="700" fill="{accent_fg}">{_xml_text(cta_clean)}</text>'
        f'</svg>'
    )
    svg_bytes = len(svg.encode("utf-8"))
    return {
        "ratio": ratio,
        "width": width,
        "height": height,
        "filename": FORMAT_FILENAMES[ratio],
        "mime": "image/svg+xml;charset=utf-8",
        "text_area_pct": text_area_pct,
        "size_bytes": svg_bytes,
        "svg_content": svg,
        "palette": [primary, dark, accent],
        "kicker": kicker,
        "headline": head_clean,
        "subline": sub_clean,
        "cta": cta_clean,
    }


def build_video_storyboard(
    *,
    brand: str,
    headline: str,
    proof_fact: str,
    cta: str,
    niche: str = "services",
    duration_sec: int = 8,
    scenes_override: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build a 5-10s mute-safe RSYA video storyboard."""
    clamped = max(5, min(10, int(duration_sec or 8)))
    if scenes_override and len(scenes_override) >= 3:
        scenes = [
            {
                "timecode": _truncate_words(s.get("timecode") or f"Сцена {i}", 16),
                "role": _truncate_words(s.get("role") or "scene", 16),
                "visual": _truncate_words(s.get("visual") or "", 140),
                "caption": _truncate_words(s.get("caption") or "", 64),
            }
            for i, s in enumerate(scenes_override[:4], start=1)
            if isinstance(s, dict)
        ]
    else:
        scenes = []

    if len(scenes) < 3:
        scenes = [
            {
                "timecode": "0–2с",
                "role": "hook",
                "visual": f"Крупный план результата/продукта ({brand}, ниша {niche}).",
                "caption": _truncate_words(headline, 48),
            },
            {
                "timecode": f"2–{max(4, clamped - 2)}с",
                "role": "proof",
                "visual": "Факты, цифры, процесс работы или сертификаты без мелкого текста.",
                "caption": _truncate_words(proof_fact, 52),
            },
            {
                "timecode": f"{max(4, clamped - 2)}–{clamped}с",
                "role": "cta",
                "visual": f"Логотип {brand} и контрастная кнопка перехода на сайт.",
                "caption": _truncate_words(cta, 32),
            },
        ]

    return {
        "duration_sec": clamped,
        "recommended_spec": "MP4 H.264, 5–10 сек, без звука (крупные субтитры, без опоры на аудио)",
        "aspect_ratios": ["9:16", "16:9", "1:1"],
        "mute_safe": True,
        "scenes": scenes,
    }


def format_video_script_txt(video_script: dict[str, Any]) -> str:
    """Format storyboard dictionary as a human-readable UTF-8 script artifact."""
    lines = [
        f"Видеосценарий РСЯ ({video_script.get('duration_sec', 8)} сек, без звука)",
        f"Форматы: {', '.join(video_script.get('aspect_ratios') or ['9:16', '16:9', '1:1'])}",
        f"Техтребования: {video_script.get('recommended_spec', '')}",
        "",
    ]
    for scene in video_script.get("scenes") or []:
        lines.append(f"[{scene.get('timecode', '')}] ({scene.get('role', '')})")
        lines.append(f"  Кадр: {scene.get('visual', '')}")
        lines.append(f"  Титр: {scene.get('caption', '')}")
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def generate_creative_bundle(
    *,
    brand: str,
    headline: str,
    subline: str,
    proof_fact: str,
    cta: str = "Рассчитать цену",
    brand_colors: list[str] | tuple[str, ...] | None = None,
    forbidden_claims: list[str] | tuple[str, ...] | None = None,
    niche: str = "services",
    geo: str = "",
    duration_sec: int = 8,
    scenes_override: list[dict[str, Any]] | None = None,
    background_image_data_url: str | None = None,
) -> dict[str, Any]:
    """Generate all 3 SVG banners (1:1, 16:9, 3:4), preflight briefs, and 8s video storyboard."""
    clean_brand = sanitize_creative_text(brand, forbidden_claims, max_chars=28, fallback="PerfAI")
    clean_head = sanitize_creative_text(headline, forbidden_claims, max_chars=54, fallback="Специальное предложение")
    clean_sub = sanitize_creative_text(subline, forbidden_claims, max_chars=64, fallback="Официальный договор и гарантия")
    clean_fact = sanitize_creative_text(proof_fact, forbidden_claims, max_chars=52, fallback="Работаем по договору")
    clean_cta = sanitize_creative_text(cta, forbidden_claims, max_chars=26, fallback="Рассчитать цену")
    clean_geo = _format_geo_badge(sanitize_creative_text(geo, forbidden_claims, max_chars=48, fallback=""), 22) if geo else ""

    banners = [
        render_banner_svg(
            ratio=ratio,
            brand=clean_brand,
            headline=clean_head,
            subline=clean_sub,
            cta=clean_cta,
            brand_colors=brand_colors,
            geo=clean_geo,
            background_image_data_url=background_image_data_url,
        )
        for ratio in ("1:1", "16:9", "3:4")
    ]
    creative_briefs = [
        {
            "ratio": b["ratio"],
            "width": b["width"],
            "height": b["height"],
            "safe_zone_text_pct_max": 24.5,
            "text_area_pct": b["text_area_pct"],
            "size_bytes": b["size_bytes"],
            "kicker": b["kicker"],
            "headline": b["headline"],
            "cta": b["cta"],
            "palette": b["palette"],
            "filename": b["filename"],
            "visual_direction": (
                f"Векторный SVG-макет ({b['ratio']}) с палитрой {', '.join(b['palette'][:2])}, "
                f"плашка текста {b['text_area_pct']}% (лимит 24.5%). Готов к экспорту в PNG для загрузки изображений в Директ."
            ),
        }
        for b in banners
    ]

    sanitized_scenes = None
    if scenes_override:
        sanitized_scenes = [
            {
                **s,
                "visual": sanitize_creative_text(s.get("visual", ""), forbidden_claims, max_chars=140, fallback="Кадр продукта"),
                "caption": sanitize_creative_text(s.get("caption", ""), forbidden_claims, max_chars=52, fallback=clean_head),
            }
            for s in scenes_override
            if isinstance(s, dict)
        ]

    video_script = build_video_storyboard(
        brand=clean_brand,
        headline=clean_head,
        proof_fact=clean_fact,
        cta=clean_cta,
        niche=niche,
        duration_sec=duration_sec,
        scenes_override=sanitized_scenes,
    )
    return {
        "banners": banners,
        "creative_briefs": creative_briefs,
        "video_script": video_script,
        "video_script_txt": format_video_script_txt(video_script),
    }
