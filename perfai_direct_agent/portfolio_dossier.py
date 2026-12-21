"""Zero-dependency 3-niche Clickise jury dossier generator (JSON + Markdown, 0 PII)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from .brief_state import NICHE_PRESETS

NICHE_LABELS_RU = {
    "services": "Услуги",
    "ecom": "E-com",
    "b2b": "B2B",
}


def build_3niche_dossier(
    entries: list[dict[str, Any]] | None = None,
    *,
    active_project: dict[str, Any] | None = None,
    epk_runs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build a zero-PII 3-niche portfolio dossier and Markdown report for Clickise jury review."""
    by_niche: dict[str, dict[str, Any]] = {}
    for niche_key in ("services", "ecom", "b2b"):
        preset = NICHE_PRESETS[niche_key]
        by_niche[niche_key] = {
            "niche": niche_key,
            "niche_label": NICHE_LABELS_RU[niche_key],
            "name": preset["name"],
            "geo": preset["geo"],
            "weekly_budget_rub": float(preset["weekly_budget"]),
            "target_cpa_rub": float(preset["target_cpa"]),
            "brief_version": 1,
            "stage": "preset_ready",
            "direct_status": "SUSPENDED (план)",
            "source": "preset",
        }

    for item in entries or []:
        if not isinstance(item, dict):
            continue
        nkey = str(item.get("niche") or "").strip().lower()
        if nkey in by_niche:
            by_niche[nkey].update(item)
            by_niche[nkey]["niche_label"] = NICHE_LABELS_RU[nkey]
            by_niche[nkey]["source"] = "project"

    if isinstance(active_project, dict):
        nkey = str(active_project.get("niche") or "services").strip().lower()
        if nkey not in by_niche:
            nkey = "services"
        by_niche[nkey].update({
            "name": str(active_project.get("name") or by_niche[nkey]["name"]),
            "geo": str(active_project.get("geo") or by_niche[nkey]["geo"]),
            "weekly_budget_rub": float(active_project.get("weekly_budget") or by_niche[nkey]["weekly_budget_rub"]),
            "target_cpa_rub": float(active_project.get("target_cpa") or by_niche[nkey]["target_cpa_rub"]),
            "brief_version": int(active_project.get("brief_version") or 1),
            "stage": str(active_project.get("stage") or "active_thread"),
            "direct_status": str(active_project.get("direct_status") or by_niche[nkey]["direct_status"]),
            "source": "active_project",
        })

    runs = [r for r in (epk_runs or []) if isinstance(r, dict)]
    suspended_campaigns = 0
    unknown_runs = 0
    rolled_back_runs = 0
    for run in runs:
        status = str(run.get("status") or "")
        if status in {"applied_suspended", "reconciled_found"}:
            suspended_campaigns += len(run.get("created_campaign_ids") or [])
        elif status == "UNKNOWN":
            unknown_runs += 1
        elif status == "rolled_back":
            rolled_back_runs += 1

    ordered = [by_niche[k] for k in ("services", "ecom", "b2b")]
    ready_count = sum(1 for row in ordered if row["stage"] in {"preset_ready", "active_thread", "ready", "uploaded"})
    generated_at = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")

    dossier = {
        "schema_version": "clickise-jury-dossier-v1",
        "generated_at": generated_at,
        "niches_covered": len(ordered),
        "niches_target": 3,
        "ready_count": ready_count,
        "suspended_campaigns_count": suspended_campaigns,
        "unknown_runs_count": unknown_runs,
        "rolled_back_runs_count": rolled_back_runs,
        "invariants": {
            "epk_initial_status": "SUSPENDED",
            "budget_increase_lock": True,
            "unknown_no_blind_retries": True,
            "measurement_suspect_gate": True,
            "zero_perfai_core_imports": True,
            "zero_pii_in_report": True,
        },
        "routing_tiers": [
            {"tier": "zero_rub", "agents": ["/preset", "/launch", "/dossier"], "model": "deterministic (0 ₽)"},
            {"tier": "light", "agents": ["/copy", "/creatives", "/audit"], "model": "z-ai/glm-5.3-flash"},
            {"tier": "strong", "agents": ["/semantics", "analytics"], "model": "deepseek/deepseek-v4-flash"},
            {"tier": "manual_compat", "agents": ["manual Haiku 5.5"], "model": "schema-safe fallback"},
        ],
        "niches": ordered,
        "epk_runs_count": len(runs),
    }

    lines = [
        "# Досье PerfAI Direct Agent для жюри Clickise",
        "",
        f"**Сформировано:** {generated_at} · **Охват ниш:** {len(ordered)}/3 · **Режим ЕПК:** `SUSPENDED`",
        "",
        "## 1. Портфель 3 ниш (Услуги / E-com / B2B)",
        "",
        "| Ниша | Проект | Гео | Бюджет/нед | Целевой CPA | Бриф | Статус ЕПК |",
        "| --- | --- | --- | ---: | ---: | --- | --- |",
    ]
    for row in ordered:
        lines.append(
            f"| {row['niche_label']} | {row['name']} | {row['geo']} | "
            f"{row['weekly_budget_rub']:,.0f} ₽ | {row['target_cpa_rub']:,.0f} ₽ | "
            f"v{row['brief_version']} | {row['direct_status']} |"
        )

    lines.extend([
        "",
        "## 2. Инварианты безопасности и экономики",
        "",
        "- **ЕПК API v501 строго `SUSPENDED`:** ни одна кампания не запускает показы автоматически.",
        "- **Запрет роста бюджета:** увеличение `weekly_budget` сверх текущего блокируется до ручного подтверждения.",
        "- **`UNKNOWN` без повторной отправки:** при таймауте/`5xx` повторная выгрузка блокируется до read-only сверки.",
        "- **1-click Rollback:** черновые кампании v501 приостанавливаются и удаляются после явного подтверждения.",
        "- **`MEASUREMENT_SUSPECT`:** при проблемах Метрики площадки отправляются в review, а не в жёсткие исключения.",
        "- **Автономное ядро (`core/`):** 0 импортов `portal`/`directpilot_mcp`, чистый stdlib, 0 PII в отчёте.",
        "",
        "## 3. Маршрутизация моделей и журналы ЕПК",
        "",
        "- `0 ₽` deterministic: `/preset`, `/launch`, `/dossier`",
        "- `light` (`z-ai/glm-5.3-flash`): `/copy`, `/creatives`, `/audit`",
        "- `strong` (`deepseek/deepseek-v4-flash`): `/semantics`, аналитика (+ schema-safe `manual_compat` для Haiku 5.5)",
        f"- **Создано `SUSPENDED`-кампаний по журналу:** {suspended_campaigns} · **UNKNOWN-инцидентов:** {unknown_runs} · **Откатов:** {rolled_back_runs}",
    ])

    return {
        "dossier": dossier,
        "markdown": "\n".join(lines) + "\n",
    }
