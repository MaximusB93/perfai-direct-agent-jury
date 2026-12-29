"""Zero-dependency 1-command offline demo for the PerfAI Direct Agent standalone core.

Runs entirely on Python 3.11+ stdlib and in-memory mocks (0 RUB, 0 network calls, 0 PII).

Usage:
    python examples/run_demo.py
    python examples/run_demo.py --write-examples
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from perfai_direct_agent import (  # noqa: E402
    HAIKU_MODEL,
    LIGHT_MODEL,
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
from perfai_direct_agent.brief_overrides import extract_thread_brief_overrides  # noqa: E402
from perfai_direct_agent.png_banner import render_branded_png_bytes  # noqa: E402


async def run_demo(*, write_examples: bool = False) -> int:
    print("=== PerfAI Direct Agent — Offline Jury Demo (0 RUB, stdlib + mocks) ===\n")

    # 1. Context router & smart model routing
    r_launch = route_task("/launch")
    r_daily = route_task("/daily-check")
    r_brief = route_task("Обнови бриф: недельный бюджет 40000 ₽")
    r_retro = route_task("Какая аудитория дала больше конверсий после оптимизации?")
    history = [{"result": {"agent_meta": {"agent_id": "copy"}}}]
    r_follow = route_task("сделай покороче", history)
    m_launch = resolve_smart_model_chain(
        agent_id="launch",
        requires_llm=False,
        default_primary=STRONG_MODEL,
        default_fallback=None,
        requested_model="auto",
    )
    m_copy = resolve_smart_model_chain(
        agent_id="copy",
        requires_llm=True,
        default_primary=LIGHT_MODEL,
        default_fallback=STRONG_MODEL,
        requested_model="auto",
    )
    m_sem = resolve_smart_model_chain(
        agent_id="semantics",
        requires_llm=True,
        default_primary=STRONG_MODEL,
        default_fallback=LIGHT_MODEL,
        requested_model="auto",
    )
    m_haiku = resolve_smart_model_chain(
        agent_id="analytics",
        requires_llm=True,
        default_primary=STRONG_MODEL,
        default_fallback=None,
        requested_model=HAIKU_MODEL,
    )
    assert r_launch.agent_id == "launch"
    assert r_daily.agent_id == "daily_check"
    assert r_brief.agent_id == "brief_update"
    assert r_retro.agent_id == "analytics"
    assert r_follow.agent_id == "copy" and r_follow.follow_up is True
    assert m_launch.tier == "zero_rub" and m_launch.primary is None
    assert m_copy.tier == "light" and m_sem.tier == "strong"
    assert m_haiku.selection_mode == "manual_compat"
    print(
        "[1/7] Router & models OK: "
        f"/launch -> {m_launch.tier} (0 RUB), "
        f"/daily-check -> {r_daily.agent_id}, "
        f"brief -> {r_brief.agent_id}, "
        f"retro -> {r_retro.agent_id}, "
        f"copy -> {m_copy.primary}, "
        f"semantics -> {m_sem.primary}, "
        f"haiku -> {m_haiku.selection_mode} ({m_haiku.primary}), "
        f"follow-up -> {r_follow.agent_id}"
    )

    # 2. Brief versioning, thread-level brief overrides & cascading is_stale
    brief_v1 = {
        "name": "КлиматМастер — демо",
        "niche": "services",
        "landing_url": "https://klimat.test-site.ru",
        "offers": ["Монтаж сплит-систем за 1 день"],
        "weekly_budget": 25000,
        "target_cpa": 2200,
    }
    hash_v1 = compute_brief_hash(brief_v1)
    ver_history = [
        {"result": {"agent_artifacts": {"copy": {"brief_version": 1, "built_from_brief_hash": hash_v1}}}}
    ]
    overrides = extract_thread_brief_overrides(
        history=[],
        current_message=(
            "Обнови бриф: недельный бюджет 35000 ₽, гео: Москва и МО, "
            "УТП — монтаж за 1 день, запрещено обещать бесплатно навсегда"
        ),
    )
    assert overrides["weekly_budget"] == 35000
    assert overrides["geo"] == "Москва и МО"
    assert "монтаж за 1 день" in overrides["offers"]
    assert "бесплатно навсегда" in overrides["forbidden_claims"]
    brief_v2 = {
        **brief_v1,
        "weekly_budget": overrides["weekly_budget"],
        "geo": overrides["geo"],
        "offers": [*brief_v1["offers"], "Гарантия 3 года"],
        "forbidden_claims": overrides["forbidden_claims"],
    }
    ver = resolve_brief_versioning(ver_history, brief_v2)
    assert ver["brief_version"] == 2 and ver["is_stale"] is True and ver["stale_artifacts"] == ["copy"]
    print(
        "[2/7] Brief versioning & overrides OK: "
        f"v1 -> v{ver['brief_version']}, budget={brief_v2['weekly_budget']} RUB, "
        f"geo={brief_v2['geo']}, is_stale={ver['is_stale']}, stale={ver['stale_artifacts']}"
    )

    # 3. Hybrid RAG over 24 markdown knowledge cards & playbooks
    kb_dir = REPO_ROOT / "perfai_direct_agent" / "knowledge_cards"
    kb = FileKnowledgeBase(kb_dir)
    rag = retrieve_agent_rag(kb, agent_id="copy", niche="restricted", query="объявления медицина", limit=3)
    assert "moderation_restricted_medicine_finance" in rag["card_ids"]
    print(f"[3/7] RAG OK: matched cards={rag['card_ids']}")

    # 4. Creatives (SVG 1:1 / 16:9 / 3:4 + stdlib RGB PNG + 8s mute_safe video storyboard)
    bundle = generate_creative_bundle(
        brand="КлиматМастер",
        headline="Монтаж кондиционера от 9 900 ₽",
        subline="Гарантия 3 года и выезд мастера в день заявки",
        proof_fact="Работаем по договору",
        forbidden_claims=["бесплатно навсегда"],
        niche="services",
    )
    assert len(bundle["banners"]) == 3
    for banner in bundle["banners"]:
        assert banner["text_area_pct"] <= 24.5
        assert "<script" not in banner["svg_content"].lower()
    png_bytes = render_branded_png_bytes(width=600, height=600)
    assert png_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    assert bundle["video_script"]["mute_safe"] is True
    assert 5 <= bundle["video_script"]["duration_sec"] <= 10
    areas = ", ".join(f"{b['ratio']}={b['text_area_pct']}%" for b in bundle["banners"])
    print(
        f"[4/7] Creatives OK: 3 SVG ({areas}, safe-zone <=24.5%), "
        f"PNG={len(png_bytes)} B, video={bundle['video_script']['duration_sec']}s mute_safe=True"
    )

    # 5. EPK API v501 SUSPENDED sync, idempotency, budget lock, UNKNOWN no-retry, reconcile & rollback
    semantics_payload = {
        "campaigns": [
            {
                "name": "ЕПК Поиск | КлиматМастер",
                "type": "UNIFIED_CAMPAIGN",
                "placements": ["SEARCH"],
                "ad_groups": [{"name": "Монтаж", "keywords": ["монтаж сплит системы"]}],
            },
            {
                "name": "ЕПК РСЯ | КлиматМастер",
                "type": "UNIFIED_CAMPAIGN",
                "placements": ["RSYA"],
                "ad_groups": [{"name": "Широкий интерес", "keywords": ["установка кондиционера"]}],
            },
        ]
    }
    copy_payload = {
        "ads": [
            {
                "title1": "Монтаж сплит-систем",
                "title2": "Выезд за 1 день",
                "body": "Установка кондиционеров по договору с гарантией 3 года.",
            }
        ]
    }
    plan = build_epk_v501_plan(
        account_id="demo-acc-1",
        project_name="КлиматМастер",
        landing_url="https://klimat.test-site.ru",
        brief_version=ver["brief_version"],
        brief_hash=ver["brief_hash"],
        semantics=semantics_payload,
        copy_payload=copy_payload,
        weekly_budget=25000,
        target_cpa=2200,
        geo="Москва",
    )
    assert plan["initial_status"] == "SUSPENDED" and not plan["blockers"]

    writer = MockDirectWrite(mode="ok")
    res1 = await execute_epk_v501_sync(plan, writer, approved_by_owner=True)
    res2 = await execute_epk_v501_sync(plan, writer, approved_by_owner=True)
    assert res1["status"] == "applied_suspended" and res2["status"] == "idempotent_skip"

    locked_plan = build_epk_v501_plan(
        account_id="demo-acc-1",
        project_name="КлиматМастер",
        landing_url="https://klimat.test-site.ru",
        brief_version=ver["brief_version"],
        brief_hash=ver["brief_hash"],
        semantics=semantics_payload,
        copy_payload=copy_payload,
        weekly_budget=40000,
        current_weekly_budget=25000,
        target_cpa=2200,
        geo="Москва",
    )
    locked_codes = {b["code"] for b in locked_plan["blockers"]}
    assert "BUDGET_INCREASE_LOCKED" in locked_codes

    unk_writer = MockDirectWrite(mode="unknown")
    res_unk = await execute_epk_v501_sync(plan, unk_writer, approved_by_owner=True)
    assert res_unk["status"] == "UNKNOWN" and res_unk["retried"] is False
    rec = await reconcile_epk_v501_sync(plan, writer)
    assert rec["status"] == "reconciled_found"

    rb_blocked = await rollback_epk_v501_sync(
        res1["created_campaign_ids"], writer, approved_by_owner=False
    )
    rb_ok = await rollback_epk_v501_sync(
        res1["created_campaign_ids"], writer, approved_by_owner=True
    )
    assert rb_blocked["status"] == "blocked" and rb_ok["status"] == "rolled_back"
    print(
        "[5/7] EPK v501 safety OK: "
        f"sync={res1['status']} ({res1['created_campaign_ids']}), "
        f"repeat={res2['status']}, "
        f"budget_lock=BUDGET_INCREASE_LOCKED, "
        f"unknown_retried={res_unk['retried']}, "
        f"reconcile={rec['status']}, "
        f"rollback={rb_blocked['status']}->{rb_ok['status']}"
    )

    # 6. Direct + Metrika honest join & MEASUREMENT_SUSPECT gate
    joined, join_meta = join_direct_and_metrika_placements(
        [{"placement": "com.junk.game", "clicks": 40, "spend": 2000, "conversions": None}],
        [
            {
                "placement": "com.junk.game",
                "visits": 38,
                "bounce_rate_pct": 80,
                "avg_visit_duration_sec": 9,
                "goal_reaches": 0,
            }
        ],
        has_goal=True,
    )
    health = build_tracking_health_input(
        [{"clicks": 45}],
        {"evidence": [{"metrics": {"avg_visit_duration_sec": 55}}]},
        {
            "evidence": [
                {"goals_metrics": [{"goal_id": "1", "name": "Лид", "reaches": 0, "conversion_rate_pct": 0.0}]}
            ]
        },
    )
    assert join_meta["matched_count"] == 1 and joined[0]["conversions"] == 0
    assert health["verified"] is True and health["payload"]["avg_time_sec"] == 55.0
    print(
        "[6/7] Audit join OK: "
        f"matched={join_meta['matched_count']}, conversions={joined[0]['conversions']}, "
        f"tracking_verified={health['verified']}, avg_time_sec={health['payload']['avg_time_sec']}"
    )

    # 7. 3-niche Clickise jury dossier (cost_summary + efficiency_summary, 0 PII)
    dossier = build_3niche_dossier(
        epk_runs=[res1],
        cost_summary={
            "total_cost_rub": "0.54",
            "turns_count": 6,
            "known_turns_count": 6,
            "zero_rub_turns_count": 2,
            "llm_calls_count": 4,
        },
        artifact_counts={
            "semantics": 1,
            "copy": 1,
            "creatives": 1,
            "audit": 1,
            "dossier": 1,
        },
    )
    data = dossier["dossier"]
    assert data["niches_covered"] == 3 and data["suspended_campaigns_count"] == 2
    assert data["cost_summary"]["total_cost_rub"] == "0.54"
    assert data["efficiency_summary"]["manual_actions_total"] > 0
    print(
        "[7/7] Dossier OK: "
        f"niches={data['niches_covered']}/{data['niches_target']}, "
        f"suspended={data['suspended_campaigns_count']}, "
        f"cost={data['cost_summary']['total_cost_rub']} RUB, "
        f"est_saved={data['efficiency_summary']['estimated_minutes_saved']} min "
        f"({data['efficiency_summary']['manual_actions_total']} manual actions)"
    )

    if write_examples:
        examples_dir = REPO_ROOT / "examples"
        examples_dir.mkdir(parents=True, exist_ok=True)
        json_path = examples_dir / "sample_clickise_dossier.json"
        md_path = examples_dir / "sample_clickise_dossier.md"
        json_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        md_path.write_text(dossier["markdown"].rstrip() + "\n", encoding="utf-8")
        print(f"\nUpdated examples: {json_path.name}, {md_path.name}")

    print("\nALL 7 CHECKS PASSED.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Run standalone offline demo for PerfAI Direct Agent.")
    parser.add_argument(
        "--write-examples",
        action="store_true",
        help="Regenerate examples/sample_clickise_dossier.{json,md} from this demo run.",
    )
    args = parser.parse_args()
    return asyncio.run(run_demo(write_examples=args.write_examples))


if __name__ == "__main__":
    raise SystemExit(main())
