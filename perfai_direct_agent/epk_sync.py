"""Idempotent EPK Direct API v501 SUSPENDED-only sync planner with rollback and UNKNOWN safety."""

from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from .png_banner import is_valid_image_b64, render_branded_png_b64
from .ports import DirectWritePort

DEFAULT_AUTOTARGETING_POLICY: dict[str, str] = {
    "Exact": "YES",
    "Narrow": "YES",
    "Alternative": "NO",
    "Accessory": "NO",
    "Broader": "NO",
}

_PLACEHOLDER_HOSTS = frozenset({"example.ru", "example.com", "example.net", "example.org"})
_RSYA_MARKERS = ("rsya", "network", "рся")
_RSYA_NAME_MARKERS = ("rsya", "рся")
_SEARCH_MARKERS = ("search", "поиск")
_FORBIDDEN_KW_CHARS_RE = re.compile(r"[()\[\]{}:;,/\\|?@#$%^&*=<>~`«»—–·•\"]")
_KW_TOKEN_RE = re.compile(r"[+!]?[0-9A-Za-zА-Яа-яЁё]+(?:-[0-9A-Za-zА-Яа-яЁё]+)*")
_KW_CORE_RE = re.compile(r"[0-9A-Za-zА-Яа-яЁё]+(?:-[0-9A-Za-zА-Яа-яЁё]+)*")
# Yandex Direct API v501 code=7001: max combinatorial/responsive ads per UnifiedAdGroup.
MAX_COMBINATORIAL_ADS_PER_EPK_GROUP = 3


def sanitize_direct_keyword(raw: str) -> str:
    """Sanitize a keyword phrase for Yandex Direct Keywords.add (max 7 words, <= 35 chars/word, <= 4096 chars)."""
    text = _FORBIDDEN_KW_CHARS_RE.sub(" ", str(raw or ""))
    text = text.replace(".", " ").replace("'", " ").replace("’", " ")
    tokens: list[str] = []
    for part in text.split():
        # Preserve polarity: never strip leading '-' and turn an inline negative into a positive keyword.
        if part.startswith("-"):
            continue
        candidates = [part] if _KW_TOKEN_RE.fullmatch(part) else _KW_CORE_RE.findall(part)
        for cand in candidates:
            core = cand.lstrip("+!")
            if 0 < len(core) <= 35:
                tokens.append(cand)
    if not tokens:
        return ""
    return " ".join(tokens[:7])[:4096].strip()


def sanitize_direct_negative(raw: str) -> str:
    """Sanitize a negative keyword phrase for Yandex Direct (strip leading '-', forbidden punctuation)."""
    return sanitize_direct_keyword(str(raw or "").lstrip("-").strip())


def _resolve_campaign_channel(camp: dict[str, Any]) -> str:
    """Resolve canonical EPK campaign channel ('rsya' or 'search')."""
    raw_placements = camp.get("placements")
    if isinstance(raw_placements, str):
        pl_tokens = [raw_placements.strip().lower()] if raw_placements.strip() else []
    elif isinstance(raw_placements, (list, tuple, set)):
        pl_tokens = [str(p or "").strip().lower() for p in raw_placements if str(p or "").strip()]
    else:
        pl_tokens = []

    if pl_tokens:
        has_search = any(any(m in tok for m in _SEARCH_MARKERS) for tok in pl_tokens)
        has_rsya = any(any(m in tok for m in _RSYA_MARKERS) for tok in pl_tokens)
        if has_rsya and not has_search:
            return "rsya"
        if has_search:
            return "search"

    explicit_net = str(camp.get("network") or camp.get("channel") or "").strip().lower()
    if explicit_net:
        return "rsya" if any(m in explicit_net for m in _RSYA_MARKERS) else "search"

    ctype = str(camp.get("type") or "").strip().lower()
    if ctype and ctype != "unified_campaign":
        if any(m in ctype for m in _RSYA_MARKERS):
            return "rsya"
        if any(m in ctype for m in _SEARCH_MARKERS):
            return "search"

    cname = str(camp.get("name") or "").strip().lower()
    cid = str(camp.get("id") or "").strip().lower()
    if any(m in cname or m in cid for m in _SEARCH_MARKERS):
        return "search"
    if any(m in cname or m in cid for m in _RSYA_NAME_MARKERS):
        return "rsya"
    return "search"


_RU_REGION_PATTERNS: tuple[tuple[str, int], ...] = (
    ("москв", 1),
    ("московск", 1),
    ("спб", 2),
    ("санкт-петербург", 2),
    ("питер", 2),
    ("казан", 43),
    ("екатеринбург", 54),
    ("екб", 54),
    ("новосибирск", 65),
    ("нск", 65),
    ("нижний новгород", 47),
    ("нижн", 47),
    ("краснодар", 35),
    ("самар", 51),
    ("ростов-на-дону", 39),
    ("ростов", 39),
    ("уфа", 172),
    ("уфе", 172),
    ("уфу", 172),
    ("красноярск", 62),
    ("воронеж", 193),
    ("перм", 50),
    ("волгоград", 38),
    ("челябинск", 56),
    ("омск", 66),
    ("тюмен", 55),
    ("сочи", 239),
    ("калининград", 22),
    ("владивосток", 75),
    ("саратов", 194),
    ("тольятти", 240),
    ("ижевск", 44),
    ("барнаул", 197),
    ("иркутск", 63),
    ("хабаровск", 76),
    ("ярославл", 16),
)


def _resolve_region_ids(geo: str) -> list[int]:
    """Map Russian geo labels to Yandex Direct RegionIds (fallback 225 = Russia)."""
    low = str(geo or "").lower().strip()
    if not low:
        return [225]
    found: list[tuple[int, int]] = []
    seen_ids: set[int] = set()
    # Explicit Moscow city-only phrasing vs Moscow & MO
    if "только москв" in low or "г. москв" in low:
        if not re.search(r"\bмо\b", low) and "област" not in low:
            pos = low.find("москв")
            found.append((pos, 213))
            seen_ids.add(213)
    for token, region_id in _RU_REGION_PATTERNS:
        if region_id in seen_ids:
            continue
        if token == "москв" and 213 in seen_ids:
            continue
        if token == "нижн" and "новгород" not in low:
            continue
        if token in {"уфа", "уфе", "уфу", "нск", "екб", "спб"}:
            match = re.search(rf"\b{re.escape(token)}\b", low)
            pos = match.start() if match else -1
        else:
            pos = low.find(token)
        if pos >= 0:
            found.append((pos, region_id))
            seen_ids.add(region_id)
    if 1 not in seen_ids and 213 not in seen_ids and (mo_match := re.search(r"\bмо\b", low)):
        found.append((mo_match.start(), 1))
        seen_ids.add(1)
    if found:
        found.sort(key=lambda pair: pair[0])
        return [rid for _, rid in found]
    return [225]


def _is_placeholder_url(url: str) -> bool:
    host = (urlsplit(str(url or "")).hostname or "").rstrip(".").lower()
    if host.startswith("www."):
        host = host[4:]
    return host in _PLACEHOLDER_HOSTS


def compute_epk_idempotency_key(
    *,
    account_id: str,
    brief_hash: str,
    campaigns: list[dict[str, Any]],
) -> str:
    """Compute a deterministic SHA-256[:24] idempotency key for an EPK v501 sync plan."""
    canonical = json.dumps(
        {
            "account_id": str(account_id or ""),
            "brief_hash": str(brief_hash or ""),
            "campaigns": [
                {
                    "name": c.get("name"),
                    "network": _resolve_campaign_channel(c),
                    "groups": len(c.get("ad_groups") or []),
                }
                for c in campaigns
                if isinstance(c, dict)
            ],
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]


def clean_sitelink_text(raw: Any, max_len: int) -> str:
    """Strip Direct-forbidden sitelink punctuation, collapse whitespace, and trim to max_len."""
    cleaned = re.sub(r"[!?\[\]]+", "", str(raw or ""))
    return " ".join(cleaned.split())[:max_len].rstrip()


def normalize_sitelink_href_key(href: str) -> str:
    """Build a canonical URL comparison key for Direct API v501 sitelink deduplication."""
    parts = urlsplit(str(href or "").strip())
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").rstrip(".").lower()
    try:
        port = parts.port
    except ValueError:
        port = None
    default_port = (scheme == "http" and port == 80) or (scheme == "https" and port == 443)
    netloc = f"[{host}]" if ":" in host else host
    if port is not None and not default_port:
        netloc = f"{netloc}:{port}"
    path = parts.path or "/"
    query = f"?{parts.query}" if parts.query else ""
    fragment = f"#{parts.fragment}" if parts.fragment else ""
    return f"{scheme}://{netloc}{path}{query}{fragment}"


def allocate_unique_sitelink_href(
    base_href: str,
    seen_hrefs: set[str],
    *,
    start_index: int = 1,
    force_fragment: bool = False,
) -> str | None:
    """Return a unique sitelink href (<= 1024 chars), disambiguating collisions via #fl-N."""
    clean_href = str(base_href or "").strip()
    if not clean_href:
        return None
    if not force_fragment and len(clean_href) <= 1024:
        key = normalize_sitelink_href_key(clean_href)
        if key not in seen_hrefs:
            return clean_href
    base_no_frag = clean_href.split("#", 1)[0]
    if not base_no_frag:
        return None
    start = max(1, start_index)
    for idx in range(start, start + 32):
        candidate = f"{base_no_frag}#fl-{idx}"
        if len(candidate) > 1024:
            return None
        if normalize_sitelink_href_key(candidate) not in seen_hrefs:
            return candidate
    return None


def _extract_sitelinks_payload(
    ads: list[dict[str, Any]],
    landing_url: str,
) -> list[dict[str, str]]:
    """Extract up to 4 unique valid sitelinks from generated ad copy."""
    if not landing_url or _is_placeholder_url(landing_url):
        return []
    base_url = str(landing_url).strip()
    base_no_frag = base_url.split("#", 1)[0]
    seen_titles: set[str] = set()
    seen_hrefs: set[str] = set()
    seen_descs: set[str] = set()
    items: list[dict[str, str]] = []
    for ad in ads:
        if not isinstance(ad, dict):
            continue
        for fl in ad.get("fastlinks") or []:
            if not isinstance(fl, dict):
                continue
            title = clean_sitelink_text(fl.get("title"), 30)
            if not title:
                continue
            title_key = title.lower()
            if title_key in seen_titles:
                continue
            href = str(fl.get("href") or fl.get("url") or "").strip()
            if len(href) > 1024:
                continue
            parts = urlsplit(href) if href else None
            href_valid = bool(
                parts
                and parts.scheme.lower() in {"http", "https"}
                and parts.hostname
                and not _is_placeholder_url(href)
            )
            unique_href = allocate_unique_sitelink_href(
                href if href_valid else base_no_frag,
                seen_hrefs,
                start_index=len(items) + 1,
                force_fragment=not href_valid,
            )
            if not unique_href:
                continue
            seen_titles.add(title_key)
            seen_hrefs.add(normalize_sitelink_href_key(unique_href))
            entry: dict[str, str] = {"Title": title, "Href": unique_href}
            desc = clean_sitelink_text(fl.get("description"), 60)
            if desc:
                desc_key = desc.lower()
                if desc_key not in seen_descs:
                    seen_descs.add(desc_key)
                    entry["Description"] = desc
            items.append(entry)
            if len(items) >= 4:
                return items
    return items


def _extract_callouts_payload(ads: list[dict[str, Any]]) -> list[dict[str, dict[str, str]]]:
    """Extract up to 4 unique callout extensions from generated ad copy."""
    seen: set[str] = set()
    items: list[dict[str, dict[str, str]]] = []
    for ad in ads:
        if not isinstance(ad, dict):
            continue
        for raw_callout in ad.get("callouts") or []:
            text = " ".join(str(raw_callout or "").split())[:25]
            if not text:
                continue
            key = text.lower()
            if key in seen:
                continue
            seen.add(key)
            items.append({"Callout": {"CalloutText": text}})
            if len(items) >= 4:
                return items
    return items


def build_epk_v501_plan(
    *,
    account_id: str,
    project_name: str,
    landing_url: str,
    brief_version: int,
    brief_hash: str,
    semantics: dict[str, Any] | None,
    copy_payload: dict[str, Any] | None,
    weekly_budget: float,
    target_cpa: float,
    current_weekly_budget: float | None = None,
    metrika_counter_id: str = "",
    metrika_goal_ids: list[str] | None = None,
    geo: str = "Россия",
    start_date: str | None = None,
    creatives_payload: dict[str, Any] | None = None,
    brand_colors: list[str] | None = None,
    allow_budget_increase: bool = False,
) -> dict[str, Any]:
    """Build a read-only, SUSPENDED-only Yandex Direct API v501 upload plan with rollback."""
    campaigns = list((semantics or {}).get("campaigns") or [])
    ads = list((copy_payload or {}).get("ads") or [])
    goals = [str(g) for g in (metrika_goal_ids or []) if str(g).strip()]
    counter_ids = [int(metrika_counter_id)] if str(metrika_counter_id).isdigit() else []
    region_ids = _resolve_region_ids(geo)
    effective_start_date = start_date or datetime.now(UTC).strftime("%Y-%m-%d")
    goal_id_int = int(goals[0]) if goals and goals[0].isdigit() else None
    blockers: list[dict[str, str]] = []

    if not landing_url or _is_placeholder_url(landing_url):
        blockers.append({
            "code": "PLACEHOLDER_OR_MISSING_URL",
            "message": "Укажите реальную посадочную страницу (не example.ru) перед выгрузкой в Директ.",
        })
    if weekly_budget <= 0:
        blockers.append({
            "code": "INVALID_WEEKLY_BUDGET",
            "message": "Недельный бюджет должен быть больше 0 ₽.",
        })

    budget_lock_triggered = False
    if current_weekly_budget is not None and weekly_budget > current_weekly_budget:
        budget_lock_triggered = True
        if not allow_budget_increase:
            blockers.append({
                "code": "BUDGET_INCREASE_LOCKED",
                "message": (
                    f"Автоматическое увеличение бюджета заблокировано "
                    f"({weekly_budget:.0f} ₽ > {current_weekly_budget:.0f} ₽). Подтвердите вручную."
                ),
            })

    if not campaigns:
        blockers.append({"code": "MISSING_CAMPAIGNS", "message": "Нет структуры ЕПК-кампаний для выгрузки."})
    if not ads:
        blockers.append({"code": "MISSING_ADS", "message": "Нет валидных объявлений 56/30/81 для выгрузки."})

    idempotency_key = compute_epk_idempotency_key(
        account_id=account_id,
        brief_hash=brief_hash,
        campaigns=campaigns,
    )
    weekly_micros = int(round(max(0.0, float(weekly_budget)) * 1_000_000))
    cpa_micros = int(round(max(0.0, float(target_cpa)) * 1_000_000))

    campaigns_add: list[dict[str, Any]] = []
    adgroups_add: list[dict[str, Any]] = []
    keywords_add: list[dict[str, Any]] = []
    ads_add: list[dict[str, Any]] = []
    sitelinks_add = _extract_sitelinks_payload(ads, landing_url)
    adextensions_add = _extract_callouts_payload(ads)
    has_rsya_campaign = any(_resolve_campaign_channel(c) == "rsya" for c in campaigns if isinstance(c, dict))
    adimages_add: list[dict[str, Any]] = []
    if has_rsya_campaign:
        raw_img = (creatives_payload or {}).get("image_data_b64") if isinstance(creatives_payload, dict) else None
        if is_valid_image_b64(raw_img):
            clean_b64 = raw_img.strip()
            if clean_b64.startswith("data:") and "," in clean_b64:
                clean_b64 = clean_b64.split(",", 1)[1].strip()
        else:
            clean_b64 = render_branded_png_b64(width=600, height=600, brand_colors=brand_colors)
        adimages_add.append({
            "ClientRef": "img_rsya_1",
            "Name": "rsya_banner_1_1.png",
            "Type": "REGULAR",
            "ImageData": clean_b64,
        })
    warnings: list[dict[str, str]] = []

    is_local_geo = region_ids != [225]
    per_campaign_micros = weekly_micros // max(1, len(campaigns))
    for c_idx, camp in enumerate(campaigns, start=1):
        cname = str(camp.get("name") or f"{project_name} · ЕПК {c_idx}")[:255]
        is_rsya = _resolve_campaign_channel(camp) == "rsya"
        avg_cpa_cfg: dict[str, Any] = {
            "AverageCpa": cpa_micros,
            "WeeklySpendLimit": per_campaign_micros,
        }
        if goal_id_int is not None:
            avg_cpa_cfg["GoalId"] = goal_id_int

        camp_negs: list[str] = []
        seen_camp_negs: set[str] = set()
        for raw_neg in camp.get("negative_keywords") or []:
            clean_neg = sanitize_direct_negative(str(raw_neg or ""))
            neg_key = clean_neg.lower()
            if clean_neg and neg_key not in seen_camp_negs:
                seen_camp_negs.add(neg_key)
                camp_negs.append(clean_neg)
                if len(camp_negs) >= 200:
                    break

        camp_settings = [
            {"Option": "ENABLE_SITE_MONITORING", "Value": "YES"},
            {"Option": "ALTERNATIVE_TEXTS_ENABLED", "Value": "NO"},
        ]
        if is_local_geo:
            warnings.append({
                "code": "LOCAL_GEO_MANUAL_CHECK",
                "message": (
                    f"Для кампании «{cname}» задано локальное гео — проверьте геотаргетинг вручную в интерфейсе Директа "
                    "(опция ENABLE_AREA_OF_INTEREST_TARGETING удалена из API v5/v501)."
                ),
            })

        camp_entry: dict[str, Any] = {
            "ClientRef": f"cmp_{c_idx}",
            "Name": cname,
            "StartDate": effective_start_date,
            "Status": "SUSPENDED",
            "UnifiedCampaign": {
                "CounterIds": {"Items": counter_ids},
                "Settings": camp_settings,
                "BiddingStrategy": {
                    "Search": {
                        "BiddingStrategyType": "SERVING_OFF" if is_rsya else "AVERAGE_CPA",
                        **({} if is_rsya else {"AverageCpa": dict(avg_cpa_cfg)}),
                    },
                    "Network": {
                        "BiddingStrategyType": "AVERAGE_CPA" if is_rsya else "SERVING_OFF",
                        **({"AverageCpa": dict(avg_cpa_cfg)} if is_rsya else {}),
                    },
                },
            },
        }
        if camp_negs:
            camp_entry["NegativeKeywords"] = {"Items": camp_negs}
        campaigns_add.append(camp_entry)

        for g_idx, grp in enumerate(camp.get("ad_groups") or [], start=1):
            gref = f"grp_{c_idx}_{g_idx}"
            gname = str(grp.get("name") or f"Группа {g_idx}")[:255]
            seen_kws: set[str] = set()
            grp_keywords: list[dict[str, str]] = []
            for kw in (grp.get("keywords") or [])[:100]:
                raw_phrase = kw.get("phrase") if isinstance(kw, dict) else str(kw)
                phrase = sanitize_direct_keyword(raw_phrase)
                kw_key = phrase.lower()
                if phrase and kw_key not in seen_kws:
                    seen_kws.add(kw_key)
                    grp_keywords.append({"AdGroupRef": gref, "Keyword": phrase})

            has_retargeting = bool(
                grp.get("retargeting_list_id")
                or grp.get("audience_targets")
            )
            if not grp_keywords and not has_retargeting:
                warnings.append({
                    "code": "EMPTY_AD_GROUP_SKIPPED",
                    "message": (
                        f"Группа «{gname}» пропущена: нет ключевых фраз и не привязано условие ретаргетинга "
                        "(задайте сегмент ретаргетинга в Яндекс Директе перед запуском)."
                    ),
                })
                continue

            neg_items: list[str] = []
            seen_negs: set[str] = set()
            for raw_neg in grp.get("negative_keywords") or []:
                clean_neg = sanitize_direct_negative(str(raw_neg or ""))
                neg_key = clean_neg.lower()
                if clean_neg and neg_key not in seen_negs:
                    seen_negs.add(neg_key)
                    neg_items.append(clean_neg)
                    if len(neg_items) >= 50:
                        break
            adgroups_add.append({
                "ClientRef": gref,
                "CampaignRef": f"cmp_{c_idx}",
                "Name": gname,
                "RegionIds": list(region_ids),
                "UnifiedAdGroup": {"OfferRetargeting": "NO"},
                "NegativeKeywords": {"Items": neg_items},
            })
            keywords_add.extend(grp_keywords)
            for ad in ads[:MAX_COMBINATORIAL_ADS_PER_EPK_GROUP]:
                text_ad: dict[str, Any] = {
                    "Title": str(ad.get("title1") or "")[:56],
                    "Text": str(ad.get("body") or "")[:81],
                    "Href": landing_url or "https://example.ru",
                    "Mobile": "NO",
                }
                title2 = str(ad.get("title2") or "").strip()[:30]
                if title2:
                    text_ad["Title2"] = title2
                ad_entry: dict[str, Any] = {
                    "AdGroupRef": gref,
                    "Status": "SUSPENDED",
                    "TextAd": text_ad,
                }
                if is_rsya and adimages_add:
                    ad_entry["AdImageRef"] = "img_rsya_1"
                ads_add.append(ad_entry)

    rollback_plan = {
        "before": {
            "account_id": account_id,
            "weekly_budget_rub": current_weekly_budget,
            "campaign_count_to_create": 0,
        },
        "after_expected": {
            "account_id": account_id,
            "campaign_status": "SUSPENDED",
            "weekly_budget_rub": round(float(weekly_budget), 2),
            "campaign_count_to_create": len(campaigns_add),
        },
        "rollback_steps": [
            {
                "order": 1,
                "tool": "campaigns_suspend",
                "target": "created_campaign_ids",
                "description": "Гарантированно приостановить все созданные кампании.",
            },
            {
                "order": 2,
                "tool": "campaigns_delete",
                "target": "created_campaign_ids",
                "description": "Удалить черновые кампании v501, созданные этим планом (1-click rollback).",
            },
        ],
    }

    now_ts = int(time.time())
    return {
        "api_version": "v501",
        "mode": "dry_run_plan_only",
        "initial_status": "SUSPENDED",
        "idempotency_key": idempotency_key,
        "account_id": account_id,
        "project_name": project_name,
        "brief_version": int(brief_version),
        "brief_hash": brief_hash,
        "weekly_budget_rub": round(float(weekly_budget), 2),
        "budget_lock_triggered": budget_lock_triggered,
        "budget_increase_requires_confirmation": budget_lock_triggered,
        "autotargeting_policy": dict(DEFAULT_AUTOTARGETING_POLICY),
        "blockers": blockers,
        "warnings": warnings,
        "payloads": {
            "campaigns_add": campaigns_add,
            "adgroups_add": adgroups_add,
            "keywords_add": keywords_add,
            "ads_add": ads_add,
            "sitelinks_add": sitelinks_add,
            "adextensions_add": adextensions_add,
            "adimages_add": adimages_add,
        },
        "summary_counts": {
            "campaigns": len(campaigns_add),
            "ad_groups": len(adgroups_add),
            "keywords": len(keywords_add),
            "ads": len(ads_add),
            "sitelinks": len(sitelinks_add),
            "callouts": len(adextensions_add),
            "ad_images": len(adimages_add),
        },
        "rollback_plan": rollback_plan,
        "manual_action_log": [
            {
                "ts": now_ts,
                "action": "epk_v501_plan_built",
                "status": "blocked" if blockers else "ready_for_approval",
                "idempotency_key": idempotency_key,
                "note": f"SUSPENDED-only plan v{brief_version}: {len(campaigns_add)} camp / {len(adgroups_add)} grp / {len(ads_add)} ads",
            }
        ],
    }


async def execute_epk_v501_sync(
    plan: dict[str, Any],
    writer: DirectWritePort,
    *,
    approved_by_owner: bool = False,
    confirm_budget_increase: bool = False,
) -> dict[str, Any]:
    """Execute a pre-approved SUSPENDED-only EPK v501 plan once, preserving UNKNOWN."""
    now_ts = int(time.time())
    log = list(plan.get("manual_action_log") or [])
    key = str(plan.get("idempotency_key") or "")

    if not approved_by_owner:
        log.append({"ts": now_ts, "action": "epk_v501_sync", "status": "blocked", "note": "missing_owner_approval"})
        return {
            "status": "blocked",
            "reason": "owner_approval_required",
            "idempotency_key": key,
            "retried": False,
            "manual_action_log": log,
        }

    # Never trust a client-supplied budget_increase_confirmed flag.
    effective_plan = {k: v for k, v in plan.items() if k != "budget_increase_confirmed"}
    raw_blockers = list(plan.get("blockers") or [])
    if raw_blockers:
        blocker_codes = {str(b.get("code") or "") for b in raw_blockers if isinstance(b, dict)}
        if blocker_codes == {"BUDGET_INCREASE_LOCKED"} and confirm_budget_increase:
            effective_plan = {**effective_plan, "blockers": [], "budget_increase_confirmed": True}
            log.append({
                "ts": now_ts,
                "action": "epk_budget_increase_confirmed",
                "status": "confirmed",
                "idempotency_key": key,
            })
        else:
            log.append({"ts": now_ts, "action": "epk_v501_sync", "status": "blocked", "note": "plan_has_blockers"})
            return {
                "status": "blocked",
                "reason": "plan_has_blockers",
                "blockers": raw_blockers,
                "idempotency_key": key,
                "retried": False,
                "manual_action_log": log,
            }
    elif confirm_budget_increase:
        effective_plan["budget_increase_confirmed"] = True

    existing = await writer.check_idempotency(key)
    if existing is not None:
        log.append({"ts": now_ts, "action": "epk_v501_sync", "status": "idempotent_skip", "idempotency_key": key})
        return {
            "status": "idempotent_skip",
            "idempotency_key": key,
            "existing_receipt": existing,
            "retried": False,
            "manual_action_log": log,
        }

    try:
        receipt = await writer.apply_epk_v501_plan(effective_plan)
    except Exception as exc:
        # Pre-dispatch validation/permission blocks did NOT touch Direct: re-raise cleanly.
        if getattr(exc, "pre_dispatch", False):
            raise
        # Ambiguous post-dispatch error: preserve UNKNOWN strictly without retrying.
        log.append({"ts": now_ts, "action": "epk_v501_sync", "status": "UNKNOWN", "note": str(exc)[:160]})
        return {
            "status": "UNKNOWN",
            "requires_reconciliation": True,
            "retried": False,
            "idempotency_key": key,
            "error": str(exc)[:160],
            "manual_action_log": log,
        }

    if not isinstance(receipt, dict) or receipt.get("unknown") or str(receipt.get("status") or "").upper() == "UNKNOWN":
        log.append({"ts": now_ts, "action": "epk_v501_sync", "status": "UNKNOWN", "idempotency_key": key})
        return {
            "status": "UNKNOWN",
            "requires_reconciliation": True,
            "retried": False,
            "idempotency_key": key,
            "receipt": receipt,
            "manual_action_log": log,
        }

    receipt_status = str(receipt.get("status") or "")
    if receipt_status == "failed":
        log.append({"ts": now_ts, "action": "epk_v501_sync", "status": "failed", "idempotency_key": key})
        return {
            "status": "failed",
            "idempotency_key": key,
            "error": str(receipt.get("error") or "epk_sync_failed")[:160],
            "retried": False,
            "manual_action_log": log,
            **({"entities": receipt["entities"]} if isinstance(receipt.get("entities"), dict) else {}),
        }
    if receipt_status not in {"applied_suspended", "idempotent_skip", "reconciled_found", ""}:
        log.append({"ts": now_ts, "action": "epk_v501_sync", "status": "UNKNOWN", "idempotency_key": key})
        return {
            "status": "UNKNOWN",
            "requires_reconciliation": True,
            "retried": False,
            "idempotency_key": key,
            "receipt": receipt,
            "manual_action_log": log,
        }

    created_ids = list(receipt.get("created_campaign_ids") or [])
    rollback_commands = [
        {"tool": "campaigns_suspend", "ids": created_ids},
        {"tool": "campaigns_delete", "ids": created_ids},
    ]
    log.append({
        "ts": now_ts,
        "action": "epk_v501_sync",
        "status": "applied_suspended",
        "idempotency_key": key,
        "created_campaign_ids": created_ids,
    })
    return {
        "status": "applied_suspended",
        "idempotency_key": key,
        "created_campaign_ids": created_ids,
        "before_after": plan.get("rollback_plan"),
        "rollback_commands": rollback_commands,
        "retried": False,
        "manual_action_log": log,
    }


async def reconcile_epk_v501_sync(
    plan: dict[str, Any],
    writer: DirectWritePort,
) -> dict[str, Any]:
    """Perform a strictly read-only reconciliation for a previous EPK v501 sync."""
    now_ts = int(time.time())
    key = str(plan.get("idempotency_key") or "")
    log = list(plan.get("manual_action_log") or [])
    try:
        receipt = await writer.reconcile_epk_plan(plan)
    except Exception as exc:
        if getattr(exc, "pre_dispatch", False):
            raise
        log.append({"ts": now_ts, "action": "epk_v501_reconcile", "status": "reconcile_error", "note": str(exc)[:160]})
        return {
            "status": "reconcile_error",
            "idempotency_key": key,
            "matched_campaigns": [],
            "created_campaign_ids": [],
            "error": str(exc)[:160],
            "retried": False,
            "manual_action_log": log,
        }

    matched = list((receipt or {}).get("matched_campaigns") or [])
    name_only = list((receipt or {}).get("name_only_matches") or [])
    created_ids = [str(c) for c in ((receipt or {}).get("created_campaign_ids") or []) if str(c).strip()]
    if not created_ids and matched:
        created_ids = [str(m.get("id")) for m in matched if isinstance(m, dict) and m.get("id") is not None]
    if isinstance(receipt, dict) and receipt.get("status") in {"reconcile_error", "reconciled_found", "reconciled_absent"}:
        status = str(receipt["status"])
    else:
        status = "reconciled_found" if (matched or created_ids or name_only) else "reconciled_absent"
    log.append({
        "ts": now_ts,
        "action": "epk_v501_reconcile",
        "status": status,
        "idempotency_key": key,
        "created_campaign_ids": created_ids,
    })
    return {
        "status": status,
        "idempotency_key": key,
        "matched_campaigns": matched,
        "name_only_matches": name_only,
        "created_campaign_ids": created_ids,
        "error": (receipt or {}).get("error") if isinstance(receipt, dict) else None,
        "retried": False,
        "manual_action_log": log,
    }


async def rollback_epk_v501_sync(
    campaign_ids: list[str],
    writer: DirectWritePort,
    *,
    approved_by_owner: bool = False,
    idempotency_key: str = "",
) -> dict[str, Any]:
    """Suspend and delete draft v501 campaigns once after explicit owner confirmation."""
    now_ts = int(time.time())
    clean_ids = [str(cid).strip() for cid in (campaign_ids or []) if str(cid).strip()]
    log: list[dict[str, Any]] = []

    if not approved_by_owner:
        log.append({"ts": now_ts, "action": "epk_v501_rollback", "status": "blocked", "note": "missing_owner_approval"})
        return {
            "status": "blocked",
            "reason": "owner_approval_required",
            "idempotency_key": idempotency_key,
            "retried": False,
            "manual_action_log": log,
        }

    if not clean_ids:
        log.append({"ts": now_ts, "action": "epk_v501_rollback", "status": "blocked", "note": "missing_campaign_ids"})
        return {
            "status": "blocked",
            "reason": "missing_campaign_ids",
            "idempotency_key": idempotency_key,
            "retried": False,
            "manual_action_log": log,
        }

    try:
        receipt = await writer.rollback_campaigns(clean_ids, idempotency_key=idempotency_key)
    except Exception as exc:
        if getattr(exc, "pre_dispatch", False):
            raise
        log.append({"ts": now_ts, "action": "epk_v501_rollback", "status": "UNKNOWN", "note": str(exc)[:160]})
        return {
            "status": "UNKNOWN",
            "requires_reconciliation": True,
            "idempotency_key": idempotency_key,
            "error": str(exc)[:160],
            "retried": False,
            "manual_action_log": log,
        }

    if not isinstance(receipt, dict) or receipt.get("unknown") or str(receipt.get("status") or "").upper() == "UNKNOWN":
        eff_key = str((receipt or {}).get("idempotency_key") or idempotency_key) if isinstance(receipt, dict) else idempotency_key
        log.append({"ts": now_ts, "action": "epk_v501_rollback", "status": "UNKNOWN", "idempotency_key": eff_key})
        return {
            "status": "UNKNOWN",
            "requires_reconciliation": True,
            "idempotency_key": eff_key,
            "receipt": receipt,
            "retried": False,
            "manual_action_log": log,
        }

    if str(receipt.get("status") or "") == "failed":
        log.append({"ts": now_ts, "action": "epk_v501_rollback", "status": "failed", "idempotency_key": idempotency_key})
        return {
            "status": "failed",
            "idempotency_key": idempotency_key,
            "error": str(receipt.get("error") or "rollback_failed")[:160],
            "retried": False,
            "manual_action_log": log,
        }

    deleted_ids = list(receipt.get("deleted_campaign_ids") or clean_ids)
    suspended_ids = list(receipt.get("suspended_campaign_ids") or clean_ids)
    log.append({
        "ts": now_ts,
        "action": "epk_v501_rollback",
        "status": "rolled_back",
        "idempotency_key": idempotency_key,
        "deleted_campaign_ids": deleted_ids,
    })
    return {
        "status": "rolled_back",
        "idempotency_key": idempotency_key,
        "suspended_campaign_ids": suspended_ids,
        "deleted_campaign_ids": deleted_ids,
        "retried": False,
        "manual_action_log": log,
    }


async def _transition_epk_campaigns(
    campaign_ids: list[str],
    writer: DirectWritePort,
    *,
    action: str,
    approved_by_owner: bool = False,
    idempotency_key: str = "",
) -> dict[str, Any]:
    """Single-attempt campaign resume or suspend with strict approval and UNKNOWN safety."""
    now_ts = int(time.time())
    clean_ids = [str(cid).strip() for cid in (campaign_ids or []) if str(cid).strip()]
    log: list[dict[str, Any]] = []
    if not approved_by_owner:
        log.append({"ts": now_ts, "action": f"epk_v501_{action}", "status": "blocked", "note": "missing_owner_approval"})
        return {
            "status": "blocked",
            "reason": "owner_approval_required",
            "idempotency_key": idempotency_key,
            "retried": False,
            "manual_action_log": log,
        }
    if not clean_ids:
        log.append({"ts": now_ts, "action": f"epk_v501_{action}", "status": "blocked", "note": "missing_campaign_ids"})
        return {
            "status": "blocked",
            "reason": "missing_campaign_ids",
            "idempotency_key": idempotency_key,
            "retried": False,
            "manual_action_log": log,
        }
    target_method = writer.resume_campaigns if action == "resume" else writer.suspend_campaigns
    expected_status = "ACTIVE" if action == "resume" else "SUSPENDED"
    result_status = "resumed" if action == "resume" else "suspended"
    try:
        receipt = await target_method(clean_ids, idempotency_key=idempotency_key)
    except Exception as exc:
        if getattr(exc, "pre_dispatch", False):
            raise
        log.append({"ts": now_ts, "action": f"epk_v501_{action}", "status": "UNKNOWN", "note": str(exc)[:160]})
        return {
            "status": "UNKNOWN",
            "requires_reconciliation": True,
            "idempotency_key": idempotency_key,
            "error": str(exc)[:160],
            "retried": False,
            "manual_action_log": log,
        }
    if not isinstance(receipt, dict) or receipt.get("unknown") or str(receipt.get("status") or "").upper() == "UNKNOWN":
        eff_key = str((receipt or {}).get("idempotency_key") or idempotency_key) if isinstance(receipt, dict) else idempotency_key
        log.append({"ts": now_ts, "action": f"epk_v501_{action}", "status": "UNKNOWN", "idempotency_key": eff_key})
        return {
            "status": "UNKNOWN",
            "requires_reconciliation": True,
            "idempotency_key": eff_key,
            "receipt": receipt,
            "retried": False,
            "manual_action_log": log,
        }
    if str(receipt.get("status") or "") == "failed":
        log.append({"ts": now_ts, "action": f"epk_v501_{action}", "status": "failed", "idempotency_key": idempotency_key})
        return {
            "status": "failed",
            "idempotency_key": idempotency_key,
            "error": str(receipt.get("error") or f"{action}_failed")[:160],
            "retried": False,
            "manual_action_log": log,
        }
    ids_out = list(receipt.get("created_campaign_ids") or clean_ids)
    log.append({
        "ts": now_ts,
        "action": f"epk_v501_{action}",
        "status": result_status,
        "idempotency_key": idempotency_key,
        "campaign_ids": ids_out,
    })
    return {
        "status": result_status,
        "idempotency_key": idempotency_key,
        "created_campaign_ids": ids_out,
        "campaign_status": receipt.get("campaign_status") or expected_status,
        "campaign_statuses": receipt.get("campaign_statuses") or {},
        "weekly_budget_rub": receipt.get("weekly_budget_rub"),
        "retried": False,
        "manual_action_log": log,
    }


async def resume_epk_v501_campaigns(
    campaign_ids: list[str],
    writer: DirectWritePort,
    *,
    approved_by_owner: bool = False,
    idempotency_key: str = "",
) -> dict[str, Any]:
    """Resume previously uploaded EPK campaigns after explicit owner confirmation."""
    return await _transition_epk_campaigns(
        campaign_ids,
        writer,
        action="resume",
        approved_by_owner=approved_by_owner,
        idempotency_key=idempotency_key,
    )


async def suspend_epk_v501_campaigns(
    campaign_ids: list[str],
    writer: DirectWritePort,
    *,
    approved_by_owner: bool = False,
    idempotency_key: str = "",
) -> dict[str, Any]:
    """Suspend previously uploaded EPK campaigns without deleting them."""
    return await _transition_epk_campaigns(
        campaign_ids,
        writer,
        action="suspend",
        approved_by_owner=approved_by_owner,
        idempotency_key=idempotency_key,
    )
