# PerfAI Direct Agent (Standalone Core Package)

Clean, zero-dependency core extracted from PerfAI for independent review and local execution.

## Contents

- `perfai_direct_agent/ports.py` — `@runtime_checkable` `Protocol` interfaces (`LLMTransportPort`, `DirectReadPort`, `DirectWritePort`, `MetrikaReadPort`, `KnowledgeBasePort`, `StoragePort`).
- `perfai_direct_agent/routing.py` — dynamic model routing (`auto`: `0 ₽` / `z-ai/glm-5.3-flash` / `deepseek/deepseek-v4-flash`, plus manual override including `anthropic/claude-haiku-5.5` with schema-safe compat across analytics and specialist agents).
- `perfai_direct_agent/router.py` — history-aware deterministic Russian intent & slash-command router (`/launch`, `/creatives`, `/preset`, `/copy`, `/semantics`, `/audit`, `/analytics`).
- `perfai_direct_agent/creatives.py` — pure-stdlib SVG banner renderer (`1:1`, `16:9`, `3:4`, safe-zone `<= 24.5%`, zero scripts) and 5–10s `mute_safe` video storyboard.
- `perfai_direct_agent/epk_sync.py` — idempotent EPK Direct API `v501` `SUSPENDED`-only sync planner with budget-increase lock, `UNKNOWN` preservation (no retries), read-only reconcile, and 1-click rollback.
- `perfai_direct_agent/portfolio_dossier.py` — zero-PII 3-niche Clickise jury dossier generator (JSON + Markdown).
- `perfai_direct_agent/brief_state.py` — 3-niche presets (`services`, `ecom`, `b2b`), brief versioning `v1 -> vN`, and cascading `is_stale` detection.
- `perfai_direct_agent/rag.py` — zero-DDL hybrid search over 24 markdown knowledge cards and playbooks (`knowledge_cards/`).
- `perfai_direct_agent/audit_join.py` — honest Direct + Metrika join and `MEASUREMENT_SUSPECT` tracking health builder.
- `perfai_direct_agent/mocks.py` — in-memory mock adapters (`MockLLMTransport`, `MockDirectRead`, `MockDirectWrite`, `MockMetrikaRead`, `InMemoryStorage`).
- `examples/sample_clickise_dossier.md` & `examples/sample_clickise_dossier.json` — zero-PII 3-niche sample dossier generated from `build_3niche_dossier()` with a synthetic `MockDirectWrite` run.

## Run Tests

```bash
python -m pytest -v -p no:cacheprovider
```
