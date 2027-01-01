"""Document storage: local directory by default, Supabase Storage when configured."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from urllib.parse import quote

import requests

from backend.app.core.config import ROOT_DIR


def content_hash(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


class DocumentStorage:
    def __init__(self) -> None:
        self.backend = (os.getenv("STORAGE_BACKEND") or "local").strip().lower()
        self.local_dir = Path(
            os.getenv("DOCUMENT_STORE_PATH") or (ROOT_DIR / "data" / "document_store")
        )
        self.supabase_url = (os.getenv("SUPABASE_URL") or "").rstrip("/")
        self.supabase_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY") or ""
        self.bucket = os.getenv("SUPABASE_STORAGE_BUCKET") or "grant-documents"

    def save(self, filename: str, payload: bytes, content_type: str) -> dict[str, str]:
        digest = content_hash(payload)
        safe_name = f"{digest}_{Path(filename).name}"
        if self.backend == "supabase":
            return self._save_supabase(safe_name, payload, content_type, digest)
        return self._save_local(safe_name, payload, digest)

    def _save_local(self, filename: str, payload: bytes, digest: str) -> dict[str, str]:
        self.local_dir.mkdir(parents=True, exist_ok=True)
        path = self.local_dir / filename
        path.write_bytes(payload)
        return {
            "storage_backend": "local",
            "storage_path": str(path),
            "content_hash": digest,
        }

    def _save_supabase(
        self,
        filename: str,
        payload: bytes,
        content_type: str,
        digest: str,
    ) -> dict[str, str]:
        if not self.supabase_url or not self.supabase_key:
            raise RuntimeError(
                "STORAGE_BACKEND=supabase zahtijeva SUPABASE_URL i SUPABASE_SERVICE_ROLE_KEY"
            )
        url = (
            f"{self.supabase_url}/storage/v1/object/"
            f"{quote(self.bucket)}/{quote(filename)}"
        )
        response = requests.post(
            url,
            data=payload,
            headers={
                "Authorization": f"Bearer {self.supabase_key}",
                "Content-Type": content_type or "application/octet-stream",
                "x-upsert": "true",
            },
            timeout=30,
        )
        response.raise_for_status()
        return {
            "storage_backend": "supabase",
            "storage_path": f"{self.bucket}/{filename}",
            "content_hash": digest,
        }
