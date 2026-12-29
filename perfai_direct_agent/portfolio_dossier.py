"""Zero-dependency 3-niche Clickise jury dossier generator (JSON + Markdown, 0 PII)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from .brief_state import NICHE_PRESETS

NICHE_LABELS_RU = {
    "services": "Услуги",
    "ecom": "E-com",
    "b2b": "B2B",
}

EST_MINUTES_SAVED: dict[str, tuple[str, int]] = {
    "epk_sync_confirmed": ("Выгрузка ЕПК (SUSPENDED) вместо ручной сборки в Коммандере", 45),
    "epk_rollback": ("1-click откат кампаний ЕПК", 5),
    "opt_action_confirmed": ("Подтверждённое действие оптимизации Агента 4", 15),
    "opt_action_auto": ("Автодействие оптимизации Агента 4 в пределах лимитов", 15),
    "artifact_semantics": ("Подбор семантики и минус-слов (/semantics)", 30),
    "artifact_copy": ("Тексты объявлений 56/30/81 (/copy)", 25),
    "artifact_creatives": ("Пакет креативов 1:1 / 16:9 / 3:4 и сценарий видео (/creatives)", 40),
    "artifact_audit": ("Аудит площадок и запросов с Метрикой (/audit)", 30),
    "artifact_campaign_pipeline": ("Полный цикл подготовки кампании (/campaign)", 60),
    "artifact_dossier": ("Сборка досье 3 ниш (/dossier)", 20),
}
_AGENT_TO_EST_KEY = {
    "semantics": "artifact_semantics",
    "copy": "artifact_copy",
    "creatives": "artifact_creatives",
    "audit": "artifact_audit",
    "campaign_pipeline": "artifact_campaign_pipeline",
    "dossier": "artifact_dossier",
}
_ESTIMATION_NOTE = (
    "Оценочные ориентиры трудозатрат относительно ручной работы в Директе и Коммандере "
    "(не фактический хронометраж)."
)


def _fmt_rub_str(raw: Any) -> str:
    if isinstance(raw, bool) or raw is None:
        return "0"
    try:
        dec = Decimal(str(raw).strip())
    except (InvalidOperation, ValueError):
        return "0"
    if not dec.is_finite() or dec <= 0:
        return "0"
    if dec < Decimal("0.01"):
        return "<0.01"
    try:
        quantized = dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except InvalidOperation:
        return "0"
    if quantized == quantized.to_integral_value():
        return str(int(quantized))
    return format(quantized, "f")


def _nonneg_int(raw: Any) -> int:
    if isinstance(raw, bool) or raw is None:
        return 0
    try:
        return max(0, int(raw))
    except (TypeError, ValueError):
        return 0


def _build_cost_summary(cost_summary: dict[str, Any] | None) -> dict[str, Any]:
    raw = cost_summary if isinstance(cost_summary, dict) else {}
    return {
        "currency": "RUB",
        "total_cost_rub": _fmt_rub_str(raw.get("total_cost_rub")),
        "turns_count": _nonneg_int(raw.get("turns_count")),
        "known_turns_count": _nonneg_int(raw.get("known_turns_count")),
        "zero_rub_turns_count": _nonneg_int(raw.get("zero_rub_turns_count")),
        "unknown_cost_turns": _nonneg_int(raw.get("unknown_cost_turns")),
        "pending_cost_turns": _nonneg_int(raw.get("pending_cost_turns")),
        "llm_calls_count": _nonneg_int(raw.get("llm_calls_count")),
    }


def _build_efficiency_summary(
    *,
    epk_runs: list[dict[str, Any]],
    optimization_runs: list[dict[str, Any]],
    artifact_counts: dict[str, int] | None,
) -> dict[str, Any]:
    epk_confirmations = 0
    epk_rollbacks = 0
    budget_locks = 0
    unknown_reconcile_needed = 0
    for run in epk_runs:
        status = str(run.get("status") or "")
        blockers = run.get("blockers") or []
        if status in {"applied_suspended", "reconciled_found"}:
            epk_confirmations += 1
        elif status == "rolled_back":
            epk_rollbacks += 1
        elif status == "UNKNOWN":
            unknown_reconcile_needed += 1
        if (
            str(run.get("reason") or "") == "BUDGET_INCREASE_LOCKED"
            or (isinstance(blockers, list) and "BUDGET_INCREASE_LOCKED" in blockers)
        ):
            budget_locks += 1

    opt_confirmations = 0
    opt_auto_runs = 0
    opt_actions_confirmed = 0
    opt_actions_auto = 0
    for run in optimization_runs:
        status = str(run.get("status") or "")
        mode = str(run.get("mode") or "confirm_only")
        action_type = str(run.get("action_type") or "")
        if action_type == "increase_total_budget" and status in {"blocked", "rejected"}:
            budget_locks += 1
            continue
        if status == "UNKNOWN":
            unknown_reconcile_needed += 1
            continue
        if status not in {"applied", "reconciled_applied", "rolled_back"}:
            continue
        applied_units = _nonneg_int(run.get("applied_count"))
        if applied_units <= 0:
            actions_list = run.get("actions")
            applied_units = len(actions_list) if isinstance(actions_list, list) and actions_list else 1
        if mode == "auto" and status != "rolled_back":
            opt_auto_runs += 1
            opt_actions_auto += applied_units
        else:
            opt_confirmations += 1
            opt_actions_confirmed += applied_units

    raw_counts = artifact_counts if isinstance(artifact_counts, dict) else {}
    est_counts: dict[str, int] = {
        "epk_sync_confirmed": epk_confirmations,
        "epk_rollback": epk_rollbacks,
        "opt_action_confirmed": opt_actions_confirmed,
        "opt_action_auto": opt_actions_auto,
    }
    for agent_id, est_key in _AGENT_TO_EST_KEY.items():
        cnt = _nonneg_int(raw_counts.get(agent_id))
        if cnt:
            est_counts[est_key] = cnt

    breakdown: list[dict[str, Any]] = []
    total_minutes = 0
    for est_key, (label, rate) in EST_MINUTES_SAVED.items():
        cnt = est_counts.get(est_key, 0)
        if cnt <= 0:
            continue
        saved = cnt * rate
        total_minutes += saved
        breakdown.append({
            "kind": est_key,
            "label": label,
            "count": cnt,
            "minutes_saved_each": rate,
            "est_minutes_saved": saved,
        })

    manual_actions_total = (
        epk_confirmations + epk_rollbacks + opt_confirmations + budget_locks + unknown_reconcile_needed
    )
    return {
        "manual_actions_total": manual_actions_total,
        "epk_confirmations": epk_confirmations,
        "epk_rollbacks": epk_rollbacks,
        "opt_confirmations": opt_confirmations,
        "opt_auto_runs": opt_auto_runs,
        "budget_locks_triggered": budget_locks,
        "unknown_reconcile_needed": unknown_reconcile_needed,
        "estimated_minutes_saved": total_minutes,
        "estimated_hours_saved": round(total_minutes / 60, 1),
        "is_estimate": True,
        "estimation_note": _ESTIMATION_NOTE,
        "breakdown": breakdown,
    }


def build_3niche_dossier(
    entries: list[dict[str, Any]] | None = None,
    *,
    active_project: dict[str, Any] | None = None,
    epk_runs: list[dict[str, Any]] | None = None,
    cost_summary: dict[str, Any] | None = None,
    optimization_runs: list[dict[str, Any]] | None = None,
    artifact_counts: dict[str, int] | None = None,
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
            merged_item = dict(item)
            if "weekly_budget" in merged_item and "weekly_budget_rub" not in merged_item:
                merged_item["weekly_budget_rub"] = float(merged_item["weekly_budget"] or by_niche[nkey]["weekly_budget_rub"])
            if "target_cpa" in merged_item and "target_cpa_rub" not in merged_item:
                merged_item["target_cpa_rub"] = float(merged_item["target_cpa"] or by_niche[nkey]["target_cpa_rub"])
            by_niche[nkey].update(merged_item)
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
    opt_runs = [r for r in (optimization_runs or []) if isinstance(r, dict)]
    norm_cost = _build_cost_summary(cost_summary)
    efficiency = _build_efficiency_summary(
        epk_runs=runs,
        optimization_runs=opt_runs,
        artifact_counts=artifact_counts,
    )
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
        "cost_summary": norm_cost,
        "efficiency_summary": efficiency,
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

    cost_line = (
        f"- **Подтверждённые расходы AI/API по проекту:** {norm_cost['total_cost_rub']} ₽ "
        f"(ходов: {norm_cost['turns_count']}, LLM-вызовов: {norm_cost['llm_calls_count']}, "
        f"`0 ₽`-ходов: {norm_cost['zero_rub_turns_count']})"
    )
    if norm_cost["unknown_cost_turns"] > 0:
        cost_line += f" · **Стоимость уточняется:** {norm_cost['unknown_cost_turns']} ход."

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
        "",
        "## 4. Стоимость AI/API и экономия времени",
        "",
        cost_line,
        (
            f"- **Ручных действий (подтверждения и проверки):** {efficiency['manual_actions_total']} "
            f"(ЕПК: {efficiency['epk_confirmations']}, откатов: {efficiency['epk_rollbacks']}, "
            f"Агент 4 confirm: {efficiency['opt_confirmations']}, auto: {efficiency['opt_auto_runs']}, "
            f"блокировок бюджета: {efficiency['budget_locks_triggered']}, "
            f"требуют сверки UNKNOWN: {efficiency['unknown_reconcile_needed']})"
        ),
    ])
    if efficiency["breakdown"]:
        lines.extend([
            "",
            "| Операция | Кол-во | Норма, мин | Оценка, мин |",
            "| --- | ---: | ---: | ---: |",
        ])
        for item in efficiency["breakdown"]:
            lines.append(
                f"| {item['label']} | {item['count']} | {item['minutes_saved_each']} | {item['est_minutes_saved']} |"
            )
        lines.extend([
            "",
            (
                f"**Итого оценка сэкономленного времени:** ~{efficiency['estimated_minutes_saved']} мин "
                f"(~{efficiency['estimated_hours_saved']:.1f} ч). _{efficiency['estimation_note']}_"
            ),
        ])
    else:
        lines.append(
            f"- **Оценка сэкономленного времени:** 0 мин (нет подтверждённых операций в текущем срезе). _{efficiency['estimation_note']}_"
        )

    return {
        "dossier": dossier,
        "markdown": "\n".join(lines) + "\n",
    }
