"""History-aware deterministic Russian intent and slash-command router."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

_SLASH_RE = re.compile(
    r"^\s*/(campaign|launch|copy|semantics|creatives|preset|audit|dossier|analytics|daily[-_]?check)(?:\s+|$)",
    re.IGNORECASE,
)

_DAILY_CHECK_RE = re.compile(
    r"(?:daily[\s-]?check|дейли[\s-]?чек|деньг\w*\s+под\s+риск\w*)",
    re.IGNORECASE,
)

_CAMPAIGN_PIPELINE_RE = re.compile(
    r"(?:созда(?:й|ть)\s+(?:нов\w*\s+)?рекламн\w*\s+кампани\w*"
    r"|собери\s+(?:полн\w*\s+)?кампани\w*\s+под\s+ключ"
    r"|пайплайн\w*\s+кампани\w*"
    r"|пересобер\w*\s+устаревш\w*\s+артефакт\w*"
    r"|полн\w*\s+цикл\s+(?:создан\w*|сборк\w*)\s+кампани\w*)",
    re.IGNORECASE,
)

_DOSSIER_RE = re.compile(
    r"(?:досье\s+(?:для\s+)?жюри|отч[её]т\s+(?:для\s+)?жюри|сводк\w*\s+(?:по\s+)?3\s*ниш"
    r"|портфел\w*\s+3\s*ниш|clickise\s+отч[её]т)",
    re.IGNORECASE,
)

_PRESET_RE = re.compile(
    r"(?:(?:пресет|шаблон\s+ниш|демо-?проект)\w*.*(?:услуг|ecom|e-?com|еком|b2b|б2б|ниш)"
    r"|загрузи\w*\s+пресет)",
    re.IGNORECASE,
)

_LAUNCH_RE = re.compile(
    r"(?:директ\s*коммандер|direct\s*commander|префлайт|preflight"
    r"|готовност\w*\s+к\s+запуск|чек-?лист\w*\s+запуск"
    r"|выгрузи\w*.*(?:коммандер|tsv|csv|епк))",
    re.IGNORECASE,
)

_CREATIVES_RE = re.compile(
    r"(?:баннер\w*|визуал\w*|картинк\w*|изображен\w*|иллюстрац\w*|постер\w*"
    r"|видеоскрипт\w*|видеосценари\w*|сториборд\w*|видеоролик\w*"
    r"|креатив(?:ы|ов|ам|ами|ах|\b)(?!\s+заголов\w*)"
    r"|1\s*:\s*1.*16\s*:\s*9"
    r"|обложк\w*\s+для\s+рся"
    r"|(?:сдела|сгенерир|созда|нарису|подготов|придума|передела|перегенерир)\w*"
    r".*(?:картинк|изображен|фото(?:графи\w*)?|иллюстрац|постер|макет|визуал|баннер|креатив(?!\w*\s+заголов)|видео|ролик))",
    re.IGNORECASE,
)

_METRIC_QUESTION_RE = re.compile(
    r"(?:\bctr\b|\bcpa\b|\bcpc\b|\bcpm\b|\broi\b|\bromi\b|конверси\w*|клик\w*|показ\w*|расход\w*|статистик\w*|эффективност\w*)",
    re.IGNORECASE,
)

_CREATION_VERB_RE = re.compile(
    r"(?:сдела|сгенерир|созда|нарису|подготов|придума|передела|перегенерир|обнови|напиш|состав|собер|подбер)\w*",
    re.IGNORECASE,
)

_NON_FOLLOWUP_META_RE = re.compile(
    r"(?:^(?:привет|здравствуй\w*|добрый\s+(?:день|вечер|утро)|как\s+дела|спасибо|благодарю|помоги\w*|что\s+ты\s+умеешь|кто\s+ты)\b"
    r"|как(?:ие|ой)\s+(?:поля|данные|источники|подключения)"
    r"|в\s+профиле\s+проекта"
    r"|назван\w*\s+компани)",
    re.IGNORECASE,
)

_SMALLTALK_RE = re.compile(
    r"^\s*(?:привет\w*|здравствуй\w*|добры(?:й|е)\s+(?:день|вечер|утро)|доброе\s+утро|хай|салют|"
    r"как\s+(?:дела|ты)|вс[её]\s+(?:ок|отлично|хорошо|супер)|спасибо\w*|благодарю\w*|понятно|ясно|отлично|супер|класс|ок|окей|"
    r"что\s+ты\s+умеешь|кто\s+ты|помоги(?:\s+пожалуйста)?|с\s+чего\s+начать)"
    r"(?:[\s,!?.—–-]+(?:как\s+дела|вс[её]\s+(?:ок|отлично|хорошо|супер)|ты\s+тут|на\s+связи|большое|огромное|коллега|друг|пожалуйста|отлично|супер|понятно))*[\s!?.]*$",
    re.IGNORECASE,
)

_COPY_RE = re.compile(
    r"(?:(?:напиш|состав|сгенерир|подготов|придумай|сделай|проверь)\w*"
    r".*(?:объявлен|текст\w*\s+объявлен|заголовк\w*\s+для\s+директ)"
    r"|56\s*/\s*30\s*/\s*81"
    r"|быстр\w*\s+ссылк\w*.*уточнен"
    r"|объявлен\w*\s+(?:для|в)\s+(?:яндекс\s*)?директ)",
    re.IGNORECASE,
)

_SEMANTICS_RE = re.compile(
    r"(?:(?:собер|подбер|состав|сгенерир|сделай|обнови|пересобер|поправ|исправ|уточн|дополн|добав|убер|исключ)\w*"
    r".*(?:семантик|ключев\w*\s+(?:фраз|слов)|минус-?слов)"
    r"|семантическ\w*\s+ядр"
    r"|кросс-?минусац"
    r"|кластериз\w*\s+(?:запрос|фраз|семантик)"
    r"|структур\w*\s+епк)",
    re.IGNORECASE,
)

_AUDIT_RE = re.compile(
    r"(?:антифрод"
    r"|фрод\w*\s+рся"
    r"|\bаудит(?:а|у|ом|е|ы|ов|ам|ами|ах)?\b\s+(?:рся|площадок\s+рся|антифрод|и\s+оптимизац)"
    r"|площадк\w*\s+рся.*(?:исключ|отключ|слив|фрод|мусор)"
    r"|выгорани\w*\s+(?:креатив|объявлен)"
    r"|перераспредели\w*\s+бюджет"
    r"|(?:постав\w*|выключ\w*|отключ\w*).*(?:убыточн\w*|неэффективн\w*).*(?:объявлен|кампан|площадк)"
    r"|план\s+оптимизац"
    r"|\bаудит(?:а|у|ом|е|ы|ов|ам|ами|ах)?\b.*(?:слив\w*\s+бюджет|фрод|минус-?запрос|оптимизац\w*))",
    re.IGNORECASE,
)

_AUDIT_IMPERATIVE_RE = re.compile(
    r"\b(?:сделай(?:те)?|проведи(?:те)?|предложи(?:те)?|проверь(?:те)?|выполни(?:те)?|запусти(?:те)?|поставь(?:те)?|выключи(?:те)?|отключи(?:те)?|перераспредели(?:те)?)\b",
    re.IGNORECASE,
)

_ANALYTICS_RESET_RE = re.compile(
    r"(?:динамик\w*"
    r"|сравни\w*\s+трафик"
    r"|сколько\s+(?:визит|клик|показ|конверс|лид|денег|расход)"
    r"|расход\w*\s+за"
    r"|конверси\w*\s+по\s+цел"
    r"|статистик\w*"
    r"|метрик\w*"
    r"|вебмастер"
    r"|bitrix|битрикс|amocrm|амоцрм|\bcrm\b"
    r"|отч[её]т\s+за"
    r"|по\s+дням"
    r"|за\s+(?:вчера|недел|месяц|последн\w+\s+\d+\s+дн))",
    re.IGNORECASE,
)

_FOLLOWUP_RE = re.compile(
    r"(?:покороч|короч|длинн|перепиш|добав|убер|удал|исключ|замен|исправ|поправ"
    r"|уточн|поменяй|дополн|переделай|пересобер|обнови|перепровер"
    r"|ещ[её]\s+(?:вариант|кластер|фраз|объявлен|\d)"
    r"|друг\w*\s+(?:угол|тон|вариант)"
    r"|без\s+(?:скид|восклиц|капс|воды)"
    r"|с\s+уч[её]том|на\s+основе|по\s+этим\s+же"
    r"|жёстч|жестч|мягче"
    r"|ярч|темн\w*|светл\w*|контраст\w*|спокойн\w*|строж|сочн\w*|заметн\w*|красив\w*|современн\w*|минимал\w*|премиал\w*"
    r"|\b(?:цвет|тон|фон|стил|формат|размер|вертикал|горизонтал|квадрат)\w*"
    r"|^(?:это|у\s+нас|мы\s+|наш[аеи]?\s+|ниша|продукт|услуг|компани|бренд|цел[ье]|аудитори|гео|город|бюджет|цен[ауы]|оффер)\b"
    r"|под\s+(?:b2b|в2в|москв|питер|спб|рся|поиск)"
    r"|а\s+если)",
    re.IGNORECASE,
)

_BRIEF_EDIT_RE = re.compile(
    r"(?:правк\w*\s+по\s+бриф|обнови\w*\s+бриф|измени\w*\s+бриф|убер\w*\s+.*остав\w*)",
    re.IGNORECASE,
)

_EXPLICIT_BRIEF_UPDATE_RE = re.compile(
    r"(?:(?:обнови|измени|поменяй|дополни|исправь|поправь|зафиксируй|уточни)\w*\s+бриф\w*"
    r"|правк\w*\s+(?:по\s+|в\s+)бриф\w*"
    r"|новый\s+бриф\s*[:—–-])",
    re.IGNORECASE,
)

_SPECIALIST_AGENTS = frozenset({"copy", "creatives", "semantics", "audit", "launch", "campaign_pipeline"})
_ARTIFACT_PRIORITY = ("launch", "creatives", "copy", "semantics", "audit")


@dataclass(frozen=True)
class RouteDecision:
    agent_id: str
    reason: str
    explicit_command: bool = False
    cleaned_message: str = ""
    follow_up: bool = False


def _last_specialist_agent(history: list[dict[str, Any]] | None) -> str | None:
    """Return the most recent active agent_id in thread history (including analytics)."""
    for turn in reversed(history or []):
        if not isinstance(turn, dict):
            continue
        result = turn.get("result")
        if not isinstance(result, dict):
            continue
        meta = result.get("agent_meta")
        if isinstance(meta, dict):
            agent_id = str(meta.get("agent_id") or "").strip().lower()
            if agent_id:
                return agent_id
        arts = result.get("agent_artifacts")
        if isinstance(arts, dict):
            for key in _ARTIFACT_PRIORITY:
                if isinstance(arts.get(key), dict):
                    return key
    return None


def _clarification_origin(history: list[dict[str, Any]] | None) -> tuple[str, str] | None:
    """If the last turn asked for clarification, resolve the original specialist intent."""
    if not history:
        return None
    last = history[-1]
    if not isinstance(last, dict):
        return None
    res = last.get("result")
    if not isinstance(res, dict) or res.get("kind") != "clarification":
        return None
    orig_msg = " ".join(str(last.get("message") or "").split())
    if not orig_msg:
        return None
    for agent_id, pattern in (
        ("campaign_pipeline", _CAMPAIGN_PIPELINE_RE),
        ("audit", _AUDIT_RE),
        ("launch", _LAUNCH_RE),
        ("creatives", _CREATIVES_RE),
        ("copy", _COPY_RE),
        ("semantics", _SEMANTICS_RE),
    ):
        if pattern.search(orig_msg):
            return agent_id, orig_msg
    return None


def route_task(question: str, history: list[dict[str, Any]] | None = None) -> RouteDecision:
    """Route a user message deterministically to one specialist agent or default analytics."""
    raw = str(question or "").strip()
    if slash := _SLASH_RE.match(raw):
        agent_id = slash.group(1).lower()
        if agent_id == "campaign":
            agent_id = "campaign_pipeline"
        elif agent_id in ("daily-check", "daily_check"):
            agent_id = "daily_check"
        rest = raw[slash.end():].strip()
        return RouteDecision(
            agent_id=agent_id,
            reason=f"slash:{agent_id}",
            explicit_command=True,
            cleaned_message=rest or raw,
            follow_up=False,
        )

    normalized = " ".join(raw.split())
    if _DOSSIER_RE.search(normalized):
        return RouteDecision("dossier", "intent:clickise_jury_dossier", False, normalized, False)
    if _PRESET_RE.search(normalized):
        return RouteDecision("preset", "intent:niche_preset_builder", False, normalized, False)
    if _DAILY_CHECK_RE.search(normalized):
        return RouteDecision("daily_check", "intent:daily_check_risk_check", False, normalized, False)
    if _CAMPAIGN_PIPELINE_RE.search(normalized):
        return RouteDecision("campaign_pipeline", "intent:campaign_pipeline_1click", False, normalized, False)
    if _LAUNCH_RE.search(normalized):
        return RouteDecision("launch", "intent:launch_preflight_or_export", False, normalized, False)
    if _AUDIT_RE.search(normalized):
        if (
            (_ANALYTICS_RESET_RE.search(normalized) or _METRIC_QUESTION_RE.search(normalized))
            and not _AUDIT_IMPERATIVE_RE.search(normalized)
        ):
            return RouteDecision("analytics", "intent:analytics_reporting", False, normalized, False)
        return RouteDecision("audit", "intent:antifraud_audit", False, normalized, False)
    if _CREATIVES_RE.search(normalized):
        if (_ANALYTICS_RESET_RE.search(normalized) or _METRIC_QUESTION_RE.search(normalized)) and not _CREATION_VERB_RE.search(normalized):
            return RouteDecision("analytics", "intent:analytics_reporting", False, normalized, False)
        return RouteDecision("creatives", "intent:creatives_and_video", False, normalized, False)
    if _COPY_RE.search(normalized):
        if (_ANALYTICS_RESET_RE.search(normalized) or _METRIC_QUESTION_RE.search(normalized)) and not _CREATION_VERB_RE.search(normalized):
            return RouteDecision("analytics", "intent:analytics_reporting", False, normalized, False)
        return RouteDecision("copy", "intent:direct_ad_copy_56_30_81", False, normalized, False)
    if _SEMANTICS_RE.search(normalized):
        return RouteDecision("semantics", "intent:epk_semantics_and_negatives", False, normalized, False)
    if (
        _EXPLICIT_BRIEF_UPDATE_RE.search(normalized)
        and not normalized.endswith("?")
        and not _NON_FOLLOWUP_META_RE.search(normalized)
    ):
        return RouteDecision("brief_update", "intent:brief_update", False, normalized, False)
    if _ANALYTICS_RESET_RE.search(normalized) and not _CREATION_VERB_RE.search(normalized):
        return RouteDecision("analytics", "intent:analytics_reporting", False, normalized, False)
    if _ANALYTICS_RESET_RE.search(normalized):
        return RouteDecision("analytics", "intent:analytics_reporting", False, normalized, False)
    if len(normalized) <= 120 and _SMALLTALK_RE.match(normalized):
        return RouteDecision("smalltalk", "regex:smalltalk", False, normalized, False)

    clarif_origin = _clarification_origin(history)
    if (
        clarif_origin is not None
        and len(normalized) <= 220
        and not _NON_FOLLOWUP_META_RE.search(normalized)
        and not (normalized.endswith("?") and not _FOLLOWUP_RE.search(normalized))
    ):
        origin_agent, _origin_msg = clarif_origin
        return RouteDecision(
            agent_id=origin_agent,
            reason=f"clarification_reply:{origin_agent}",
            explicit_command=False,
            cleaned_message=normalized,
            follow_up=True,
        )

    if (
        len(normalized) <= 360
        and (_FOLLOWUP_RE.search(normalized) or _BRIEF_EDIT_RE.search(normalized))
        and not _NON_FOLLOWUP_META_RE.search(normalized)
    ):
        last_agent = _last_specialist_agent(history)
        if last_agent in _SPECIALIST_AGENTS:
            target_agent = "semantics" if last_agent == "campaign_pipeline" else last_agent
            return RouteDecision(
                agent_id=target_agent,
                reason=f"history_followup:{last_agent}",
                explicit_command=False,
                cleaned_message=normalized,
                follow_up=True,
            )

    return RouteDecision("analytics", "default:analytics", False, normalized, False)
