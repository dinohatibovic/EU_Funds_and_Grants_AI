"""Strict extraction schema: every field needs a page citation and confidence."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

REQUIRED_CITED_FIELDS = (
    "title",
    "deadline",
    "budget",
    "eligibility",
    "call_type",
)


class CitedField(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    value: str = Field(min_length=1)
    page: int = Field(ge=1)
    quote: str = Field(min_length=1)
    confidence: float = Field(ge=0.0, le=1.0)
    document_id: str = Field(min_length=1)

    @field_validator("quote")
    @classmethod
    def quote_must_be_source_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("cited field quote is required")
        return value


class ExtractionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    classification: str
    call_type: str
    fields: dict[str, CitedField]

    @field_validator("classification")
    @classmethod
    def classification_allowed(cls, value: str) -> str:
        allowed = {"funding", "noise"}
        if value not in allowed:
            raise ValueError("classification must be funding or noise")
        return value

    @field_validator("call_type")
    @classmethod
    def call_type_allowed(cls, value: str) -> str:
        allowed = {"grant", "credit"}
        if value not in allowed:
            raise ValueError("call_type must be grant or credit")
        return value

    @model_validator(mode="after")
    def funding_fields_must_be_cited(self) -> "ExtractionResult":
        if self.classification != "funding":
            return self
        missing = [name for name in REQUIRED_CITED_FIELDS if name not in self.fields]
        if missing:
            raise ValueError(
                "funding extraction missing cited fields: " + ", ".join(missing)
            )
        return self


def parse_extraction_payload(payload: dict[str, Any]) -> ExtractionResult:
    """Validate model JSON and reject uncited or incomplete fields."""
    if not isinstance(payload, dict):
        raise ValueError("extraction payload must be an object")
    raw_fields = payload.get("fields")
    if not isinstance(raw_fields, dict):
        raise ValueError("extraction fields must be an object")

    cleaned: dict[str, Any] = {}
    for name, raw in raw_fields.items():
        if not isinstance(raw, dict):
            raise ValueError(f"field {name} must be an object with citation")
        if not str(raw.get("quote") or "").strip():
            raise ValueError(f"field {name} rejected: missing quote citation")
        if raw.get("page") in (None, ""):
            raise ValueError(f"field {name} rejected: missing page citation")
        if raw.get("confidence") in (None, ""):
            raise ValueError(f"field {name} rejected: missing confidence")
        if not str(raw.get("document_id") or "").strip():
            raise ValueError(f"field {name} rejected: missing document_id")
        cleaned[name] = raw

    return ExtractionResult.model_validate(
        {
            "classification": payload.get("classification"),
            "call_type": payload.get("call_type") or "grant",
            "fields": cleaned,
        }
    )
