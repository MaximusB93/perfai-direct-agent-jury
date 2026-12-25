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
