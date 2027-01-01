"""Grant catalog: import, auto-close, and reconstruction of API records.

The relational catalog is the source of truth after import. ``data/grants.json``
remains the seed dataset and is imported without changing recorded statuses.
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timezone
from typing import Any
from urllib.parse import urlparse

from ai_core.rag_pipeline.grant_visibility import (
    CLOSED_STATUSES,
    OPEN_STATUSES,
    UNVERIFIED_STATUSES,
    parse_deadline,
)
from backend.app.core.database import db_ctx, db_exec, q

logger = logging.getLogger("eu_grants_api")

APPROVED_LEGACY_STATUSES = frozenset(
    {
        "otvoren",
        "open",
        "verified",
        "rolling",
        "u_pripremi",
        "zatvoren",
        "closed",
    }
)
CREDIT_HINTS = ("kredit", "credit", "zajam", "loan", "pozajmic")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _json_dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _json_load(value: Any, default: Any) -> Any:
    if value is None or value == "":
        return default
    if isinstance(value, (list, dict)):
        return value
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default


def _row_to_dict(row: Any) -> dict[str, Any]:
    if row is None:
        return {}
    if isinstance(row, dict):
        return dict(row)
    return {key: row[key] for key in row.keys()}


def infer_call_type(record: dict[str, Any]) -> str:
    haystack = " ".join(
        str(record.get(key) or "")
        for key in ("title", "description", "category", "budget", "note")
    ).lower()
    if any(hint in haystack for hint in CREDIT_HINTS):
        return "credit"
    return "grant"


def infer_verification_status(record: dict[str, Any]) -> str:
    status = str(record.get("status") or "").strip().lower()
    score = record.get("verified_score")
    try:
        numeric_score = int(score)
    except (TypeError, ValueError):
        numeric_score = 0
    url = str(record.get("url") or "").strip()
    parsed = urlparse(url)
    has_source = parsed.scheme in {"http", "https"} and bool(parsed.netloc)

    if status in UNVERIFIED_STATUSES or not status:
        return "unverified"
    if numeric_score < 50 or not has_source:
        return "unverified"
    if status in APPROVED_LEGACY_STATUSES:
        return "approved"
    return "unverified"


def infer_lifecycle_status(
    record: dict[str, Any],
    *,
    today: date | None = None,
) -> str:
    status = str(record.get("status") or "").strip().lower()
    deadline = parse_deadline(record.get("deadline"))
    as_of = today or datetime.now(timezone.utc).date()

    if deadline is not None and deadline < as_of:
        return "closed"
    if status in CLOSED_STATUSES:
        return "closed"
    if status in OPEN_STATUSES:
        return "open"
    if status == "u_pripremi":
        return "upcoming"
    if status == "rolling":
        return "open"
    return "unknown"


def split_budget_fields(record: dict[str, Any]) -> tuple[str | None, str | None]:
    budget = str(record.get("budget") or "").strip() or None
    per_beneficiary = None
    total_budget = budget
    if budget and "po " in budget.lower():
        per_beneficiary = budget
    explicit_total = record.get("total_budget")
    explicit_per = record.get("per_beneficiary_amount")
    if explicit_total:
        total_budget = str(explicit_total)
    if explicit_per:
        per_beneficiary = str(explicit_per)
    return total_budget, per_beneficiary


def source_id_for_url(url: str) -> str:
    parsed = urlparse(url)
    host = (parsed.netloc or "unknown").lower().replace("www.", "")
    cleaned = "".join(ch if ch.isalnum() else "_" for ch in host).strip("_")
    return cleaned or "unknown_source"


def _upsert_source(conn, cursor_factory, record: dict[str, Any], checked_at: str) -> str | None:
    url = str(record.get("url") or "").strip()
    if not url:
        return None
    source_id = source_id_for_url(url)
    parsed = urlparse(url)
    homepage = f"{parsed.scheme}://{parsed.netloc}/" if parsed.netloc else url
    existing = db_exec(
        conn,
        cursor_factory,
        q("SELECT id FROM sources WHERE id = ?"),
        (source_id,),
    ).fetchone()
    if existing:
        db_exec(
            conn,
            cursor_factory,
            q("UPDATE sources SET last_checked_at = ? WHERE id = ?"),
            (checked_at, source_id),
        )
    else:
        db_exec(
            conn,
            cursor_factory,
            q("""
            INSERT INTO sources (
                id, name, homepage_url, listing_url, source_kind,
                priority, last_checked_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """),
            (
                source_id,
                parsed.netloc or source_id,
                homepage,
                url,
                "official",
                int(record.get("source_priority") or 50),
                checked_at,
            ),
        )
    return source_id


def import_grant_record(
    record: dict[str, Any],
    *,
    checked_at: str | None = None,
    overwrite: bool = False,
) -> str:
    """Insert one grants.json record. Existing IDs are left unchanged unless overwrite."""
    call_id = str(record.get("id") or "").strip()
    if not call_id:
        raise ValueError("Grant record is missing id")

    checked = checked_at or utc_now_iso()
    total_budget, per_beneficiary = split_budget_fields(record)
    deadline = record.get("deadline")
    deadline_text = str(deadline).strip() if deadline else None

    with db_ctx() as (conn, cursor_factory):
        existing = db_exec(
            conn,
            cursor_factory,
            q("SELECT id FROM calls WHERE id = ?"),
            (call_id,),
        ).fetchone()
        if existing and not overwrite:
            return "skipped"

        source_id = _upsert_source(conn, cursor_factory, record, checked)
        values = (
            str(record.get("title") or call_id),
            str(record.get("description") or ""),
            str(record.get("category") or ""),
            infer_call_type(record),
            infer_verification_status(record),
            infer_lifecycle_status(record),
            str(record.get("status") or "neprovjereno"),
            total_budget,
            per_beneficiary,
            str(record.get("budget") or "") or None,
            deadline_text,
            deadline_text,
            checked,
            str(record.get("url") or "") or None,
            str(record.get("relevance") or "") or None,
            record.get("verified_score"),
            record.get("source_priority"),
            _json_dump(record.get("regions") or []),
            _json_dump(record.get("beneficiary_types") or []),
            _json_dump(record.get("sectors") or []),
            str(record.get("note") or "") or None,
            record.get("next_expected"),
            _json_dump(record.get("deadlines") or []),
            record.get("deadline_validation_status"),
            _json_dump(record),
            call_id,
        )

        if existing:
            db_exec(
                conn,
                cursor_factory,
                q("""
                UPDATE calls SET
                    title = ?, description = ?, category = ?,
                    call_type = ?, verification_status = ?,
                    lifecycle_status = ?, legacy_status = ?,
                    total_budget = ?, per_beneficiary_amount = ?,
                    budget = ?, deadline = ?, deadline_raw = ?,
                    last_checked_at = ?, url = ?, relevance = ?,
                    verified_score = ?, source_priority = ?,
                    regions = ?, beneficiary_types = ?, sectors = ?,
                    note = ?, next_expected = ?, deadlines = ?,
                    deadline_validation_status = ?, payload = ?,
                    updated_at = ?
                WHERE id = ?
                """),
                values[:-1] + (checked, call_id),
            )
            action = "updated"
        else:
            db_exec(
                conn,
                cursor_factory,
                q("""
                INSERT INTO calls (
                    title, description, category, call_type, verification_status,
                    lifecycle_status, legacy_status, total_budget,
                    per_beneficiary_amount, budget, deadline, deadline_raw,
                    last_checked_at, url, relevance, verified_score,
                    source_priority, regions, beneficiary_types, sectors, note,
                    next_expected, deadlines, deadline_validation_status,
                    payload, id
                ) VALUES (
                    ?, ?, ?, ?, ?,
                    ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?, ?,
                    ?, ?
                )
                """),
                values,
            )
            action = "inserted"

        if source_id:
            db_exec(
                conn,
                cursor_factory,
                q("""
                INSERT INTO call_sources (call_id, source_id, source_url)
                VALUES (?, ?, ?)
                ON CONFLICT (call_id, source_url) DO NOTHING
                """)
                if _supports_on_conflict()
                else q("""
                INSERT OR IGNORE INTO call_sources (call_id, source_id, source_url)
                VALUES (?, ?, ?)
                """),
                (call_id, source_id, str(record.get("url") or "")),
            )

        db_exec(
            conn,
            cursor_factory,
            q("""
            INSERT INTO review_decisions (
                call_id, reviewer_email, decision, notes
            ) VALUES (?, ?, ?, ?)
            """),
            (
                call_id,
                "import@finassistbh.local",
                "imported",
                "Uvezeno iz data/grants.json uz očuvanje postojećeg statusa.",
            ),
        )
        return action


def _supports_on_conflict() -> bool:
    from backend.app.core import config

    return bool(config.DATABASE_URL)


def import_grants_from_file(path, *, overwrite: bool = False) -> dict[str, int]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError("grants.json mora biti lista zapisa")

    counts = {"inserted": 0, "updated": 0, "skipped": 0}
    checked_at = utc_now_iso()
    for record in payload:
        action = import_grant_record(
            record,
            checked_at=checked_at,
            overwrite=overwrite,
        )
        counts[action] = counts.get(action, 0) + 1
    logger.info(
        "Imported grants.json into catalog: inserted=%s updated=%s skipped=%s",
        counts["inserted"],
        counts["updated"],
        counts["skipped"],
    )
    return counts


def auto_close_expired_calls(*, today: date | None = None) -> int:
    """Close calls whose dated deadline is before today. Returns closed count."""
    as_of = today or datetime.now(timezone.utc).date()
    closed = 0
    closed_ids: list[str] = []
    with db_ctx() as (conn, cursor_factory):
        rows = db_exec(
            conn,
            cursor_factory,
            "SELECT id, deadline, lifecycle_status, legacy_status, payload FROM calls",
        ).fetchall()
        for raw in rows:
            row = _row_to_dict(raw)
            deadline = parse_deadline(row.get("deadline"))
            if deadline is None or deadline >= as_of:
                continue
            if row.get("lifecycle_status") == "closed" and str(
                row.get("legacy_status") or ""
            ).lower() in CLOSED_STATUSES:
                continue

            payload = _json_load(row.get("payload"), {})
            if isinstance(payload, dict):
                payload["status"] = "zatvoren"
            db_exec(
                conn,
                cursor_factory,
                q("""
                UPDATE calls
                SET lifecycle_status = ?,
                    legacy_status = ?,
                    payload = ?,
                    updated_at = ?
                WHERE id = ?
                """),
                (
                    "closed",
                    "zatvoren",
                    _json_dump(payload),
                    utc_now_iso(),
                    row["id"],
                ),
            )
            closed += 1
            closed_ids.append(str(row["id"]))
    if closed:
        logger.info("Auto-closed %s calls after deadline.", closed)
        _refresh_closed_call_embeddings(closed_ids)
    return closed


def _refresh_closed_call_embeddings(call_ids: list[str]) -> None:
    """Keep stored embedding metadata aligned after auto-close."""
    try:
        from backend.app.services import ai as ai_services
    except Exception as exc:
        logger.warning("AI sloj nije dostupan nakon auto-close (%s).", exc)
        return

    for call_id in call_ids:
        try:
            ai_services.sync_catalog_call_embedding(call_id)
        except Exception as exc:
            logger.warning(
                "Metadata embeddinga nije osvježena za %s (%s).",
                call_id,
                exc,
            )
    try:
        ai_services.load_grants_cache()
    except Exception as exc:
        logger.warning("Grants cache nije osvježen nakon auto-close (%s).", exc)


def call_to_grant_record(row: dict[str, Any]) -> dict[str, Any]:
    payload = _json_load(row.get("payload"), {})
    record = dict(payload) if isinstance(payload, dict) else {}
    record["id"] = row.get("id") or record.get("id")
    record["title"] = row.get("title") or record.get("title")
    record["description"] = row.get("description") if row.get("description") is not None else record.get("description", "")
    record["category"] = row.get("category") if row.get("category") is not None else record.get("category", "")
    record["budget"] = row.get("budget") if row.get("budget") is not None else record.get("budget")
    record["deadline"] = row.get("deadline") if row.get("deadline") not in ("", None) else record.get("deadline")
    record["url"] = row.get("url") if row.get("url") is not None else record.get("url", "")
    record["relevance"] = row.get("relevance") if row.get("relevance") is not None else record.get("relevance", "")
    record["status"] = row.get("legacy_status") or record.get("status")
    record["verified_score"] = (
        row.get("verified_score")
        if row.get("verified_score") is not None
        else record.get("verified_score")
    )
    record["source_priority"] = (
        row.get("source_priority")
        if row.get("source_priority") is not None
        else record.get("source_priority")
    )
    record["regions"] = _json_load(row.get("regions"), record.get("regions") or [])
    record["beneficiary_types"] = _json_load(
        row.get("beneficiary_types"),
        record.get("beneficiary_types") or [],
    )
    record["sectors"] = _json_load(row.get("sectors"), record.get("sectors") or [])
    record["next_expected"] = row.get("next_expected") or record.get("next_expected")
    record["call_type"] = row.get("call_type") or "grant"
    record["verification_status"] = row.get("verification_status")
    record["lifecycle_status"] = row.get("lifecycle_status")
    record["featured"] = bool(record.get("featured"))
    record["total_budget"] = row.get("total_budget")
    record["per_beneficiary_amount"] = row.get("per_beneficiary_amount")
    last_checked = row.get("last_checked_at")
    if isinstance(last_checked, datetime):
        last_checked = last_checked.isoformat()
    record["last_checked_at"] = last_checked
    return record


def list_catalog_grants() -> list[dict[str, Any]]:
    with db_ctx() as (conn, cursor_factory):
        rows = db_exec(
            conn,
            cursor_factory,
            "SELECT * FROM calls ORDER BY id",
        ).fetchall()
    return [call_to_grant_record(_row_to_dict(row)) for row in rows]


def catalog_updated_stamp() -> str:
    with db_ctx() as (conn, cursor_factory):
        row = db_exec(
            conn,
            cursor_factory,
            "SELECT MAX(updated_at) AS stamp, COUNT(*) AS n FROM calls",
        ).fetchone()
    data = _row_to_dict(row) if row is not None else {}
    return f"{data.get('stamp') or ''}:{data.get('n') or 0}"


def catalog_call_count() -> int:
    with db_ctx() as (conn, cursor_factory):
        row = db_exec(
            conn,
            cursor_factory,
            "SELECT COUNT(*) AS n FROM calls",
        ).fetchone()
    data = _row_to_dict(row)
    return int(data.get("n") or data.get("count") or 0)


def get_catalog_grant(call_id: str) -> dict[str, Any] | None:
    with db_ctx() as (conn, cursor_factory):
        row = db_exec(
            conn,
            cursor_factory,
            q("SELECT * FROM calls WHERE id = ?"),
            (call_id,),
        ).fetchone()
    if not row:
        return None
    return call_to_grant_record(_row_to_dict(row))


def overlay_live_catalog_metadata(metadatas: list[Any]) -> list[dict[str, Any]]:
    """Replace search-hit visibility fields with the current catalog state.

    Vector metadata can lag behind admin review and auto-close. When a call
    exists in ``calls``, that row is authoritative for status, verification
    and lifecycle. Hits without a catalog row keep their stored metadata so
    JSON fallback and isolated retrieval tests still work.
    """
    try:
        records = {
            str(record.get("id") or ""): record
            for record in list_catalog_grants()
            if record.get("id")
        }
    except Exception as exc:
        logger.warning("Katalog nije dostupan za filter pretrage (%s).", exc)
        return [dict(meta or {}) for meta in metadatas]

    overlaid: list[dict[str, Any]] = []
    for metadata in metadatas:
        meta = dict(metadata or {})
        grant_id = str(meta.get("grant_id") or meta.get("id") or "")
        record = records.get(grant_id) if records else None
        if record:
            meta["grant_id"] = grant_id
            meta["status"] = record.get("status") or ""
            deadline = record.get("deadline")
            meta["deadline"] = str(deadline) if deadline else ""
            meta["url"] = record.get("url") or ""
            if record.get("verified_score") is not None:
                meta["verified_score"] = record.get("verified_score")
            meta["verification_status"] = str(
                record.get("verification_status") or ""
            )
            meta["lifecycle_status"] = str(record.get("lifecycle_status") or "")
            for key in ("title", "budget", "category", "relevance"):
                value = record.get(key)
                if value not in (None, ""):
                    meta[key] = value
        overlaid.append(meta)
    return overlaid
