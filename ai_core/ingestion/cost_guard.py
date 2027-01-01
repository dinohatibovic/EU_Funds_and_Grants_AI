"""Per-run caps so ingestion cannot spend unbounded Gemini tokens."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass
class CostGuard:
    max_docs: int
    max_tokens: int
    docs_used: int = 0
    tokens_used: int = 0

    @classmethod
    def from_env(cls) -> "CostGuard":
        return cls(
            max_docs=int(os.getenv("INGEST_MAX_DOCS_PER_RUN", "20")),
            max_tokens=int(os.getenv("INGEST_MAX_TOKENS_PER_RUN", "200000")),
        )

    def allow_document(self, estimated_tokens: int = 0) -> bool:
        if self.docs_used >= self.max_docs:
            return False
        if self.tokens_used + max(estimated_tokens, 0) > self.max_tokens:
            return False
        return True

    def record(self, *, docs: int = 1, tokens: int = 0) -> None:
        self.docs_used += docs
        self.tokens_used += max(tokens, 0)
