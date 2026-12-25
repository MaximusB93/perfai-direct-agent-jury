"""Pure Direct + Metrika join helpers and MEASUREMENT_SUSPECT tracking health builder."""

from __future__ import annotations

from typing import Any


def normalize_placement_key(raw: Any) -> str:
    text = " ".join(str(raw or "").casefold().split())
    if text.startswith("www."):
        text = text[4:]
    return text


def normalize_query_key(raw: Any) -> str:
    return " ".join(str(raw or "").casefold().split())


def extract_metrika_placements(report: dict[str, Any] | None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Extract Metrika direct_placements breakdown rows and metadata."""
    if not isinstance(report, dict):
        return [], {"has_data": False, "has_goal": False, "goal_id": None, "goal_name": None, "goal_tier": None, "metrics": {}}
    evidence = [item for item in (report.get("evidence") or []) if isinstance(item, dict)]
    if not evidence:
        return [], {"has_data": False, "has_goal": False, "goal_id": None, "goal_name": None, "goal_tier": None, "metrics": {}}

    rows: list[dict[str, Any]] = []
    goal_id: str | None = None
    goal_name: str | None = None
    goal_tier: str | None = None
    metrics: dict[str, Any] = {}
    has_goal = False
    for item in evidence:
        if not metrics and isinstance(item.get("metrics"), dict):
            metrics = dict(item["metrics"])
        if goal_id is None and item.get("goal_id"):
            goal_id = str(item["goal_id"])
        if goal_name is None and item.get("goal_name"):
            goal_name = str(item["goal_name"])
        if goal_tier is None and item.get("goal_tier"):
            goal_tier = str(item["goal_tier"])
        if item.get("goal_name"):
            has_goal = True
        for row in item.get("breakdown") or []:
            if not isinstance(row, dict):
                continue
            rows.append(row)
            if "goal_reaches" in row and row.get("goal_reaches") is not None:
                has_goal = True

    return rows, {
        "has_data": bool(rows or metrics),
        "has_goal": has_goal,
        "goal_id": goal_id,
        "goal_name": goal_name,
        "goal_tier": goal_tier,
        "metrics": metrics,
    }


def extract_metrika_search_phrases(report: dict[str, Any] | None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Extract Metrika direct_search_phrases breakdown rows and metadata."""
    return extract_metrika_placements(report)


def join_direct_and_metrika_placements(
    direct_placements: list[dict[str, Any]],
    metrika_rows: list[dict[str, Any]],
    *,
    has_goal: bool,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Enrich Direct RSYA placements with Metrika behavior & goal conversions.

    Honesty invariant: unmatched Direct rows keep `conversions = None` (unless Direct itself
    already supplied a conversion count). Never invent 0 conversions for missing Metrika rows.
    """
    by_key: dict[str, dict[str, Any]] = {}
    for m in metrika_rows or []:
        if not isinstance(m, dict):
            continue
        key = normalize_placement_key(m.get("placement") or m.get("label"))
        if not key or key in {"не определено", "неизвестно"}:
            continue
        prev = by_key.get(key)
        if prev is None or int(m.get("visits") or 0) > int(prev.get("visits") or 0):
            by_key[key] = m

    enriched: list[dict[str, Any]] = []
    matched = 0
    for d in direct_placements or []:
        row = dict(d)
        key = normalize_placement_key(row.get("placement") or row.get("domain"))
        m = by_key.get(key)
        if m is not None:
            matched += 1
            if m.get("visits") is not None:
                row["visits"] = int(m["visits"])
            if m.get("bounce_rate_pct") is not None:
                row["bounce_rate"] = float(m["bounce_rate_pct"])
            if m.get("avg_visit_duration_sec") is not None:
                row["avg_time_sec"] = float(m["avg_visit_duration_sec"])
            if m.get("avg_page_depth") is not None:
                row["avg_page_depth"] = float(m["avg_page_depth"])
            if has_goal and m.get("goal_reaches") is not None:
                row["conversions"] = int(m["goal_reaches"])
        enriched.append(row)

    return enriched, {
        "matched_count": matched,
        "conversion_data_available": any(r.get("conversions") is not None for r in enriched),
    }


def join_direct_and_metrika_search_terms(
    direct_queries: list[dict[str, Any]],
    metrika_rows: list[dict[str, Any]],
    *,
    has_goal: bool,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Enrich Direct search terms with Metrika goal conversions without inventing zeros."""
    by_key: dict[str, dict[str, Any]] = {}
    for m in metrika_rows or []:
        if not isinstance(m, dict):
            continue
        key = normalize_query_key(m.get("query") or m.get("name"))
        if not key or key in {"не определено", "неизвестно"}:
            continue
        prev = by_key.get(key)
        if prev is None or int(m.get("visits") or 0) > int(prev.get("visits") or 0):
            by_key[key] = m

    enriched: list[dict[str, Any]] = []
    matched = 0
    for d in direct_queries or []:
        row = dict(d)
        key = normalize_query_key(row.get("query"))
        m = by_key.get(key)
        if m is not None:
            matched += 1
            if m.get("visits") is not None:
                row["visits"] = int(m["visits"])
            if m.get("bounce_rate_pct") is not None:
                row["bounce_rate"] = float(m["bounce_rate_pct"])
            if has_goal and m.get("goal_reaches") is not None:
                row["conversions"] = int(m["goal_reaches"])
        enriched.append(row)

    return enriched, {
        "matched_count": matched,
        "conversion_data_available": any(r.get("conversions") is not None for r in enriched),
    }


def _safe_non_bool_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError, OverflowError):
        return None


def _extract_metrika_visits(report: dict[str, Any] | None) -> int | None:
    """Return total observed Metrika visits, or None if the report omits visit counts."""
    if not isinstance(report, dict):
        return None
    evidence = [item for item in (report.get("evidence") or []) if isinstance(item, dict)]
    if not evidence:
        return None
    metric_totals: list[int] = []
    for item in evidence:
        metrics = item.get("metrics")
        if isinstance(metrics, dict) and "visits" in metrics:
            parsed = _safe_non_bool_int(metrics.get("visits"))
            if parsed is not None:
                metric_totals.append(parsed)
    if metric_totals:
        return sum(metric_totals)
    row_totals: list[int] = []
    for item in evidence:
        for row in item.get("breakdown") or []:
            if isinstance(row, dict) and "visits" in row:
                parsed = _safe_non_bool_int(row.get("visits"))
                if parsed is not None:
                    row_totals.append(parsed)
    if row_totals:
        return sum(row_totals)
    return None


def _extract_report_clicks(report: dict[str, Any] | None) -> int:
    """Return total clicks across all rows/metrics of a Direct report (including Search rows)."""
    if not isinstance(report, dict):
        return 0
    evidence = [item for item in (report.get("evidence") or []) if isinstance(item, dict)]
    metric_total = 0
    row_total = 0
    for item in evidence:
        metrics = item.get("metrics")
        if isinstance(metrics, dict) and "clicks" in metrics:
            parsed = _safe_non_bool_int(metrics.get("clicks"))
            if parsed is not None:
                metric_total += max(0, parsed)
        for row in item.get("breakdown") or []:
            if isinstance(row, dict) and "clicks" in row:
                parsed = _safe_non_bool_int(row.get("clicks"))
                if parsed is not None:
                    row_total += max(0, parsed)
    return max(metric_total, row_total)


def _weighted_avg_time_sec(metrika_placements_report: dict[str, Any] | None) -> float:
    rows, meta = extract_metrika_placements(metrika_placements_report)
    top_avg = (meta.get("metrics") or {}).get("avg_visit_duration_sec")
    if top_avg is not None:
        return float(top_avg)
    total_visits = 0
    weighted = 0.0
    for row in rows:
        visits = int(row.get("visits") or 0)
        dur = row.get("avg_visit_duration_sec")
        if visits > 0 and dur is not None:
            total_visits += visits
            weighted += visits * float(dur)
    return round(weighted / total_visits, 1) if total_visits > 0 else 0.0


def build_tracking_health_input(
    direct_placements: list[dict[str, Any]],
    metrika_placements_report: dict[str, Any] | None,
    metrika_goals_report: dict[str, Any] | None,
    *,
    direct_search_queries: list[dict[str, Any]] | None = None,
    metrika_phrases_report: dict[str, Any] | None = None,
    direct_placements_report: dict[str, Any] | None = None,
    direct_search_report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble tracking_health input for MEASUREMENT_SUSPECT evaluation."""
    if not isinstance(metrika_goals_report, dict):
        return {"verified": False, "payload": None, "goal_name": None, "goal_id": None, "reason": "metrika_unavailable"}
    evidence = [item for item in (metrika_goals_report.get("evidence") or []) if isinstance(item, dict)]
    if not evidence:
        rep_reason = str(metrika_goals_report.get("state") or "").strip() or "metrika_unavailable"
        return {"verified": False, "payload": None, "goal_name": None, "goal_id": None, "reason": rep_reason}

    ev_reasons = list(
        dict.fromkeys(
            str(item.get("reason") or "").strip()
            for item in evidence
            if str(item.get("reason") or "").strip()
        )
    )
    has_goals_key = any("goals_metrics" in item and isinstance(item["goals_metrics"], list) for item in evidence)
    if not has_goals_key:
        if ev_reasons:
            return {"verified": False, "payload": None, "goal_name": None, "goal_id": None, "reason": ev_reasons[0]}
        if any(item.get("complete") is False for item in evidence):
            return {"verified": False, "payload": None, "goal_name": None, "goal_id": None, "reason": "goals_incomplete"}
        return {"verified": False, "payload": None, "goal_name": None, "goal_id": None, "reason": "goals_missing"}

    goals_metrics: list[dict[str, Any]] = []
    for item in evidence:
        for g in item.get("goals_metrics") or []:
            if isinstance(g, dict):
                goals_metrics.append(g)

    rsya_clicks = sum(int(p.get("clicks") or 0) for p in (direct_placements or []))
    search_clicks = sum(int(q.get("clicks") or 0) for q in (direct_search_queries or []))
    all_placement_clicks = _extract_report_clicks(direct_placements_report)
    all_search_clicks = _extract_report_clicks(direct_search_report)
    total_clicks = max(rsya_clicks + search_clicks, all_placement_clicks, all_search_clicks)

    avg_time_sec = _weighted_avg_time_sec(metrika_placements_report)
    if avg_time_sec <= 0.0 and metrika_phrases_report is not None:
        avg_time_sec = _weighted_avg_time_sec(metrika_phrases_report)

    observed_visits = [
        v for v in (_extract_metrika_visits(metrika_placements_report), _extract_metrika_visits(metrika_phrases_report))
        if v is not None
    ]
    metrika_visits = max(observed_visits) if observed_visits else None

    if not goals_metrics:
        return {
            "verified": True,
            "payload": {
                "status": "BROKEN",
                "clicks": total_clicks,
                "conversions": 0,
                "avg_time_sec": avg_time_sec,
                "metrika_visits": metrika_visits,
            },
            "goal_name": None,
            "goal_id": None,
            "reason": "no_active_goals",
        }

    primary = goals_metrics[0]
    goal_name = str(primary.get("name")) if primary.get("name") else None
    goal_id = str(primary.get("goal_id")) if primary.get("goal_id") else None

    if total_clicks == 0 and (metrika_visits is None or metrika_visits == 0):
        return {
            "verified": False,
            "payload": None,
            "goal_name": goal_name,
            "goal_id": goal_id,
            "reason": "no_direct_traffic_data",
        }

    if primary.get("ad_reaches") is not None:
        convs = int(primary["ad_reaches"])
    else:
        convs = int(primary.get("reaches") or 0)
    if primary.get("ad_conversion_rate_pct") is not None:
        curr_cr = float(primary["ad_conversion_rate_pct"])
    else:
        curr_cr = float(primary.get("conversion_rate_pct") or 0.0)
    hist_cr = float(primary.get("previous_cr_pct") or 0.0)

    payload: dict[str, Any] = {
        "status": "OK",
        "clicks": total_clicks,
        "conversions": convs,
        "avg_time_sec": avg_time_sec,
        "historical_cr_pct": hist_cr,
        "current_cr_pct": curr_cr,
    }
    if metrika_visits is not None:
        payload["metrika_visits"] = metrika_visits

    return {
        "verified": True,
        "payload": payload,
        "goal_name": goal_name,
        "goal_id": goal_id,
        "reason": None,
    }
