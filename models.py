from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Any, Callable

from pydantic import BaseModel, ConfigDict, Field


class Decision(str, Enum):
    APPROVE = "Approve"
    REVIEW = "Review"
    REJECT = "Reject"


class CheckStatus(str, Enum):
    PASS = "pass"
    REVIEW = "review"
    REJECT = "reject"
    UNRESOLVED = "unresolved"


class FieldSource(str, Enum):
    LOCAL = "local"
    AI_VERIFIED = "AI verified"
    UNREADABLE = "unreadable"
    DEFAULT = "default"


class Invoice(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    vendor: str | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None
    po_number: str | None = None
    currency: str | None = None
    line_items: list[Decimal] = Field(default_factory=list)
    subtotal: Decimal | None = None
    shipping: Decimal | None = None
    tax: Decimal | None = None
    total: Decimal | None = None


class Vendor(BaseModel):
    name: str
    aliases: list[str] = Field(default_factory=list)
    approved: bool = True


class PurchaseOrder(BaseModel):
    number: str
    vendor: str
    currency: str
    value: Decimal
    shipping_allowance: Decimal


class HistoryRecord(BaseModel):
    vendor: str | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None
    po_number: str | None = None
    currency: str | None = None
    subtotal: Decimal | None = None
    shipping: Decimal | None = None
    tax: Decimal | None = None
    total: Decimal | None = None
    decision: Decision


class RuleCheck(BaseModel):
    name: str
    status: CheckStatus
    reason: str


class ExtractionResult(BaseModel):
    invoice: Invoice
    field_sources: dict[str, FieldSource] = Field(default_factory=dict)
    suggestions: dict[str, Any] = Field(default_factory=dict)
    conflicts: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    ai_called: bool = False
    ai_status: str | None = None


class PipelineRun(BaseModel):
    run_id: int | None = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    filename: str
    file_hash: str
    invoice: Invoice
    field_sources: dict[str, FieldSource] = Field(default_factory=dict)
    suggestions: dict[str, Any] = Field(default_factory=dict)
    conflicts: list[str] = Field(default_factory=list)
    checks: list[RuleCheck] = Field(default_factory=list)
    decision: Decision | None = None
    reasons: list[str] = Field(default_factory=list)
    error: str | None = None
    ai_called: bool = False
    ai_status: str | None = None


ProgressCallback = Callable[[str, str], None]
