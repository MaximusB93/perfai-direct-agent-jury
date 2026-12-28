"""Standalone zero-DDL file-backed hybrid RAG index over markdown knowledge cards and playbooks."""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from .ports import KnowledgeBasePort
from .senior_prompts import get_senior_rag_entry

EMBED_DIM = 256
_TOKEN_RE = re.compile(r"[a-zа-яё0-9]+", re.I)
_URL_RE = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_CTRL_MD_RE = re.compile(r"[`#*_<>]+")

AGENT_TO_RAG_TAG: dict[str, str] = {
    "audit": "agent4_analytics",
    "semantics": "agent1_semantics",
    "copy": "agent3_copy",
    "creatives": "agent2_creatives",
    "launch": "all",
}

AGENT_TO_PLAYBOOK: dict[str, str] = {
    "audit": "playbook_agent4_analytics",
    "semantics": "playbook_agent1_semantics",
    "copy": "playbook_agent3_copy",
    "creatives": "playbook_agent2_creatives",
}


@dataclass(frozen=True)
class KnowledgeItem:
    id: str
    kind: str  # "card" | "playbook"
    title: str
    agent: str
    niche: str
    topic: str
    year: int
    confidence: str
    tags: tuple[str, ...]
    body: str
    summary: str

    def to_meta(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "title": self.title,
            "agent": self.agent,
            "niche": self.niche,
            "topic": self.topic,
            "year": self.year,
            "confidence": self.confidence,
            "tags": list(self.tags),
            "summary": self.summary,
        }


def _parse_frontmatter(raw: str, fallback_id: str) -> tuple[dict[str, Any], str]:
    text = raw.strip()
    meta: dict[str, Any] = {"id": fallback_id}
    body = text
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            fm_lines = parts[1].strip().splitlines()
            body = parts[2].strip()
            for line in fm_lines:
                if ":" not in line:
                    continue
                key, val = line.split(":", 1)
                k = key.strip()
                v = val.strip().strip('"').strip("'")
                if k == "tags" and v.startswith("[") and v.endswith("]"):
                    meta[k] = tuple(
                        item.strip().strip('"').strip("'")
                        for item in v[1:-1].split(",")
                        if item.strip()
                    )
                elif k == "year":
                    try:
                        meta[k] = int(v)
                    except ValueError:
                        meta[k] = 2026
                else:
                    meta[k] = v
    return meta, body


def _build_body_guidance(body: str, max_chars: int = 800) -> str:
    """Keep substantive bullets, numbered items, and compact table rows instead of only the first prose line."""
    lines: list[str] = []
    for raw_line in (body or "").splitlines():
        clean = raw_line.strip()
        if not clean:
            continue
        if clean.startswith("#"):
            heading = clean.lstrip("#").strip()
            if heading:
                lines.append(heading)
            continue
        if re.fullmatch(r"[\s|:-]+", clean):
            continue
        if clean.startswith("|") and clean.endswith("|"):
            cells = [c.strip() for c in clean.strip("|").split("|") if c.strip()]
            if cells:
                lines.append(" — ".join(cells))
            continue
        lines.append(clean)
    joined = " ; ".join(lines)
    return joined[:max_chars].strip()


def _first_meaningful_line(body: str) -> str:
    for line in body.splitlines():
        clean = line.strip().lstrip("#").strip()
        if clean and not clean.startswith(("-", "*", "|")) and len(clean) > 20:
            return clean[:220]
    return _build_body_guidance(body, 220)


def _tokenize(text: str) -> list[str]:
    return [tok.lower().replace("ё", "е") for tok in _TOKEN_RE.findall(text or "") if len(tok) >= 2]


def _embed_text(text: str) -> list[float]:
    vec = [0.0] * EMBED_DIM
    tokens = _tokenize(text)
    if not tokens:
        return vec

    def add_feat(feature: str, weight: float) -> None:
        digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(digest[:4], "little") % EMBED_DIM
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vec[idx] += sign * weight

    for tok in tokens:
        add_feat(f"w:{tok}", 2.2)
        if len(tok) >= 4:
            add_feat(f"s4:{tok[:4]}", 1.3)
        if len(tok) >= 5:
            for n in (3, 4, 5):
                for pos in range(0, len(tok) - n + 1):
                    add_feat(f"ng:{tok[pos:pos + n]}", 0.55)
    norm = math.sqrt(sum(v * v for v in vec))
    return [v / norm for v in vec] if norm > 0 else vec


def _cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


@lru_cache(maxsize=8)
def _load_index_for_dir(dir_str: str) -> tuple[tuple[KnowledgeItem, ...], dict[str, list[float]]]:
    root = Path(dir_str)
    items: list[KnowledgeItem] = []
    vectors: dict[str, list[float]] = {}
    for sub, kind in (("cards", "card"), ("playbooks", "playbook")):
        folder = root / sub
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.md")):
            raw = path.read_text(encoding="utf-8")
            meta, body = _parse_frontmatter(raw, path.stem)
            tags = meta.get("tags")
            if not isinstance(tags, tuple):
                tags = tuple(str(tags).split(",")) if tags else ()
            item = KnowledgeItem(
                id=str(meta.get("id") or path.stem),
                kind=kind,
                title=str(meta.get("title") or path.stem),
                agent=str(meta.get("agent") or "all"),
                niche=str(meta.get("niche") or "all"),
                topic=str(meta.get("topic") or "general"),
                year=int(meta.get("year") or 2026),
                confidence=str(meta.get("confidence") or "high"),
                tags=tags,
                body=body,
                summary=_first_meaningful_line(body),
            )
            items.append(item)
            vectors[item.id] = _embed_text(f"{item.title} {' '.join(item.tags)} {item.body[:1800]}")
    return tuple(items), vectors


def _clean_guidance(raw: str, max_len: int = 300) -> str:
    text = str(raw or "")
    text = _URL_RE.sub("", text)
    text = _EMAIL_RE.sub("", text)
    text = _CTRL_MD_RE.sub(" ", text)
    text = re.sub(r"javascript\s*:", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\b(?:sk|pk|tok)[_-][A-Za-z0-9._-]{8,}\b", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\bbearer\s+[A-Za-z0-9._-]{8,}\b", "", text, flags=re.IGNORECASE)
    return " ".join(text.split())[:max_len]


class FileKnowledgeBase:
    """File-backed deterministic hybrid knowledge base implementing KnowledgeBasePort."""

    def __init__(self, knowledge_dir: Path | str) -> None:
        self.knowledge_dir = Path(knowledge_dir).resolve()

    def _index(self) -> tuple[tuple[KnowledgeItem, ...], dict[str, list[float]]]:
        return _load_index_for_dir(str(self.knowledge_dir))

    def list_cards(
        self,
        *,
        agent: str | None = None,
        niche: str | None = None,
        kind: str | None = None,
    ) -> list[dict[str, Any]]:
        items, _ = self._index()
        result: list[dict[str, Any]] = []
        for item in items:
            if kind and item.kind != kind:
                continue
            if agent and item.agent not in {"all", agent}:
                continue
            if niche and item.niche not in {"all", niche}:
                continue
            result.append(item.to_meta())
        return result

    def get_playbook(self, name: str) -> dict[str, Any] | None:
        items, _ = self._index()
        for item in items:
            if item.id == name or (item.kind == "playbook" and name in item.id):
                return {**item.to_meta(), "body": item.body}
        return None

    def search(
        self,
        query: str,
        *,
        agent: str | None = None,
        niche: str | None = None,
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        items, vectors = self._index()
        q_tokens = set(_tokenize(query))
        q_vec = _embed_text(query)
        scored: list[tuple[float, KnowledgeItem]] = []

        for item in items:
            if agent and item.agent not in {"all", agent}:
                continue
            if niche and item.niche not in {"all", niche}:
                continue
            doc_tokens = set(_tokenize(f"{item.title} {' '.join(item.tags)} {item.topic} {item.body}"))
            lexical = len(q_tokens & doc_tokens) / max(1, len(q_tokens)) if q_tokens else 0.0
            semantic = max(0.0, _cosine(q_vec, vectors[item.id])) if query.strip() else 0.0
            boost = 0.05 if item.year >= 2026 else 0.0
            niche_boost = 0.08 if (niche and item.niche == niche) else 0.0
            score = 0.55 * lexical + 0.45 * semantic + boost + niche_boost
            if not query.strip() or score > 0.05:
                scored.append((round(score, 4), item))

        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [
            {**item.to_meta(), "score": score, "body": item.body[:1200]}
            for score, item in scored[: max(1, min(limit, 20))]
        ]


def retrieve_agent_rag(
    kb: KnowledgeBasePort,
    *,
    agent_id: str,
    niche: str,
    query: str,
    limit: int = 3,
) -> dict[str, Any]:
    """Fetch bounded RAG cards, optional playbook, prompt block, and UI source_notes."""
    rag_agent = AGENT_TO_RAG_TAG.get(agent_id, "all")
    raw_hits = kb.search(query, agent=rag_agent, niche=niche, limit=limit + 4)

    cards: list[dict[str, Any]] = []
    for hit in raw_hits:
        if hit.get("kind") == "playbook":
            continue
        cards.append({
            "id": str(hit.get("id") or ""),
            "title": str(hit.get("title") or ""),
            "summary": _clean_guidance(hit.get("summary") or "", 220),
            "guidance": _clean_guidance(
                _build_body_guidance(str(hit.get("body") or ""), 800) or str(hit.get("summary") or ""),
                800,
            ),
            "score": float(hit.get("score") or 0.0),
        })
        if len(cards) >= limit:
            break

    # Ensure niche-specific moderation card is surfaced for restricted niches in copy.
    if agent_id == "copy" and niche == "restricted" and not any(
        c["id"] == "moderation_restricted_medicine_finance" for c in cards
    ):
        for hit in kb.search("модерация медицина финансы", agent=rag_agent, niche="restricted", limit=4):
            if hit.get("id") == "moderation_restricted_medicine_finance":
                restricted_card = {
                    "id": str(hit["id"]),
                    "title": str(hit.get("title") or ""),
                    "summary": _clean_guidance(hit.get("summary") or "", 220),
                    "guidance": _clean_guidance(
                        _build_body_guidance(str(hit.get("body") or ""), 800) or str(hit.get("summary") or ""),
                        800,
                    ),
                    "score": float(hit.get("score") or 1.0),
                }
                cards = [restricted_card, *cards[: max(0, limit - 1)]]
                break

    playbook_id = AGENT_TO_PLAYBOOK.get(agent_id)
    playbook = kb.get_playbook(playbook_id) if playbook_id else None

    card_ids = [c["id"] for c in cards if c["id"]]
    prompt_block: list[dict[str, str]] = []
    total_chars = 0
    for c in cards:
        entry = {
            "id": c["id"],
            "title": _clean_guidance(c["title"], 90),
            "guidance": c["guidance"],
        }
        entry_len = len(entry["id"]) + len(entry["title"]) + len(entry["guidance"])
        if prompt_block and total_chars + entry_len > 2400:
            break
        prompt_block.append(entry)
        total_chars += entry_len

    source_notes: list[dict[str, str]] = [
        {
            "label": f"База знаний · {_clean_guidance(c['title'], 64)}",
            "message": f"[{c['id']}] {c['summary'][:160]}",
        }
        for c in cards
        if c["id"]
    ]

    if playbook and playbook.get("id"):
        pb_id = str(playbook["id"])
        pb_title = _clean_guidance(playbook.get("title") or pb_id, 64)
        pb_summary = _clean_guidance(playbook.get("summary") or "", 160)
        pb_guidance = _clean_guidance(
            _build_body_guidance(str(playbook.get("body") or ""), 500) or pb_summary,
            500,
        )
        if pb_id not in card_ids:
            card_ids.append(pb_id)
        if total_chars + len(pb_guidance) <= 2900:
            prompt_block.append({
                "id": pb_id,
                "title": pb_title,
                "guidance": pb_guidance,
            })
        source_notes.append({
            "label": f"Плейбук · {pb_title}",
            "message": f"[{pb_id}] {pb_summary}",
        })

    senior_entry = get_senior_rag_entry(agent_id)
    if senior_entry.get("id"):
        if senior_entry["id"] not in card_ids:
            card_ids.append(senior_entry["id"])
        prompt_block.append(senior_entry)
        source_notes.append({
            "label": f"Методика · {senior_entry['title']}",
            "message": f"[{senior_entry['id']}] {senior_entry['guidance'][:160]}",
        })

    return {
        "card_ids": card_ids,
        "cards": [
            {"id": c["id"], "title": c["title"], "summary": c["summary"], "score": c["score"]}
            for c in cards
        ],
        "prompt_block": prompt_block,
        "source_notes": source_notes,
    }
