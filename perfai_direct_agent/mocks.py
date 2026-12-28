"""Lightweight in-memory mock adapters for standalone tests and jury local demos."""

from __future__ import annotations

from typing import Any, Literal


class MockLLMTransport:
    """Scripted mock implementing LLMTransportPort."""

    def __init__(self, responses: list[tuple[dict[str, Any], dict[str, Any]]]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    async def complete_json(
        self,
        *,
        model: str,
        system_prompt: str,
        user_payload: dict[str, Any],
        json_schema: dict[str, Any],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        self.calls.append({
            "model": model,
            "system_prompt": system_prompt,
            "user_payload": user_payload,
            "json_schema": json_schema,
        })
        if not self._responses:
            return {"summary": "mock ok"}, {"reported_model": model, "finish_reason": "stop", "cost_rub": "0", "request_id": "mock"}
        return self._responses.pop(0)


class MockDirectRead:
    """In-memory mock implementing DirectReadPort."""

    def __init__(self, placements: dict[str, Any] | None = None, search_terms: dict[str, Any] | None = None) -> None:
        self._placements = placements or {"state": "ok", "complete": True, "evidence": []}
        self._search_terms = search_terms or {"state": "ok", "complete": True, "evidence": []}

    async def fetch_placements(self, *, start_date: str, end_date: str) -> dict[str, Any]:
        return self._placements

    async def fetch_search_terms(self, *, start_date: str, end_date: str) -> dict[str, Any]:
        return self._search_terms


class MockDirectWrite:
    """In-memory mock implementing DirectWritePort with idempotency and UNKNOWN modes."""

    def __init__(
        self,
        mode: Literal["ok", "unknown", "error"] = "ok",
        *,
        fail_rollback_unknown: bool = False,
    ) -> None:
        self.mode = mode
        self.fail_rollback_unknown = fail_rollback_unknown
        self._receipts: dict[str, dict[str, Any]] = {}
        self.applied_plans: list[dict[str, Any]] = []
        self.rolled_back_ids: list[str] = []
        self.resumed_ids: list[str] = []
        self.suspended_ids: list[str] = []

    async def check_idempotency(self, idempotency_key: str) -> dict[str, Any] | None:
        return self._receipts.get(idempotency_key)

    async def apply_epk_v501_plan(self, plan: dict[str, Any]) -> dict[str, Any]:
        key = str(plan.get("idempotency_key") or "")
        self.applied_plans.append(plan)
        if self.mode == "unknown":
            return {"status": "UNKNOWN", "unknown": True, "reason": "simulated_timeout_after_dispatch"}
        if self.mode == "error":
            raise RuntimeError("simulated_transport_failure")
        campaigns = (plan.get("payloads") or {}).get("campaigns_add") or []
        created_ids = [f"cmp_mock_{i}" for i in range(1, len(campaigns) + 1)]
        receipt = {
            "status": "applied_suspended",
            "idempotency_key": key,
            "created_campaign_ids": created_ids,
            "campaign_status": "SUSPENDED",
        }
        if key:
            self._receipts[key] = receipt
        return receipt

    async def reconcile_epk_plan(self, plan: dict[str, Any]) -> dict[str, Any]:
        key = str(plan.get("idempotency_key") or "")
        existing = self._receipts.get(key)
        if existing and existing.get("created_campaign_ids"):
            ids = list(existing["created_campaign_ids"])
            return {
                "status": "reconciled_found",
                "matched_campaigns": [{"id": cid, "status": "SUSPENDED"} for cid in ids],
                "created_campaign_ids": ids,
            }
        return {"status": "reconciled_absent", "matched_campaigns": [], "created_campaign_ids": []}

    async def rollback_campaigns(self, campaign_ids: list[str], *, idempotency_key: str = "") -> dict[str, Any]:
        if self.fail_rollback_unknown:
            return {"status": "UNKNOWN", "unknown": True, "reason": "simulated_rollback_timeout"}
        clean = [str(cid) for cid in campaign_ids if str(cid).strip()]
        self.rolled_back_ids.extend(clean)
        return {
            "status": "rolled_back",
            "idempotency_key": idempotency_key,
            "suspended_campaign_ids": clean,
            "deleted_campaign_ids": clean,
        }

    async def resume_campaigns(self, campaign_ids: list[str], *, idempotency_key: str = "") -> dict[str, Any]:
        if self.mode == "unknown":
            return {"status": "UNKNOWN", "unknown": True, "reason": "simulated_resume_timeout"}
        clean = [str(cid) for cid in campaign_ids if str(cid).strip()]
        self.resumed_ids.extend(clean)
        return {
            "status": "resumed",
            "idempotency_key": idempotency_key,
            "created_campaign_ids": clean,
            "campaign_status": "ACTIVE",
        }

    async def suspend_campaigns(self, campaign_ids: list[str], *, idempotency_key: str = "") -> dict[str, Any]:
        if self.mode == "unknown":
            return {"status": "UNKNOWN", "unknown": True, "reason": "simulated_suspend_timeout"}
        clean = [str(cid) for cid in campaign_ids if str(cid).strip()]
        self.suspended_ids.extend(clean)
        return {
            "status": "suspended",
            "idempotency_key": idempotency_key,
            "created_campaign_ids": clean,
            "campaign_status": "SUSPENDED",
        }


class MockMetrikaRead:
    """In-memory mock implementing MetrikaReadPort."""

    def __init__(
        self,
        direct_placements: dict[str, Any] | None = None,
        direct_search_phrases: dict[str, Any] | None = None,
        goal_conversions: dict[str, Any] | None = None,
    ) -> None:
        self._direct_placements = direct_placements or {"state": "ok", "complete": True, "evidence": []}
        self._direct_search_phrases = direct_search_phrases or {"state": "ok", "complete": True, "evidence": []}
        self._goal_conversions = goal_conversions or {"state": "ok", "complete": True, "evidence": []}

    async def fetch_direct_placements(self, *, start_date: str, end_date: str) -> dict[str, Any]:
        return self._direct_placements

    async def fetch_direct_search_phrases(self, *, start_date: str, end_date: str) -> dict[str, Any]:
        return self._direct_search_phrases

    async def fetch_goal_conversions(self, *, start_date: str, end_date: str) -> dict[str, Any]:
        return self._goal_conversions


class InMemoryStorage:
    """In-memory mock implementing StoragePort."""

    def __init__(self) -> None:
        self._artifacts: dict[str, dict[str, Any]] = {}

    def latest_artifact(self, key: str) -> dict[str, Any] | None:
        return self._artifacts.get(key)

    def save_artifact(self, key: str, value: dict[str, Any]) -> None:
        self._artifacts[key] = value
