"""End-to-end diagnose pipeline (offline, deterministic)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from dia_metric_anomaly_evidence.constants import DISCLAIMER
from dia_metric_anomaly_evidence.detectors import run_all_detectors
from dia_metric_anomaly_evidence.exceptions import SkillError, UnsupportedActionError
from dia_metric_anomaly_evidence.ingest import (
    expected_column_check,
    load_table,
    normalize_long_table,
)
from dia_metric_anomaly_evidence.report import compute_score, render_markdown
from dia_metric_anomaly_evidence.rule_loader import (
    enabled_rule_ids,
    load_rule_pack,
    rule_params_map,
    rules_to_list_items,
)
from dia_metric_anomaly_evidence.safety import resolve_input_path, resolve_sandbox_root
from dia_metric_anomaly_evidence.schemas import (
    Action,
    DiagnoseRequest,
    DiagnoseResponse,
    ErrorResponse,
    ListRulesResponse,
    TableSummary,
)


def _build_summary(df_long: pd.DataFrame) -> TableSummary:
    entities = len({str(x) for x in df_long["entity_id"].tolist()})
    periods = len({str(x) for x in df_long["period"].tolist()})
    metrics = len({str(x) for x in df_long["metric"].tolist()})
    return TableSummary(
        rows=int(len(df_long)),
        columns=4,
        column_names=["entity_id", "period", "metric", "value"],
        entities=entities,
        periods=periods,
        metrics=metrics,
    )


def diagnose(request: DiagnoseRequest) -> DiagnoseResponse:
    """Run full diagnose path for a table file."""
    if request.table_path is None or request.table_path.strip() == "":
        from dia_metric_anomaly_evidence.exceptions import FileNotFoundSkillError

        raise FileNotFoundSkillError(path="", message="必须提供指标表路径")

    sandbox = resolve_sandbox_root(
        request.sandbox_root,
        fallback=Path.cwd(),
    )
    path = resolve_input_path(request.table_path, sandbox)
    raw = load_table(path)
    drift_msgs = expected_column_check(raw, request.expected_columns)
    long_df = normalize_long_table(
        raw,
        entity_col=request.entity_col,
        period_col=request.period_col,
        metric_col=request.metric_col,
        value_col=request.value_col,
    )
    meta, rules = load_rule_pack(request.rule_pack_id)
    enabled = enabled_rule_ids(rules)
    params = rule_params_map(rules)
    findings = run_all_detectors(
        long_df,
        enabled=enabled,
        params=params,
        column_drift_messages=drift_msgs,
    )
    summary = _build_summary(long_df)
    score = compute_score(findings)
    notes = [
        "异常项是带证据的归因假设，不是因果结论。",
        "JSON 保留原始语义文本；Markdown 已按展示边界转义。",
    ]
    # Build response without markdown first, then render.
    partial = DiagnoseResponse(
        score=score,
        findings=findings,
        summary=summary,
        disclaimer=DISCLAIMER,
        rule_pack=meta,
        report_markdown="",
        notes=notes,
    )
    md = render_markdown(partial)
    return partial.model_copy(update={"report_markdown": md})


def list_rules(rule_pack_id: str = "example_default") -> ListRulesResponse:
    """List rules in a pack."""
    meta, rules = load_rule_pack(rule_pack_id)
    return ListRulesResponse(
        rule_pack=meta,
        rules=rules_to_list_items(rules),
        disclaimer=DISCLAIMER,
    )


def dispatch(
    request: DiagnoseRequest,
) -> DiagnoseResponse | ListRulesResponse | ErrorResponse:
    """Dispatch action; convert domain errors to ErrorResponse."""
    try:
        if request.action == Action.list_rules:
            return list_rules(request.rule_pack_id)
        if request.action == Action.diagnose:
            return diagnose(request)
        raise UnsupportedActionError(action=str(request.action))
    except SkillError as exc:
        return ErrorResponse(
            error_code=exc.error_code,
            message=str(exc),
            disclaimer=DISCLAIMER,
        )
