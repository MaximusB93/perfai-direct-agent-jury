"""Standalone verification suite for the exported perfai_direct_agent package."""

from __future__ import annotations

import asyncio
from pathlib import Path

from perfai_direct_agent import (
    ALLOWED_PROJECT_MODELS,
    HAIKU_MODEL,
    LIGHT_MODEL,
    NICHE_PRESETS,
    STRONG_MODEL,
    FileKnowledgeBase,
    MockDirectWrite,
    build_3niche_dossier,
    build_epk_v501_plan,
    build_tracking_health_input,
    compute_brief_hash,
    execute_epk_v501_sync,
    generate_creative_bundle,
    join_direct_and_metrika_placements,
    reconcile_epk_v501_sync,
    resolve_brief_versioning,
    resolve_smart_model_chain,
    retrieve_agent_rag,
    rollback_epk_v501_sync,
    route_task,
)


def test_smart_routing_tiers_and_haiku_compat():
    launch = resolve_smart_model_chain(
        agent_id="launch",
        requires_llm=False,
        default_primary=STRONG_MODEL,
        default_fallback=None,
        requested_model="auto",
    )
    assert launch.tier == "zero_rub" and launch.primary is None

    copy_auto = resolve_smart_model_chain(
        agent_id="copy",
        requires_llm=True,
        default_primary=LIGHT_MODEL,
        default_fallback=STRONG_MODEL,
        requested_model="auto",
    )
    assert (copy_auto.primary, copy_auto.fallback, copy_auto.tier) == (LIGHT_MODEL, STRONG_MODEL, "light")

    cr_auto = resolve_smart_model_chain(
        agent_id="creatives",
        requires_llm=True,
        default_primary=LIGHT_MODEL,
        default_fallback=STRONG_MODEL,
        requested_model="auto",
    )
    assert (cr_auto.primary, cr_auto.fallback, cr_auto.tier) == (LIGHT_MODEL, STRONG_MODEL, "light")

    sem_auto = resolve_smart_model_chain(
        agent_id="semantics",
        requires_llm=True,
        default_primary=STRONG_MODEL,
        default_fallback=LIGHT_MODEL,
        requested_model="auto",
    )
    assert (sem_auto.primary, sem_auto.fallback, sem_auto.tier) == (STRONG_MODEL, LIGHT_MODEL, "strong")

    assert HAIKU_MODEL in ALLOWED_PROJECT_MODELS
    haiku_analytics = resolve_smart_model_chain(
        agent_id="analytics",
        requires_llm=True,
        default_primary=STRONG_MODEL,
        default_fallback=None,
        requested_model=HAIKU_MODEL,
    )
    assert (haiku_analytics.primary, haiku_analytics.fallback, haiku_analytics.tier, haiku_analytics.selection_mode) == (
        STRONG_MODEL, None, "strong", "manual_compat"
    )

    haiku_copy = resolve_smart_model_chain(
        agent_id="copy",
        requires_llm=True,
        default_primary=LIGHT_MODEL,
        default_fallback=STRONG_MODEL,
        requested_model=HAIKU_MODEL,
    )
    assert (haiku_copy.primary, haiku_copy.fallback, haiku_copy.selection_mode) == (STRONG_MODEL, LIGHT_MODEL, "manual_compat")


def test_context_router_followup_and_reset():
    history = [{"result": {"agent_meta": {"agent_id": "copy"}}}]
    follow = route_task("сделай покороче", history)
    assert follow.agent_id == "copy" and follow.follow_up is True

    reset = route_task("Сколько визитов было вчера в Метрике?", history)
    assert reset.agent_id == "analytics" and reset.follow_up is False

    assert route_task("Сделай 3 баннера и видеосценарий 8с для РСЯ").agent_id == "creatives"
    assert route_task("/preset ecom").agent_id == "preset"


def test_creatives_bundle_epk_sync_and_brief_versioning():
    assert set(NICHE_PRESETS.keys()) == {"services", "ecom", "b2b"}
    bundle = generate_creative_bundle(
        brand="Тест <script>",
        headline="Установка от 9 900 ₽",
        subline="Гарантия 3 года",
        proof_fact="Выезд за 2 часа",
        forbidden_claims=["бесплатно навсегда"],
        niche="services",
    )
    assert len(bundle["banners"]) == 3
    for b in bundle["banners"]:
        assert b["text_area_pct"] <= 24.5
        assert "<script" not in b["svg_content"].lower()
    assert bundle["video_script"]["mute_safe"] is True
    assert 5 <= bundle["video_script"]["duration_sec"] <= 10

    brief_v1 = {"name": "Тест", "niche": "services", "landing_url": "https://klimat.test-site.ru", "offers": ["Оффер 1"], "weekly_budget": 20000, "target_cpa": 2000}
    h1 = compute_brief_hash(brief_v1)
    history = [{"result": {"agent_artifacts": {"copy": {"brief_version": 1, "built_from_brief_hash": h1}}}}]
    brief_v2 = {**brief_v1, "offers": ["Оффер 2"]}
    ver = resolve_brief_versioning(history, brief_v2)
    assert ver["brief_version"] == 2 and ver["is_stale"] is True and ver["stale_artifacts"] == ["copy"]

    plan = build_epk_v501_plan(
        account_id="acc-1",
        project_name="Тест",
        landing_url="https://klimat.test-site.ru",
        brief_version=2,
        brief_hash=ver["brief_hash"],
        semantics={
            "campaigns": [
                {"name": "Поиск", "type": "UNIFIED_CAMPAIGN", "placements": ["SEARCH"], "ad_groups": [{"name": "G1", "keywords": ["к1"]}]},
                {"name": "РСЯ", "type": "UNIFIED_CAMPAIGN", "placements": ["RSYA"], "ad_groups": [{"name": "G2", "keywords": ["к2"]}]},
            ]
        },
        copy_payload={"ads": [{"title1": "Заголовок", "title2": "Второй", "body": "Текст объявления для проверки."}]},
        weekly_budget=20000,
        target_cpa=2000,
    )
    assert plan["initial_status"] == "SUSPENDED" and not plan["blockers"]
    assert plan["payloads"]["campaigns_add"][0]["UnifiedCampaign"]["BiddingStrategy"]["Search"]["BiddingStrategyType"] == "AVERAGE_CPA"
    assert plan["payloads"]["campaigns_add"][0]["UnifiedCampaign"]["BiddingStrategy"]["Network"] == {"BiddingStrategyType": "SERVING_OFF"}
    assert plan["payloads"]["campaigns_add"][1]["UnifiedCampaign"]["BiddingStrategy"]["Search"] == {"BiddingStrategyType": "SERVING_OFF"}
    assert plan["payloads"]["campaigns_add"][1]["UnifiedCampaign"]["BiddingStrategy"]["Network"]["BiddingStrategyType"] == "AVERAGE_CPA"
    writer = MockDirectWrite(mode="ok")
    res1 = asyncio.run(execute_epk_v501_sync(plan, writer, approved_by_owner=True))
    res2 = asyncio.run(execute_epk_v501_sync(plan, writer, approved_by_owner=True))
    assert res1["status"] == "applied_suspended" and res2["status"] == "idempotent_skip"
    unk_writer = MockDirectWrite(mode="unknown")
    res_unk = asyncio.run(execute_epk_v501_sync(plan, unk_writer, approved_by_owner=True))
    assert res_unk["status"] == "UNKNOWN" and res_unk["retried"] is False
    rec = asyncio.run(reconcile_epk_v501_sync(plan, writer))
    assert rec["status"] == "reconciled_found" and rec["created_campaign_ids"] == ["cmp_mock_1", "cmp_mock_2"]
    rb_blocked = asyncio.run(rollback_epk_v501_sync(["cmp_mock_1", "cmp_mock_2"], writer, approved_by_owner=False))
    assert rb_blocked["status"] == "blocked"
    rb_ok = asyncio.run(rollback_epk_v501_sync(["cmp_mock_1", "cmp_mock_2"], writer, approved_by_owner=True))
    assert rb_ok["status"] == "rolled_back" and rb_ok["deleted_campaign_ids"] == ["cmp_mock_1", "cmp_mock_2"]
    dossier = build_3niche_dossier(epk_runs=[res1])
    assert dossier["dossier"]["niches_covered"] == 3 and "Услуги" in dossier["markdown"]
    assert dossier["dossier"]["cost_summary"]["total_cost_rub"] == "0"
    assert dossier["dossier"]["efficiency_summary"]["manual_actions_total"] == 1
    assert dossier["dossier"]["efficiency_summary"]["estimated_minutes_saved"] == 45
    assert dossier["dossier"]["efficiency_summary"]["is_estimate"] is True
    empty_dossier = build_3niche_dossier()
    assert empty_dossier["dossier"]["efficiency_summary"]["estimated_minutes_saved"] == 0
    assert empty_dossier["dossier"]["efficiency_summary"]["manual_actions_total"] == 0
    assert route_task("/dossier").agent_id == "dossier"


def test_rag_cards_and_audit_join():
    kb_dir = Path(__file__).resolve().parents[1] / "perfai_direct_agent" / "knowledge_cards"
    kb = FileKnowledgeBase(kb_dir)
    rag = retrieve_agent_rag(kb, agent_id="copy", niche="restricted", query="объявления медицина", limit=3)
    assert "moderation_restricted_medicine_finance" in rag["card_ids"]

    joined, meta = join_direct_and_metrika_placements(
        [{"placement": "com.junk.game", "clicks": 40, "spend": 2000, "conversions": None}],
        [{"placement": "com.junk.game", "visits": 38, "bounce_rate_pct": 80, "avg_visit_duration_sec": 9, "goal_reaches": 0}],
        has_goal=True,
    )
    assert meta["matched_count"] == 1 and joined[0]["conversions"] == 0

    health = build_tracking_health_input(
        [{"clicks": 45}],
        {"evidence": [{"metrics": {"avg_visit_duration_sec": 55}}]},
        {"evidence": [{"goals_metrics": [{"goal_id": "1", "name": "Лид", "reaches": 0, "conversion_rate_pct": 0.0}]}]},
    )
    assert health["verified"] is True and health["payload"]["avg_time_sec"] == 55.0


def test_top5_standalone_enhancements():
    from perfai_direct_agent.creatives import render_banner_svg
    from perfai_direct_agent.epk_sync import sanitize_direct_keyword

    # 35-char per-word limit in Direct keyword sanitization
    assert sanitize_direct_keyword("а" * 40) == ""
    assert sanitize_direct_keyword("купить " + "б" * 40) == "купить"
    assert len(sanitize_direct_keyword("в" * 35)) == 35

    # Empty retargeting group skipped + campaign NegativeKeywords & safe Settings
    plan = build_epk_v501_plan(
        account_id="acc-2",
        project_name="Demo",
        landing_url="https://demo-real.ru/",
        brief_version=1,
        brief_hash="h2",
        semantics={
            "campaigns": [
                {
                    "name": "ЕПК Поиск | Demo",
                    "placements": ["SEARCH"],
                    "negative_keywords": ["бесплатно", "скачать"],
                    "ad_groups": [{"name": "G1", "keywords": ["купить товар"]}],
                },
                {
                    "name": "ЕПК РСЯ | Demo",
                    "placements": ["RSYA"],
                    "ad_groups": [
                        {"name": "Broad", "keywords": ["товар"]},
                        {"name": "Retargeting", "intent": "retargeting"},
                    ],
                },
            ]
        },
        copy_payload={"ads": [{"title1": "Заголовок", "title2": "Подзаголовок", "body": "Описание товара для теста."}]},
        weekly_budget=25000,
        target_cpa=2000,
        geo="Москва",
    )
    assert any(w["code"] == "EMPTY_AD_GROUP_SKIPPED" for w in plan["warnings"])
    assert plan["payloads"]["campaigns_add"][0]["NegativeKeywords"]["Items"] == ["бесплатно", "скачать"]
    opts = {s["Option"]: s["Value"] for s in plan["payloads"]["campaigns_add"][0]["UnifiedCampaign"]["Settings"]}
    assert opts["ALTERNATIVE_TEXTS_ENABLED"] == "NO"
    assert "ENABLE_AREA_OF_INTEREST_TARGETING" not in opts
    assert opts["ENABLE_SITE_MONITORING"] == "YES"
    assert any(w["code"] == "LOCAL_GEO_MANUAL_CHECK" for w in plan["warnings"])
    assert len(plan["payloads"]["adgroups_add"]) == 2

    # Real error reason surfaced instead of generic metrika_unavailable
    th = build_tracking_health_input(
        [{"clicks": 40}],
        None,
        {"state": "partial", "evidence": [{"reason": "provider_rate_limited", "complete": False}]},
    )
    assert th["verified"] is False and th["reason"] == "provider_rate_limited"

    # RAG guidance preserves bullets/tables beyond 1 line
    kb_dir = Path(__file__).resolve().parents[1] / "perfai_direct_agent" / "knowledge_cards"
    rag = retrieve_agent_rag(FileKnowledgeBase(kb_dir), agent_id="audit", niche="services", query="антифрод РСЯ", limit=2)
    assert any(len(entry["guidance"]) > 230 for entry in rag["prompt_block"])

    # Creative badge counted inside <=24.5% safe-zone + subline wraps cleanly
    for ratio in ("1:1", "16:9", "3:4"):
        b = render_banner_svg(
            ratio=ratio,
            brand="DEMO",
            headline="Умный носимый гаджет для сна и концентрации внимания",
            subline="Длинный подзаголовок для проверки переноса текста до кнопки CTA",
            cta="Заказать",
        )
        assert b["text_area_pct"] <= 24.5

    # Dossier aggregates real 3-project entries + epk_runs + cost & manual actions
    res = build_3niche_dossier(
        entries=[
            {"niche": "services", "name": "Проект Услуги", "geo": "СПб", "weekly_budget": 100000, "target_cpa": 2000},
            {"niche": "ecom", "name": "Проект E-com", "geo": "РФ", "weekly_budget": 50000, "target_cpa": 3000},
            {"niche": "b2b", "name": "Проект B2B", "geo": "РФ", "weekly_budget": 80000, "target_cpa": 5000},
        ],
        epk_runs=[{"status": "applied_suspended", "created_campaign_ids": ["1", "2"]}],
    )
    assert res["dossier"]["suspended_campaigns_count"] == 2
    assert {r["name"] for r in res["dossier"]["niches"]} == {"Проект Услуги", "Проект E-com", "Проект B2B"}


def test_wave2_brief_overrides_router_geo_and_dossier_rounding():
    from perfai_direct_agent.brief_overrides import extract_thread_brief_overrides
    from perfai_direct_agent.epk_sync import _resolve_region_ids
    from perfai_direct_agent.portfolio_dossier import _fmt_rub_str

    # Thread-level brief overrides: budget, CPA (ignores question), geo, UTP/offers, forbidden, colors
    overrides = extract_thread_brief_overrides(
        history=[{"message": "Убери СПб, оставь только Казань. Цвета #112233 и #AABBCC."}],
        current_message=(
            "Обнови бриф: недельный бюджет 75000 ₽, целевой CPA 3500 ₽, "
            "УТП — доставка за 2 часа, запрещено обещать бесплатно навсегда. "
            "Почему CPA вырос до 5000?"
        ),
    )
    assert overrides["weekly_budget"] == 75000
    assert overrides["total_budget"] == 300000
    assert overrides["target_cpa"] == 3500
    assert overrides["geo"] == "Казань"
    assert "доставка за 2 часа" in overrides["offers"]
    assert "бесплатно навсегда" in overrides["forbidden_claims"]
    assert overrides["brand_colors"] == ["#112233", "#AABBCC"]

    geo_overrides = extract_thread_brief_overrides(history=[], current_message="Гео: Москва и МО")
    assert geo_overrides["geo"] == "Москва и МО"

    quoted_overrides = extract_thread_brief_overrides(
        history=[], current_message='Добавь оффер «Монтаж за 1 день»'
    )
    assert "Монтаж за 1 день" in quoted_overrides["offers"]

    # Router Wave 2A/2B/2C intents and guards
    daily = route_task("/daily-check")
    assert daily.agent_id == "daily_check" and daily.explicit_command is True
    assert (
        route_task("Обнови бриф: недельный бюджет 75000 ₽, УТП — доставка за 2 часа").agent_id
        == "brief_update"
    )
    assert (
        route_task("Какая аудитория дала больше конверсий после оптимизации?").agent_id
        == "analytics"
    )
    assert route_task("Проведи аудит и оптимизацию площадок РСЯ").agent_id == "audit"

    # Expanded Russian geo region resolution + clean EMPTY_AD_GROUP_SKIPPED wording
    assert _resolve_region_ids("Москва и МО") == [1]
    assert _resolve_region_ids("только Москва") == [213]
    assert _resolve_region_ids("Казань") == [43]
    assert _resolve_region_ids("Екатеринбург и Уфа") == [54, 172]
    assert _resolve_region_ids("") == [225]

    plan = build_epk_v501_plan(
        account_id="acc-wave2",
        project_name="Demo Wave2",
        landing_url="https://demo-real.ru/",
        brief_version=1,
        brief_hash="hw2",
        semantics={
            "campaigns": [
                {
                    "name": "ЕПК РСЯ | Demo",
                    "placements": ["RSYA"],
                    "ad_groups": [{"name": "Retargeting", "intent": "retargeting"}],
                }
            ]
        },
        copy_payload={"ads": [{"title1": "Заголовок", "title2": "Подзаголовок", "body": "Описание."}]},
        weekly_budget=25000,
        target_cpa=2000,
        geo="Москва",
    )
    empty_warnings = [w for w in plan["warnings"] if w["code"] == "EMPTY_AD_GROUP_SKIPPED"]
    assert empty_warnings and "TODO:" not in empty_warnings[0]["message"]

    # Dossier currency rounding and weekly_budget/target_cpa alias merge
    assert _fmt_rub_str("7.934") == "7.93"
    assert _fmt_rub_str("0.004") == "<0.01"
    assert _fmt_rub_str("10.00") == "10"
    assert _fmt_rub_str("-1") == "0"

    dossier = build_3niche_dossier(
        entries=[{"niche": "ecom", "name": "Магазин X", "weekly_budget": 45000, "target_cpa": 1500}],
        cost_summary={"total_cost_rub": "7.934"},
    )
    assert dossier["dossier"]["cost_summary"]["total_cost_rub"] == "7.93"
    ecom_entry = next(r for r in dossier["dossier"]["niches"] if r["niche"] == "ecom")
    assert ecom_entry["weekly_budget_rub"] == 45000.0
    assert ecom_entry["target_cpa_rub"] == 1500.0
