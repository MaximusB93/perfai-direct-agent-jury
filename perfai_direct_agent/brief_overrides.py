"""Persistent thread-level brief overrides extracted chronologically from chat history."""

from __future__ import annotations

import re
from typing import Any

_URL_RE = re.compile(r"https?://[^\s<>\"')]+", re.IGNORECASE)
_HEX_COLOR_RE = re.compile(r"#[0-9A-Fa-f]{6}\b")

_WEEKLY_BUDGET_RE = re.compile(
    r"(?:"
    r"недельн\w*\s+бюджет\w*\s*(?:[:=~]|сниз\w*\s+до|увелич\w*\s+до|измен\w*\s+до|до|—|-)?\s*(\d[\d\s]{2,10})"
    r"|бюджет\w*\s*(?:[:=~]|сниз\w*\s+до|увелич\w*\s+до|измен\w*\s+до|до|—|-)?\s*(\d[\d\s]{2,10})\s*(?:₽|руб\.?|р\.?)?\s*(?:в\s+недел\w*|/\s*нед\w*|на\s+недел\w*)"
    r")",
    re.IGNORECASE,
)
_MONTHLY_BUDGET_RE = re.compile(
    r"бюджет\w*\s*(?:[:=~]|сниз\w*\s+до|увелич\w*\s+до|измен\w*\s+до|до|—|-)?\s*(\d[\d\s]{2,10})\s*(?:₽|руб\.?|р\.?)?\s*(?:в\s+месяц|/\s*мес\w*|на\s+месяц)",
    re.IGNORECASE,
)
_CPA_RE = re.compile(
    r"(?:"
    r"целев\w*\s+(?:cpa|стоимост\w*\s+(?:лида|заявки|конверсии))\s*(?:[:=~]|сниз\w*\s+до|увелич\w*\s+до|измен\w*\s+до|постав\w*|до|—|-)?\s*(\d[\d\s]{1,8})"
    r"|(?:\bcpa\b|стоимост\w*\s+(?:лида|заявки|конверсии))\s*(?:[:=~]|сниз\w*\s+до|увелич\w*\s+до|измен\w*\s+до|постав\w*\s+(?:на|в)?|до)\s*(\d[\d\s]{1,8})"
    r")",
    re.IGNORECASE,
)
_GEO_REPLACE_RE = re.compile(
    r"(?:убер\w*|удал\w*|исключ\w*)\s+[^,.;\n]{2,40},\s*остав\w*\s+(?:только\s+)?([^,.;()\n]{2,80})",
    re.IGNORECASE,
)
_GEO_ONLY_RE = re.compile(
    r"\bостав\w*\s+только\s+([^,.;()\n]{2,80})",
    re.IGNORECASE,
)
_GEO_LABEL_RE = re.compile(
    r"(?:(?:измен\w*|обнов\w*|постав\w*|укаж\w*|выбер\w*|сдела\w*)\s+(?:\bгео(?:графи\w*)?|\bрегион\w*)\s*[:=—-]?\s+|(?:\bгео(?:графи\w*)?|\bрегион\w*)\s*[:=—-]\s*|(?<!\bпо\s)(?<!\bкакие\s)(?<!\bкакой\s)(?<!\bкаком\s)\bгео\s+)([^,.;()\n]{2,80})",
    re.IGNORECASE,
)
_GEO_STOP_RE = re.compile(
    r"\s*(?:,\s*|\s+)(?:бюджет|оффер|утп\b|цел[ье]|фирменн|цвет|сайт|cpa|без\s+|запрет|запрещен\w*|нельзя\b|не\s+обеща\w*|строго|обнови|подбер|напиш|сдела).*$",
    re.IGNORECASE,
)
_OFFER_STOP_RE = re.compile(
    r"\s*(?:,\s*|\s+)(?:бюджет|оффер|утп\b|цел[ье]|фирменн|цвет|сайт|cpa|запрет|запрещен\w*|нельзя\b|не\s+обеща\w*|без\s+(?:слова|упоминания|обещания)|строго|обнови|подбер|напиш|сдела).*$",
    re.IGNORECASE,
)
_IMPERATIVE_SET_RE = re.compile(
    r"(?:сниз|увелич|измен|постав|обнов|задай|укаж|запрет\w*\s+(?:не\s+)?)",
    re.IGNORECASE,
)
_GEO_ANALYTICS_RE = re.compile(
    r"(?:\?|^(?:в\s+бриф|показа|проекта|кампании|уже|поменя|измен|обнов|провер|уточн|дают|лучше|хуже|просел|вырос|клик|конверс|расход|статистик|в\s+отч[её]т|каки[ех]|како[йм]))",
    re.IGNORECASE,
)

_OFFER_QUOTED_RE = re.compile(
    r"(?:добав\w*\s+|укаж\w*\s+|нов\w*\s+)?(?:оффер\w*|\bутп\b)\s*[:=—–-]?\s*[\"«]([^\"»\n]{3,120})[\"»]",
    re.IGNORECASE,
)
_OFFER_UNQUOTED_RE = re.compile(
    r"(?:(?:добав\w*|укаж\w*|постав\w*|задай\w*|нов\w*)\s+(?:оффер\w*|\bутп\b)\s*[:=—–-]?\s+|(?:оффер\w*|\bутп\b)\s*[:=—–-]\s*)([^\"«,.;()\n]{4,120})",
    re.IGNORECASE,
)
_OFFER_ANALYTICS_RE = re.compile(
    r"(?:\?|^(?:и\s+|не\s+|без\s+|в\s+профил|обнов|измен|в\s+отч[её]т|на\s+сайт|в\s+объявлен|лучше|хуже|сработал|показ|как(?:ой|ие|ая)))",
    re.IGNORECASE,
)

_FORBIDDEN_RE = re.compile(
    r"(?:"
    r"(?:запрет\w*|запрещен\w*|нельзя)\s+(?:(?:обеща\w*|упомина\w*|использова\w*|писа\w*|говори\w*|заявля\w*)\s+)?(?:(?:слово|слова|фразу|формулировку|обещание)\s+)?[\"«]?([^\"».,;()\n]{2,80})[\"»]?"
    r"|не\s+обеща\w*\s+[\"«]?([^\"».,;()\n]{2,80})[\"»]?"
    r"|без\s+(?:слова|упоминания\s+слова|обещания)\s+[\"«]?([^\"».,;()\n]{2,80})[\"»]?"
    r")",
    re.IGNORECASE,
)

_NON_GEO_WORDS = frozenset({
    "как", "есть", "это", "этот", "эту", "эти", "таким", "так", "было", "будет", "без", "только",
    "текущ", "прошл", "наш", "для", "при", "или", "если", "не", "уже", "еще", "ещё",
})


def _parse_pos_int(raw: str | None) -> int:
    if not raw:
        return 0
    digits = re.sub(r"\D+", "", str(raw))
    try:
        val = int(digits)
        return val if 0 < val <= 100_000_000 else 0
    except ValueError:
        return 0


def _clean_geo(raw: str) -> str:
    txt = _GEO_STOP_RE.sub("", str(raw or "")).strip(" \"«».,;:-()!")
    txt = " ".join(txt.split())
    if not txt or len(txt) < 2:
        return ""
    first = txt.split()[0].lower()
    if first in _NON_GEO_WORDS and len(txt.split()) == 1:
        return ""
    if txt.lower() in {"всё", "все", "проект", "бриф", "остальное"}:
        return ""
    # Skip non-geo or analytical phrases like "гео в брифе" or "дают больше кликов?"
    if _GEO_ANALYTICS_RE.search(txt):
        return ""
    return txt[:120]


def _match_clause(text: str, start: int, end: int) -> str:
    left = max(text.rfind(".", 0, start), text.rfind("!", 0, start), text.rfind("?", 0, start), text.rfind("\n", 0, start))
    candidates = [pos for pos in (text.find(".", end), text.find("!", end), text.find("?", end), text.find("\n", end)) if pos >= 0]
    right = min(candidates) + 1 if candidates else len(text)
    return text[left + 1 : right]


def _is_question_clause(text: str, match: re.Match[str]) -> bool:
    clause = _match_clause(text, match.start(), match.end())
    return "?" in clause and not _IMPERATIVE_SET_RE.search(clause)


def _clean_phrase(raw: str, *, max_len: int = 100) -> str:
    txt = " ".join(str(raw or "").strip(" \"«».,;:-()!").split())
    return txt[:max_len]


def _prepend_unique(target: list[str], items: list[str], *, max_items: int) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for item in [*items, *target]:
        key = item.lower()
        if item and key not in seen:
            seen.add(key)
            out.append(item)
        if len(out) >= max_items:
            break
    return out


def extract_thread_brief_overrides(
    history: list[dict[str, Any]] | None,
    current_message: str,
) -> dict[str, Any]:
    """Scan user turns chronologically and return only explicitly stated brief overrides.

    Returns an empty dict when neither history nor current_message contains explicit overrides,
    preserving backward compatibility with profile-only brief extraction.
    """
    messages: list[str] = []
    for turn in history or []:
        if isinstance(turn, dict):
            msg = str(turn.get("message") or "").strip()
            if msg:
                messages.append(msg)
    cur = str(current_message or "").strip()
    if cur:
        messages.append(cur)
    if not messages:
        return {}

    overrides: dict[str, Any] = {}
    offers: list[str] = []
    forbidden: list[str] = []

    for msg in messages:
        if url_match := _URL_RE.search(msg):
            overrides["landing_url"] = url_match.group(0).rstrip(".,;)")

        if wm := _WEEKLY_BUDGET_RE.search(msg):
            val = _parse_pos_int(wm.group(1) or wm.group(2))
            if val:
                overrides["weekly_budget"] = val
                overrides["total_budget"] = val * 4
        elif mm := _MONTHLY_BUDGET_RE.search(msg):
            val = _parse_pos_int(mm.group(1))
            if val:
                overrides["total_budget"] = val
                overrides["weekly_budget"] = max(1000, val // 4)

        for cm in _CPA_RE.finditer(msg):
            if not _is_question_clause(msg, cm):
                val = _parse_pos_int(cm.group(1) or cm.group(2))
                if val:
                    overrides["target_cpa"] = val

        geo_val = ""
        if gm := _GEO_REPLACE_RE.search(msg):
            geo_val = _clean_geo(gm.group(1))
        elif gm := _GEO_ONLY_RE.search(msg):
            geo_val = _clean_geo(gm.group(1))
        elif gm := _GEO_LABEL_RE.search(msg):
            raw_geo = gm.group(1)
            if "?" not in raw_geo and not re.search(r"\b(?:дают|лучше|хуже|просел\w*|вырос\w*|статистик\w*|в\s+отч[её]т\w*)\b", raw_geo, re.I):
                geo_val = _clean_geo(raw_geo)
        if geo_val:
            overrides["geo"] = geo_val

        matched_quoted = False
        for om in _OFFER_QUOTED_RE.finditer(msg):
            phrase = _clean_phrase(om.group(1), max_len=120)
            if phrase:
                matched_quoted = True
                offers = _prepend_unique(offers, [phrase], max_items=6)
        if not matched_quoted:
            for om in _OFFER_UNQUOTED_RE.finditer(msg):
                if _is_question_clause(msg, om):
                    continue
                raw_offer = _OFFER_STOP_RE.sub("", om.group(1))
                phrase = _clean_phrase(raw_offer, max_len=120)
                if phrase and not _OFFER_ANALYTICS_RE.search(phrase):
                    offers = _prepend_unique(offers, [phrase], max_items=6)

        for fm in _FORBIDDEN_RE.finditer(msg):
            if _is_question_clause(msg, fm):
                continue
            raw_forb = fm.group(1) or fm.group(2) or fm.group(3)
            raw_forb = _OFFER_STOP_RE.sub("", str(raw_forb or ""))
            phrase = _clean_phrase(raw_forb, max_len=100)
            if phrase and not phrase.lower().startswith("ли "):
                forbidden = _prepend_unique(forbidden, [phrase], max_items=10)

        colors = [c.upper() for c in dict.fromkeys(_HEX_COLOR_RE.findall(msg))]
        if 1 <= len(colors) <= 3:
            overrides["brand_colors"] = colors

    if offers:
        overrides["offers"] = offers
    if forbidden:
        overrides["forbidden_claims"] = forbidden
    return overrides
