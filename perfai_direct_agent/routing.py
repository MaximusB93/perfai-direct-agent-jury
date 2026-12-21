"""Dynamic smart model tier routing (auto per-task switching + manual override)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

STRONG_MODEL = "deepseek/deepseek-v4-flash"
LIGHT_MODEL = "z-ai/glm-5.3-flash"
HAIKU_MODEL = "anthropic/claude-haiku-5.5"
ALLOWED_PROJECT_MODELS: tuple[str, ...] = (STRONG_MODEL, LIGHT_MODEL, HAIKU_MODEL)

ModelTier = Literal["zero_rub", "light", "strong", "haiku"]
SelectionMode = Literal["auto", "manual", "manual_compat"]


@dataclass(frozen=True)
class ModelRouteDecision:
    primary: str | None
    fallback: str | None
    tier: ModelTier
    selection_mode: SelectionMode
    reason: str


def _pick_manual_fallback(
    requested_model: str,
    *,
    default_primary: str,
    default_fallback: str | None,
    allowed_models: tuple[str, ...],
) -> str | None:
    for candidate in (default_fallback, default_primary, STRONG_MODEL, LIGHT_MODEL):
        if candidate and candidate in allowed_models and candidate != requested_model:
            return candidate
    return None


def resolve_smart_model_chain(
    *,
    agent_id: str,
    requires_llm: bool,
    default_primary: str,
    default_fallback: str | None,
    requested_model: str | None,
    allowed_models: tuple[str, ...] = ALLOWED_PROJECT_MODELS,
    is_follow_up: bool = False,
    message: str = "",
) -> ModelRouteDecision:
    """Resolve (primary, fallback) model IDs and routing tier for one agent turn."""
    is_auto = requested_model in (None, "", "auto")
    if not requires_llm:
        return ModelRouteDecision(
            primary=None,
            fallback=None,
            tier="zero_rub",
            selection_mode="auto" if is_auto else "manual",
            reason="auto:zero_rub_deterministic",
        )

    if is_auto:
        if agent_id == "copy":
            return ModelRouteDecision(
                primary=LIGHT_MODEL,
                fallback=STRONG_MODEL,
                tier="light",
                selection_mode="auto",
                reason="auto:light_structured_copy",
            )
        if agent_id == "creatives":
            return ModelRouteDecision(
                primary=LIGHT_MODEL,
                fallback=STRONG_MODEL,
                tier="light",
                selection_mode="auto",
                reason="auto:light_creatives_and_video",
            )
        if agent_id == "audit":
            return ModelRouteDecision(
                primary=LIGHT_MODEL,
                fallback=STRONG_MODEL,
                tier="light",
                selection_mode="auto",
                reason="auto:light_audit_summary",
            )
        if agent_id == "semantics" and is_follow_up and len(message.strip()) <= 160:
            return ModelRouteDecision(
                primary=LIGHT_MODEL,
                fallback=STRONG_MODEL,
                tier="light",
                selection_mode="auto",
                reason="auto:light_followup_edit",
            )
        if agent_id == "semantics":
            return ModelRouteDecision(
                primary=STRONG_MODEL,
                fallback=LIGHT_MODEL,
                tier="strong",
                selection_mode="auto",
                reason="auto:strong_epk_semantics",
            )
        if agent_id == "analytics":
            return ModelRouteDecision(
                primary=STRONG_MODEL,
                fallback=None,
                tier="strong",
                selection_mode="auto",
                reason="auto:strong_multistep_analytics",
            )
        fallback = default_fallback if default_fallback != default_primary else None
        tier: ModelTier = "light" if default_primary == LIGHT_MODEL else "strong"
        return ModelRouteDecision(
            primary=default_primary,
            fallback=fallback,
            tier=tier,
            selection_mode="auto",
            reason="auto:registry_default",
        )

    if requested_model not in allowed_models:
        raise ValueError("agent_invalid_model")

    if requested_model == HAIKU_MODEL:
        # Both analytics (chat_model final step) and specialist agents enforce strict json_schema;
        # Polza Haiku routes fail/unknown on strict json_schema (verified live on Stage 20.12.2026).
        # Keep Haiku selectable in UI with honest schema-compat routing without breaking execution.
        return ModelRouteDecision(
            primary=STRONG_MODEL,
            fallback=None if agent_id == "analytics" else LIGHT_MODEL,
            tier="strong",
            selection_mode="manual_compat",
            reason=(
                "manual:haiku_analytics_schema_compat"
                if agent_id == "analytics"
                else "manual:haiku_specialist_schema_compat"
            ),
        )

    tier = "light" if requested_model == LIGHT_MODEL else "strong"
    if agent_id == "analytics":
        fallback = None
    else:
        fallback = _pick_manual_fallback(
            requested_model,
            default_primary=default_primary,
            default_fallback=default_fallback,
            allowed_models=allowed_models,
        )
    return ModelRouteDecision(
        primary=requested_model,
        fallback=fallback,
        tier=tier,
        selection_mode="manual",
        reason="manual:user_override",
    )
