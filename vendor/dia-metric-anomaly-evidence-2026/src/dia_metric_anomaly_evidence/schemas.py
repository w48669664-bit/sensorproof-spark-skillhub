"""Pydantic boundary models for request/response and findings."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from dia_metric_anomaly_evidence.constants import SKILL_VERSION


class Severity(StrEnum):
    """Finding severity levels."""

    error = "error"
    warn = "warn"
    info = "info"


class Action(StrEnum):
    """Supported pipeline actions."""

    diagnose = "diagnose"
    list_rules = "list_rules"


class AttributionHypothesis(StrEnum):
    """Non-causal attribution hypothesis labels."""

    data_quality = "data_quality"
    volume_spike = "volume_spike"
    volume_drop = "volume_drop"
    seasonality_candidate = "seasonality_candidate"
    coverage_gap = "coverage_gap"
    schema_drift = "schema_drift"
    key_integrity = "key_integrity"
    unknown = "unknown"


class EvidenceSpan(BaseModel):
    """Row/column evidence locator."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    row_index: int | None = Field(default=None, ge=0)
    column: str | None = None
    entity_id: str | None = None
    period: str | None = None
    metric: str | None = None


class EvidenceWindow(BaseModel):
    """Statistical window used for a finding."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    start_period: str | None = None
    end_period: str | None = None
    window_size: int | None = Field(default=None, ge=0)
    baseline_periods: list[str] = Field(default_factory=list)


class EvidenceStats(BaseModel):
    """Numeric evidence payload (rounded for determinism)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    value: float | None = None
    baseline: float | None = None
    threshold: float | None = None
    zscore: float | None = None
    iqr_low: float | None = None
    iqr_high: float | None = None
    ratio: float | None = None
    extra: dict[str, float | int | str | None] = Field(default_factory=dict)


class Finding(BaseModel):
    """Single anomaly finding with evidence and hypothesis (not causation)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rule_id: str = Field(min_length=1)
    severity: Severity
    message: str = Field(min_length=1)
    evidence_text: str = Field(min_length=1)
    suggestion: str = Field(min_length=1)
    attribution_hypothesis: AttributionHypothesis
    span: EvidenceSpan | None = None
    window: EvidenceWindow | None = None
    stats: EvidenceStats | None = None


class RulePackMeta(BaseModel):
    """Metadata for a loaded rule pack."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    version: str
    authority: Literal["example_only"]
    title: str
    source_note: str


class DiagnoseRequest(BaseModel):
    """Inbound diagnose request."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    action: Action = Action.diagnose
    table_path: str | None = None
    entity_col: str = "entity_id"
    period_col: str = "period"
    metric_col: str = "metric"
    value_col: str = "value"
    rule_pack_id: str = "example_default"
    sandbox_root: str | None = None
    expected_columns: list[str] | None = None


class TableSummary(BaseModel):
    """Lightweight table shape summary."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rows: int = Field(ge=0)
    columns: int = Field(ge=0)
    column_names: list[str]
    entities: int = Field(ge=0)
    periods: int = Field(ge=0)
    metrics: int = Field(ge=0)


class DiagnoseResponse(BaseModel):
    """Successful diagnose response."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    ok: Literal[True] = True
    skill_version: str = SKILL_VERSION
    score: float = Field(ge=0.0, le=1.0)
    findings: list[Finding]
    summary: TableSummary
    disclaimer: str
    rule_pack: RulePackMeta
    report_markdown: str
    notes: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _notes_are_hypotheses(self) -> DiagnoseResponse:
        # Structural placeholder: notes never claim causation in schema layer.
        return self


class RuleListItem(BaseModel):
    """One rule listed for list_rules action."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rule_id: str
    severity: Severity
    description: str
    enabled: bool


class ListRulesResponse(BaseModel):
    """Response for list_rules."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    ok: Literal[True] = True
    skill_version: str = SKILL_VERSION
    rule_pack: RulePackMeta
    rules: list[RuleListItem]
    disclaimer: str


class ErrorResponse(BaseModel):
    """Structured error response for CLI/API sinks."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    ok: Literal[False] = False
    skill_version: str = SKILL_VERSION
    error_code: str
    message: str
    disclaimer: str
    details: dict[str, Any] = Field(default_factory=dict)
