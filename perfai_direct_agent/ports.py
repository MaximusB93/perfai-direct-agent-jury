"""Host-agnostic Protocol ports decoupling the AI-agent core from PerfAI internals."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class LLMTransportPort(Protocol):
    """Contract for executing a single structured JSON completion call."""

    async def complete_json(
        self,
        *,
        model: str,
        system_prompt: str,
        user_payload: dict[str, Any],
        json_schema: dict[str, Any],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Execute one completion and return (response_payload, settlement_meta)."""
        ...


@runtime_checkable
class DirectReadPort(Protocol):
    """Contract for reading read-only Yandex Direct slices."""

    async def fetch_placements(self, *, start_date: str, end_date: str) -> dict[str, Any]:
        """Return RSYA placements report payload for [start_date, end_date]."""
        ...

    async def fetch_search_terms(self, *, start_date: str, end_date: str) -> dict[str, Any]:
        """Return search terms report payload for [start_date, end_date]."""
        ...


@runtime_checkable
class DirectWritePort(Protocol):
    """Contract for idempotent, SUSPENDED-only EPK v501 synchronization."""

    async def check_idempotency(self, idempotency_key: str) -> dict[str, Any] | None:
        """Return a previously applied receipt for `idempotency_key`, or None."""
        ...

    async def apply_epk_v501_plan(self, plan: dict[str, Any]) -> dict[str, Any]:
        """Apply a pre-approved SUSPENDED-only EPK v501 plan once without retries."""
        ...

    async def reconcile_epk_plan(self, plan: dict[str, Any]) -> dict[str, Any]:
        """Perform a strictly read-only reconciliation for a previous EPK v501 plan."""
        ...

    async def rollback_campaigns(self, campaign_ids: list[str], *, idempotency_key: str = "") -> dict[str, Any]:
        """Suspend and delete draft campaigns created by a plan once without retries."""
        ...

    async def resume_campaigns(self, campaign_ids: list[str], *, idempotency_key: str = "") -> dict[str, Any]:
        """Resume campaigns created by a plan once without retries."""
        ...

    async def suspend_campaigns(self, campaign_ids: list[str], *, idempotency_key: str = "") -> dict[str, Any]:
        """Suspend campaigns created by a plan (without deleting) once without retries."""
        ...


@runtime_checkable
class MetrikaReadPort(Protocol):
    """Contract for reading read-only Yandex Metrika slices."""

    async def fetch_direct_placements(self, *, start_date: str, end_date: str) -> dict[str, Any]:
        """Return Metrika Direct placements breakdown with bounces, duration, and goals."""
        ...

    async def fetch_direct_search_phrases(self, *, start_date: str, end_date: str) -> dict[str, Any]:
        """Return Metrika Direct search phrases breakdown with goal conversions."""
        ...

    async def fetch_goal_conversions(self, *, start_date: str, end_date: str) -> dict[str, Any]:
        """Return Metrika active goal conversion summary for [start_date, end_date]."""
        ...


@runtime_checkable
class KnowledgeBasePort(Protocol):
    """Contract for deterministic/hybrid RAG retrieval over knowledge cards and playbooks."""

    def search(
        self,
        query: str,
        *,
        agent: str | None = None,
        niche: str | None = None,
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        """Return ranked knowledge items matching the query, agent, and niche."""
        ...

    def get_playbook(self, name: str) -> dict[str, Any] | None:
        """Return a playbook record by id or substring match, or None."""
        ...


@runtime_checkable
class StoragePort(Protocol):
    """Contract for persisting and retrieving per-thread specialist artifacts."""

    def latest_artifact(self, key: str) -> dict[str, Any] | None:
        """Return the latest saved artifact dict for `key`, or None."""
        ...

    def save_artifact(self, key: str, value: dict[str, Any]) -> None:
        """Persist an artifact dict under `key`."""
        ...
