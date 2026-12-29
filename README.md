# PerfAI Direct Agent (Standalone Core Package)

Автономное ядро AI-агента PerfAI (AI-директолог для Яндекс.Директа ЕПК API `v501` и Яндекс.Метрики), извлечённое для независимой проверки жюри Clickise (синхронизировано со Stage `main@4fd425ed`, 29.12.2026).

- **0 обязательных зависимостей** (чистый Python 3.11+ stdlib)
- **0 импортов** основного монорепозитория PerfAI (`portal`, `directpilot_mcp`)
- **0 ПДн и 0 секретов** в коде, примерах и тестах

---

## Быстрый старт (без установки пакетов, 0 ₽)

### 1. Сквозное офлайн-демо одной командой

```bash
python examples/run_demo.py
```

Скрипт работает полностью локально на in-memory моках (без сети и ключей API) и проверяет 7 этапов:
1. Детерминированный роутер и маршрутизацию моделей (`0 ₽` / `light` / `strong` / `manual_compat`).
2. Версионирование брифа `v1 → v2` и каскадный флаг `is_stale`.
3. Гибридный поиск (RAG) по 24 карточкам знаний и плейбукам (`knowledge_cards/`).
4. Генерацию 3 SVG-баннеров (`1:1`, `16:9`, `3:4`, safe-zone `<= 24.5%`), stdlib RGB PNG и 8-секундного `mute_safe` видеосценария.
5. Выгрузку ЕПК `v501` строго в `SUSPENDED`, идемпотентность, замок роста бюджета (`BUDGET_INCREASE_LOCKED`), сохранение `UNKNOWN` без слепых повторов, read-only сверку и 1-click Rollback.
6. Честный джойн Яндекс.Директа и Яндекс.Метрики с гейтом `MEASUREMENT_SUSPECT`.
7. Сборку zero-PII досье 3 ниш (`/dossier`) с блоками стоимости (`cost_summary`) и оценки экономии времени (`efficiency_summary`).

Пересобрать примеры `examples/sample_clickise_dossier.{json,md}` можно командой:

```bash
python examples/run_demo.py --write-examples
```

### 2. Модульные тесты

```bash
python -m pytest -v
```

---

## Тестирование живого продукта (Stage)

В этом репозитории опубликовано **автономное ядро**, 24 карточки знаний и плейбука, in-memory моки, офлайн-демо и unit-тесты.

Полный интерактивный веб-продукт (закрытый монорепо PerfAI) развёрнут на стенде **`https://stage.perfai.ru/cabinet/analyst`** и включает:
- веб-чат с кнопками-шаблонами над вводом и 1-click пайплайном создания кампании;
- голосовой ввод (Polza AI STT) и генерацию растровых изображений / короткого видео MP4;
- оркестратор 4 агентов, базу знаний проекта (Project KB) и автопроверки Daily Check;
- живые адаптеры Яндекс.Директа (ЕПК API `v501`, `SUSPENDED`, `resume`/`suspend`, откат) и Яндекс.Метрики;
- живой цикл оптимизации Агента 4 (`confirm_only` / `auto` с лимитами бюджета и handoff к Агентам 2/3) и отчёт `/dossier` со стоимостью в рублях.

Демо-доступ на тестовый стенд `stage.perfai.ru` для этапа тестирования жюри предоставляется по запросу команды.

---

## Архитектура 4 агентов и команды

| Команда | Назначение | Уровень маршрутизации | Модель по умолчанию |
| --- | --- | --- | --- |
| `/preset` | Пресеты 3 ниш (`services`, `ecom`, `b2b`) | `zero_rub` | deterministic (`0 ₽`) |
| `/launch` | Preflight + план и выгрузка ЕПК `v501` (`SUSPENDED`) | `zero_rub` | deterministic (`0 ₽`) |
| `/dossier` | Zero-PII отчёт по 3 нишам, расходу API и экономии времени | `zero_rub` | deterministic (`0 ₽`) |
| `/daily-check` | Ежедневная проверка рисков и отклонений кампаний | `zero_rub` | deterministic (`0 ₽`) |
| `Обнови бриф` (`brief_update`) | Обновление брифа прямо из чата (бюджет, CPA, гео, УТП, запреты) | `zero_rub` | deterministic (`0 ₽`) |
| `/copy` | Тексты объявлений `56/30/81`, fact-grounding и модерация | `light` | `z-ai/glm-5.3-flash` |
| `/creatives` | SVG/PNG баннеры (`1:1`, `16:9`, `3:4`) и видеосценарий `5–10 с` | `light` | `z-ai/glm-5.3-flash` |
| `/audit` | Аудит площадок/запросов со связкой с Метрикой и антифрод | `light` | `z-ai/glm-5.3-flash` |
| `/semantics` | Структура ЕПК `v501`, семантика и гигиена минус-слов | `strong` | `deepseek/deepseek-v4-flash` |
| аналитика | Вопросы по метрикам и свободным данным | `strong` | `deepseek/deepseek-v4-flash` |
| ручной выбор `Claude Haiku 5.5` | Совместимый режим со строгой JSON-схемой | `manual_compat` | schema-safe fallback |

---

## Инварианты безопасности ЕПК `v501`

- **Строго `SUSPENDED`:** выгрузка создаёт кампании только в остановленном состоянии — автоматического запуска показов нет.
- **Замок роста бюджета (`BUDGET_INCREASE_LOCKED`):** увеличение недельного бюджета выше текущего блокируется программно до явного ручного подтверждения.
- **Сохранение `UNKNOWN` без слепых повторов:** при таймауте или `5xx` повторная запись блокируется до read-only сверки (`reconcile_epk_v501_sync`).
- **1-click Rollback:** черновые кампании приостанавливаются и удаляются только при явном подтверждении владельца (`approved_by_owner=True`).
- **Гейт `MEASUREMENT_SUSPECT`:** при проблемах трекинга Метрики площадки отправляются на проверку, а не в жёсткие исключения.
- **SSRF-безопасность медиа:** `polza_media.py` проверяет DNS с pinning и безопасно откатывается на stdlib-генераторы при отсутствии ключа или сети.

---

## Состав репозитория

### Пакет `perfai_direct_agent/` (14 модулей + `knowledge_cards/`)

- `ports.py` — `@runtime_checkable` `Protocol`-интерфейсы (`LLMTransportPort`, `DirectReadPort`, `DirectWritePort`, `MetrikaReadPort`, `KnowledgeBasePort`, `StoragePort`).
- `routing.py` — динамическая маршрутизация моделей (`auto`: `0 ₽` / `z-ai/glm-5.3-flash` / `deepseek/deepseek-v4-flash`, плюс `manual_compat` для `anthropic/claude-haiku-5.5`).
- `router.py` — контекстный детерминированный роутер русских интентов и slash-команд (`/daily-check`, `brief_update`, guard аналитических вопросов).
- `brief_overrides.py` — хронологический парсер правок брифа из истории чата (бюджет, CPA, гео, УТП/офферы, запрещённые обещания, фирменные цвета).
- `brief_state.py` — пресеты 3 ниш (`services`, `ecom`, `b2b`), версионирование `v1 → vN` и каскадный `is_stale`.
- `rag.py` — гибридный zero-DDL поиск по 24 markdown-файлам в `knowledge_cards/` (`20` карточек знаний + `4` плейбука агентов).
- `creatives.py` — pure-stdlib SVG-рендерер (`1:1`, `16:9`, `3:4`, safe-zone `<= 24.5%`, без `<script>`) и видеосценарий `5–10 с` (`mute_safe`).
- `png_banner.py` — pure-stdlib генератор RGB PNG для `adimages_add`.
- `polza_media.py` — адаптер Polza AI (`/api/v1/media`, асинхронный поллинг, SSRF-safe pinned DNS, fallback при отсутствии конфигурации/зависимостей).
- `senior_prompts.py` — методические чеклисты senior-директолога и аналитика Метрики.
- `epk_sync.py` — идемпотентный планировщик и исполнитель ЕПК API `v501` (`SUSPENDED`, 35 городов/регионов РФ в маппинге гео, `clean_sitelink_text`, дедупликация URL быстрых ссылок, замок бюджета, `UNKNOWN`, сверка, откат).
- `audit_join.py` — джойн Директ ↔ Метрика и билдер `tracking_health` (`MEASUREMENT_SUSPECT`).
- `portfolio_dossier.py` — генератор zero-PII досье 3 ниш (JSON + Markdown) с `cost_summary` и `efficiency_summary`.
- `mocks.py` — in-memory моки (`MockLLMTransport`, `MockDirectRead`, `MockDirectWrite`, `MockMetrikaRead`, `InMemoryStorage`).

### Прочее

- `examples/run_demo.py` — 1-командное офлайн-демо (stdlib, без сети).
- `examples/sample_clickise_dossier.md` и `examples/sample_clickise_dossier.json` — свежий zero-PII пример досье с `cost_summary` и `efficiency_summary`.
- `tests/test_standalone_core.py` — модульные тесты ядра (`pytest`).

### Зависимости

В `pyproject.toml` указано `dependencies = []` — ядро, демо и тесты работают на чистом Python 3.11+.  
Для **опциональных** живых сетевых вызовов в `polza_media.py` (не требуются для демо и тестов) используются `httpx` (с `httpcore`) и `Pillow`; при их отсутствии выполняется безопасный fallback.
