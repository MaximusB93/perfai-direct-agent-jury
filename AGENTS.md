# PerfAI Direct Agent (Standalone Core Package) — Agent Guide

Standalone, zero-dependency core extracted from PerfAI for independent Clickise jury review and local execution. Full module list is also in [README.md](README.md).

## Cross-Project Hub

- Hub: `https://github.com/MaximusB93/work-context` (branch `main`)
- Project card: `projects/direct-agent-studio.md`
- Sync rules: `global/work-context-sync.md`

## Module Map

- `perfai_direct_agent/ports.py` — `@runtime_checkable` `Protocol` interfaces (`LLMTransportPort`, `DirectReadPort`, `DirectWritePort`, `MetrikaReadPort`, `KnowledgeBasePort`, `StoragePort`).
- `perfai_direct_agent/routing.py` — dynamic model routing (`auto` and manual override including `anthropic/claude-haiku-5.5` schema-safe compat).
- `perfai_direct_agent/router.py` — deterministic Russian intent and slash-command router (`/launch`, `/creatives`, `/preset`, `/copy`, `/semantics`, `/audit`, `/analytics`, `/daily-check`, `brief_update`).
- `perfai_direct_agent/brief_overrides.py` — chronological thread-level brief override extractor (budget, CPA, geo, offers/UTP, forbidden claims, brand colors).
- `perfai_direct_agent/creatives.py` — pure-stdlib SVG banner renderer (`1:1`, `16:9`, `3:4`, safe-zone `<= 24.5%`, zero scripts) and `mute_safe` video storyboard.
- `perfai_direct_agent/png_banner.py` — pure-stdlib RGB PNG banner encoder for `adimages.add`.
- `perfai_direct_agent/polza_media.py` — optional Polza AI raster/MP4 adapter (`httpx`, SSRF-safe pinned DNS, graceful fallback when unconfigured).
- `perfai_direct_agent/senior_prompts.py` — structured senior-directologist/Metrika checklists for specialist agents.
- `perfai_direct_agent/epk_sync.py` — idempotent EPK Direct API `v501` `SUSPENDED`-only sync planner with budget-increase lock, `UNKNOWN` preservation, read-only reconcile, and 1-click rollback.
- `perfai_direct_agent/portfolio_dossier.py` — zero-PII 3-niche Clickise jury dossier generator (JSON + Markdown) with `cost_summary` and `efficiency_summary`.
- `perfai_direct_agent/brief_state.py` — 3-niche presets (`services`, `ecom`, `b2b`), brief versioning `v1 -> vN`, and cascading `is_stale` detection.
- `perfai_direct_agent/rag.py` — zero-DDL hybrid search over `knowledge_cards/`.
- `perfai_direct_agent/audit_join.py` — Direct + Metrika join and `MEASUREMENT_SUSPECT` tracking health builder.
- `perfai_direct_agent/mocks.py` — in-memory mock adapters (`MockLLMTransport`, `MockDirectRead`, `MockDirectWrite`, `MockMetrikaRead`, `InMemoryStorage`).
- `perfai_direct_agent/knowledge_cards/` — 20 markdown knowledge cards (`cards/`) and 4 agent playbooks (`playbooks/`).
- `examples/` — generated zero-PII sample dossier (`sample_clickise_dossier.json`, `sample_clickise_dossier.md`).
- `tests/test_standalone_core.py` — standalone core unit test suite.

## Commands

```powershell
python -m pytest -q
```

Note: on Windows, system Python may not include `pytest`; use a Python virtual environment with `pytest` installed if `No module named pytest` appears.

## Safety Invariants

- **Mocks by default:** keep all execution and tests on in-memory mocks; never run live paid LLM calls or real Direct/Metrika writes without explicit owner approval.
- **`SUSPENDED`-only EPK sync:** `epk_sync.py` plans campaigns strictly as `SUSPENDED`.
- **Budget-increase lock:** never weaken or bypass automated budget-increase protection.
- **`UNKNOWN` preservation:** preserve `UNKNOWN` sync outcomes for read-only reconcile; do not perform blind retries.
- **SSRF-safe media:** keep pinned DNS validation and graceful fallback in `polza_media.py`.
- **Zero secrets & zero PII:** never commit tokens, keys, `.env*`, real client data, or VPS IPs. Keep dossiers strictly zero-PII.
- **Docs hygiene:** keep `AGENTS.md <= 6144 B` and `CLAUDE.md` / `GEMINI.md <= 1536 B`. Update `work-context` (`projects/direct-agent-studio.md`) on significant status changes or releases.
