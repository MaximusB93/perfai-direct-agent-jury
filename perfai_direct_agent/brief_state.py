"""3-niche campaign presets (services/ecom/b2b), brief versioning v1->vN, and cascading is_stale."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

NICHE_PRESETS: dict[str, dict[str, Any]] = {
    "services": {
        "project_id": "preset-services-klimat",
        "name": "КлиматМастер — монтаж сплит-систем",
        "niche": "services",
        "landing_url": "https://klimatmaster.example.ru/montazh",
        "product_summary": "Продажа и сертифицированный монтаж кондиционеров за 1 день с гарантией 3 года",
        "geo": "Москва и МО",
        "target_cpa": 2200,
        "weekly_budget": 25000,
        "total_budget": 100000,
        "metrika_counter_id": "94827105",
        "metrika_goal_ids": ["318492011", "318492022"],
        "verified_facts": [
            "Выезд замерщика в день обращения",
            "Монтаж по ГОСТ за 3 часа",
            "Гарантия 3 года по договору",
            "Собственные бригады в Москве",
        ],
        "offers": ["Установка кондиционера от 9 900 ₽", "Бесплатный выезд инженера"],
        "forbidden_claims": ["бесплатный кондиционер", "скидка 90%"],
        "seed_keywords": [
            "установка кондиционера москва",
            "монтаж сплит системы цена",
            "кондиционер с установкой под ключ",
        ],
        "brand_colors": ["#1468F3", "#0F172A", "#F59E0B"],
        "landing_requisites_ok": True,
    },
    "ecom": {
        "project_id": "preset-ecom-sonforma",
        "name": "СонФорма — ортопедические матрасы",
        "niche": "ecom",
        "landing_url": "https://sonforma.example.ru/catalog/matrasy",
        "product_summary": "Интернет-магазин анатомических матрасов собственного производства с доставкой по РФ",
        "geo": "Москва, СПб и РФ",
        "target_cpa": 1800,
        "weekly_budget": 30000,
        "total_budget": 120000,
        "metrika_counter_id": "87412933",
        "metrika_goal_ids": ["290411005"],
        "verified_facts": [
            "Собственная фабрика без наценки",
            "Доставка до двери за 24 часа",
            "Тест-драйв сна 30 ночей",
            "Сертификаты материалов CertiPUR",
        ],
        "offers": ["Матрасы от 14 500 ₽", "Рассрочка 0% на 6 месяцев"],
        "forbidden_claims": ["лечит грыжу позвоночника", "пожизненная гарантия 100 лет"],
        "seed_keywords": [
            "купить ортопедический матрас",
            "матрас 160х200 от производителя цена",
            "анатомический матрас доставка",
        ],
        "brand_colors": ["#0D9488", "#1E293B", "#F59E0B"],
        "landing_requisites_ok": True,
    },
    "b2b": {
        "project_id": "preset-b2b-promkompressor",
        "name": "ПромКомпрессор — винтовые компрессоры",
        "niche": "b2b",
        "landing_url": "https://promkompressor.example.ru/vintovye",
        "product_summary": "Поставка промышленных винтовых компрессоров с НДС 20%, ПНР и сервисом 24/7",
        "geo": "Россия (B2B)",
        "target_cpa": 6500,
        "weekly_budget": 70000,
        "total_budget": 280000,
        "metrika_counter_id": "91204577",
        "metrika_goal_ids": ["412008114"],
        "verified_facts": [
            "Работа с НДС 20% и по ЭДО",
            "В наличии на складе в Подольске",
            "Пусконаладка и ТО по всей РФ",
            "Лизинг от 15% первоначального взноса",
        ],
        "offers": ["КП за 2 часа с НДС 20%", "Отгрузка со склада в день оплаты"],
        "forbidden_claims": ["самые низкие цены в мире", "без предоплаты любому"],
        "seed_keywords": [
            "винтовой компрессор промышленный купить",
            "компрессор 15 квт с ндс цена",
            "поставка компрессорного оборудования опт",
        ],
        "brand_colors": ["#1D4ED8", "#111827", "#F59E0B"],
        "landing_requisites_ok": True,
    },
}

_PRESET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("b2b", re.compile(r"\b(?:b2b|б2б|опт\w*|компрессор\w*|корпоратив\w*)\b", re.IGNORECASE)),
    ("ecom", re.compile(r"\b(?:e-?com|еком|интернет-?магазин\w*|магазин\w*|матрас\w*|товар\w*)\b", re.IGNORECASE)),
    ("services", re.compile(r"\b(?:services?|услуг\w*|кондиционер\w*|климат\w*|монтаж\w*)\b", re.IGNORECASE)),
)


def detect_preset_key(message: str) -> str | None:
    """Detect requested niche preset key (`services`, `ecom`, `b2b`) from user text."""
    text = str(message or "")
    for key, pattern in _PRESET_PATTERNS:
        if pattern.search(text):
            return key
    return None


def compute_brief_hash(brief: dict[str, Any]) -> str:
    """Compute a stable SHA-256[:16] fingerprint over normalized semantic brief fields."""
    canonical = {
        "name": str(brief.get("name") or "").strip(),
        "niche": str(brief.get("niche") or "").strip().lower(),
        "landing_url": str(brief.get("landing_url") or "").strip(),
        "product_summary": str(brief.get("product_summary") or "").strip(),
        "geo": str(brief.get("geo") or "").strip(),
        "target_cpa": int(round(float(brief.get("target_cpa") or 0))),
        "weekly_budget": int(round(float(brief.get("weekly_budget") or 0))),
        "metrika_counter_id": str(brief.get("metrika_counter_id") or "").strip(),
        "metrika_goal_ids": [str(x).strip() for x in (brief.get("metrika_goal_ids") or []) if str(x).strip()],
        "brand_colors": [str(c).strip().upper() for c in (brief.get("brand_colors") or []) if str(c).strip()],
        "offers": [str(x).strip() for x in (brief.get("offers") or [])],
        "verified_facts": [str(x).strip() for x in (brief.get("verified_facts") or [])],
        "forbidden_claims": [str(x).strip() for x in (brief.get("forbidden_claims") or [])],
        "seed_keywords": [str(x).strip() for x in (brief.get("seed_keywords") or [])],
    }
    encoded = json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:16]


def resolve_brief_versioning(
    history: list[dict[str, Any]] | None,
    current_brief: dict[str, Any],
) -> dict[str, Any]:
    """Resolve brief_version (v1->vN) and cascading stale_artifacts from thread history."""
    current_hash = compute_brief_hash(current_brief)
    last_version = 0
    last_hash: str | None = None
    latest_by_key: dict[str, dict[str, Any]] = {}

    for turn in history or []:
        if not isinstance(turn, dict):
            continue
        result = turn.get("result")
        if not isinstance(result, dict):
            continue
        arts = result.get("agent_artifacts")
        if not isinstance(arts, dict):
            continue
        for key, payload in arts.items():
            if not isinstance(payload, dict):
                continue
            latest_by_key[key] = payload
            ver = payload.get("brief_version")
            bhash = payload.get("built_from_brief_hash") or payload.get("brief_hash")
            if isinstance(ver, int) and ver >= last_version and bhash:
                last_version = ver
                last_hash = str(bhash)

    if last_hash is None:
        brief_version = 1
    elif last_hash == current_hash:
        brief_version = max(1, last_version)
    else:
        brief_version = last_version + 1

    stale_artifacts: list[str] = []
    for key in ("semantics", "copy", "creatives"):
        art = latest_by_key.get(key)
        if not art:
            continue
        built_hash = art.get("built_from_brief_hash")
        if built_hash and str(built_hash) != current_hash:
            stale_artifacts.append(key)

    return {
        "brief_hash": current_hash,
        "brief_version": brief_version,
        "previous_brief_hash": last_hash,
        "stale_artifacts": stale_artifacts,
        "is_stale": bool(stale_artifacts),
    }
