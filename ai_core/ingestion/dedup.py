"""Merge the same call published on multiple sites using embedding similarity."""

from __future__ import annotations

from ai_core.vector_store.grant_store import cosine_similarity

DEFAULT_DEDUP_THRESHOLD = 0.92


def find_duplicate_call_id(
    embedding: list[float],
    existing: list[tuple[str, list[float]]],
    *,
    threshold: float = DEFAULT_DEDUP_THRESHOLD,
) -> str | None:
    best_id = None
    best_score = threshold
    for call_id, other in existing:
        score = cosine_similarity(embedding, other)
        if score >= best_score:
            best_score = score
            best_id = call_id
    return best_id
