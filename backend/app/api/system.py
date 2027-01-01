"""
backend/app/api/system.py — Status i health check endpointi.
"""

from datetime import datetime, timezone

from fastapi import APIRouter

from ai_core.rag_pipeline.grant_visibility import (
    filter_user_visible_grants,
)
from ai_core.vector_store.grant_store import DEFAULT_VECTOR_COLLECTION
from backend.app.core import config
from backend.app.services import ai as ai_services

router = APIRouter()


@router.get("/")
def root():
    return {
        "message": "FinAssistBH AI Platform je Online",
        "version": config.APP_VERSION,
        "status": "running"
    }


@router.get("/health")
def health_check():
    """System Health Check za Render — prošireni status."""
    vector_docs = 0
    store = ai_services.vector_store or ai_services.chroma_client
    try:
        if store:
            vector_docs = store.collection.count()
    except Exception:
        pass

    grants_cache = ai_services._grants_cache
    visible_grants = filter_user_visible_grants(grants_cache)
    today = datetime.now(timezone.utc).date()
    urgent = [
        g for g in visible_grants
        if g.get("deadline") and g["deadline"] != "N/A"
        and (datetime.strptime(g["deadline"], "%Y-%m-%d").date() - today).days <= 30
        and (datetime.strptime(g["deadline"], "%Y-%m-%d").date() - today).days >= 0
    ] if visible_grants else []

    return {
        "status": "healthy",
        "version": config.APP_VERSION,
        "git_commit": config.GIT_COMMIT,
        "chroma_collection": DEFAULT_VECTOR_COLLECTION,
        "chroma_documents": vector_docs,
        "vector_backend": "pgvector" if config.DATABASE_URL else "sqlite",
        "database": "connected" if store else "disconnected",
        "db_type": "postgresql" if config.DATABASE_URL else "sqlite",
        "ai_engine": (
            "ready"
            if (
                ai_services.embedding_client
                and getattr(
                    ai_services.embedding_client,
                    "client",
                    ai_services.embedding_client,
                )
                is not None
            )
            else "offline"
        ),
        "grants_total": len(grants_cache),
        "grants_in_vector_db": vector_docs,
        "grants_urgent_30d": len(urgent),
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }
