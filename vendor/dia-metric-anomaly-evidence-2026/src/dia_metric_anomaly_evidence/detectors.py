"""Deterministic anomaly detectors with evidence payloads."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Iterable
from typing import Any, cast

import numpy as np
import pandas as pd

from dia_metric_anomaly_evidence.constants import (
    DEFAULT_IQR_K,
    DEFAULT_MOM_RATIO_THRESHOLD,
    DEFAULT_ROLLING_WINDOW,
    DEFAULT_ZSCORE_THRESHOLD,
    FLOAT_ROUND_DIGITS,
)
from dia_metric_anomaly_evidence.schemas import (
    AttributionHypothesis,
    EvidenceSpan,
    EvidenceStats,
    EvidenceWindow,
    Finding,
    Severity,
)

Row = dict[str, Any]
TimedRow = tuple[pd.Timestamp, Row]


def _r(value: float | None) -> float | None:
    if value is None:
        return None
    if isinstance(value, (float, int, np.floating, np.integer)):
        fv = float(value)
        if math.isnan(fv) or math.isinf(fv):
            return None
        return round(fv, FLOAT_ROUND_DIGITS)
    return None


def _rule_enabled(enabled: set[str], rule_id: str) -> bool:
    return rule_id in enabled


def _to_rows(df: pd.DataFrame) -> list[Row]:
    records = df.to_dict(orient="records")
    return [dict(r) for r in records]


def _group_key(row: Row) -> tuple[str, str]:
    return str(row["entity_id"]), str(row["metric"])


def _is_finite_value(value: Any) -> bool:
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


def _chronological_groups(df: pd.DataFrame) -> dict[tuple[str, str], list[TimedRow]]:
    """Group parseable rows and exclude ambiguous duplicate periods."""
    groups: dict[tuple[str, str], list[TimedRow]] = defaultdict(list)
    for row in _to_rows(df):
        parsed = pd.to_datetime(str(row["period"]), errors="coerce", utc=True)
        if bool(pd.isna(parsed)):
            continue
        groups[_group_key(row)].append((cast(pd.Timestamp, parsed), row))

    result: dict[tuple[str, str], list[TimedRow]] = {}
    for key, items in groups.items():
        counts = Counter(stamp for stamp, _ in items)
        result[key] = sorted(
            (item for item in items if counts[item[0]] == 1),
            key=lambda item: item[0],
        )
    return result


def detect_missing_values(df: pd.DataFrame, enabled: set[str]) -> list[Finding]:
    """Missing / non-numeric values in metric value column."""
    if not _rule_enabled(enabled, "DQ_MISSING_VALUE"):
        return []
    findings: list[Finding] = []
    for row in _to_rows(df):
        val = row.get("value")
        if not _is_finite_value(val):
            raw_value = row.get("_raw_value")
            raw_text = "null" if raw_value is None else str(raw_value)
            findings.append(
                Finding(
                    rule_id="DQ_MISSING_VALUE",
                    severity=Severity.error,
                    message="指标值缺失、不是数值或不是有限数值",
                    evidence_text=(
                        f"entity={row['entity_id']} period={row['period']} "
                        f"metric={row['metric']} value=null raw_value={raw_text}"
                    ),
                    suggestion="补全或更正源单元格后重新导出指标表。",
                    attribution_hypothesis=AttributionHypothesis.data_quality,
                    span=EvidenceSpan(
                        row_index=int(row["_row_index"]),
                        column="value",
                        entity_id=str(row["entity_id"]),
                        period=str(row["period"]),
                        metric=str(row["metric"]),
                    ),
                    stats=EvidenceStats(value=None, extra={"raw_value": raw_value}),
                )
            )
    return findings


def detect_invalid_periods(df: pd.DataFrame, enabled: set[str]) -> list[Finding]:
    """Report periods that cannot participate in time-series analysis."""
    if not _rule_enabled(enabled, "DQ_INVALID_PERIOD"):
        return []
    findings: list[Finding] = []
    for row in _to_rows(df):
        raw_period = str(row["period"])
        parsed = pd.to_datetime(raw_period, errors="coerce", utc=True)
        if not bool(pd.isna(parsed)):
            continue
        findings.append(
            Finding(
                rule_id="DQ_INVALID_PERIOD",
                severity=Severity.error,
                message="period 无法解析为日期时间",
                evidence_text=(
                    f"entity={row['entity_id']} period={raw_period} "
                    f"metric={row['metric']}"
                ),
                suggestion="更正 period 原始值；该行不会参与时序或统计异常计算。",
                attribution_hypothesis=AttributionHypothesis.data_quality,
                span=EvidenceSpan(
                    row_index=int(row["_row_index"]),
                    entity_id=str(row["entity_id"]),
                    period=raw_period,
                    metric=str(row["metric"]),
                    column="period",
                ),
                stats=EvidenceStats(extra={"raw_period": raw_period}),
            )
        )
    return findings


def detect_duplicate_keys(df: pd.DataFrame, enabled: set[str]) -> list[Finding]:
    """Duplicate (entity, period, metric) keys."""
    if not _rule_enabled(enabled, "DQ_DUPLICATE_KEY"):
        return []
    buckets: dict[tuple[str, str, str], list[int]] = defaultdict(list)
    for row in _to_rows(df):
        key = (str(row["entity_id"]), str(row["period"]), str(row["metric"]))
        buckets[key].append(int(row["_row_index"]))
    findings: list[Finding] = []
    for (entity, period, metric), idxs in sorted(buckets.items()):
        if len(idxs) < 2:
            continue
        findings.append(
            Finding(
                rule_id="DQ_DUPLICATE_KEY",
                severity=Severity.error,
                message="entity/period/metric 组合键重复",
                evidence_text=(
                    f"entity={entity} period={period} metric={metric} row_indexes={idxs}"
                ),
                suggestion="分析前先去除重复键或按明确口径聚合。",
                attribution_hypothesis=AttributionHypothesis.key_integrity,
                span=EvidenceSpan(
                    row_index=idxs[0],
                    entity_id=entity,
                    period=period,
                    metric=metric,
                ),
                stats=EvidenceStats(extra={"duplicate_count": len(idxs)}),
            )
        )
    return findings


def detect_time_gaps(df: pd.DataFrame, enabled: set[str]) -> list[Finding]:
    """Detect gaps in parsed date periods per entity+metric (when parseable)."""
    if not _rule_enabled(enabled, "TS_GAP"):
        return []
    findings: list[Finding] = []
    for (entity, metric), timed_rows in sorted(_chronological_groups(df).items()):
        unique = [
            stamp
            for stamp, row in timed_rows
            if _is_finite_value(row.get("value"))
        ]
        if len(unique) < 2:
            continue
        deltas = [(unique[i] - unique[i - 1]) for i in range(1, len(unique))]
        day_deltas = [d.total_seconds() / 86400.0 for d in deltas]
        median = float(np.median(np.array(day_deltas, dtype=float)))
        if median <= 0:
            continue
        expected = pd.Timedelta(days=median)
        for i in range(1, len(unique)):
            prev = unique[i - 1]
            cur = unique[i]
            gap = cur - prev
            if gap > expected * 1.5 + pd.Timedelta(hours=1):
                gap_days = round(gap.total_seconds() / 86400.0, FLOAT_ROUND_DIGITS)
                findings.append(
                    Finding(
                        rule_id="TS_GAP",
                        severity=Severity.warn,
                        message="检测到时间序列覆盖缺口",
                        evidence_text=(
                            f"entity={entity} metric={metric} "
                            f"gap_from={prev.date()} gap_to={cur.date()} "
                            f"expected_step_days={round(median, FLOAT_ROUND_DIGITS)}"
                        ),
                        suggestion="检查源数据缺失周期或日历筛选条件。",
                        attribution_hypothesis=AttributionHypothesis.coverage_gap,
                        span=EvidenceSpan(
                            entity_id=entity,
                            metric=metric,
                            period=str(prev.date()),
                        ),
                        window=EvidenceWindow(
                            start_period=str(prev.date()),
                            end_period=str(cur.date()),
                        ),
                        stats=EvidenceStats(
                            extra={
                                "expected_step_days": round(median, FLOAT_ROUND_DIGITS),
                                "gap_days": gap_days,
                            }
                        ),
                    )
                )
    return findings


def detect_zscore(
    df: pd.DataFrame,
    enabled: set[str],
    *,
    threshold: float = DEFAULT_ZSCORE_THRESHOLD,
) -> list[Finding]:
    """Per entity+metric z-score outliers (population std, ddof=0)."""
    if not _rule_enabled(enabled, "STAT_ZSCORE"):
        return []
    findings: list[Finding] = []
    groups = {
        key: [row for _, row in timed_rows if _is_finite_value(row.get("value"))]
        for key, timed_rows in _chronological_groups(df).items()
    }

    for (entity, metric), rows in sorted(groups.items()):
        values = [float(r["value"]) for r in rows]
        if len(values) < 3:
            continue
        mean = float(np.mean(np.array(values, dtype=float)))
        std = float(np.std(np.array(values, dtype=float), ddof=0))
        if std == 0.0 or math.isnan(std):
            continue
        for row in rows:
            v = float(row["value"])
            z = (v - mean) / std
            if abs(z) >= threshold:
                findings.append(
                    Finding(
                        rule_id="STAT_ZSCORE",
                        severity=Severity.warn,
                        message="指标值超过 z-score 阈值",
                        evidence_text=(
                            f"entity={entity} period={row['period']} metric={metric} "
                            f"value={_r(v)} zscore={_r(z)} threshold={_r(threshold)}"
                        ),
                        suggestion="复核该点对应的运营变化或数据录入。",
                        attribution_hypothesis=(
                            AttributionHypothesis.volume_spike
                            if z > 0
                            else AttributionHypothesis.volume_drop
                        ),
                        span=EvidenceSpan(
                            row_index=int(row["_row_index"]),
                            entity_id=entity,
                            period=str(row["period"]),
                            metric=metric,
                            column="value",
                        ),
                        stats=EvidenceStats(
                            value=_r(v),
                            baseline=_r(mean),
                            threshold=_r(threshold),
                            zscore=_r(z),
                        ),
                    )
                )
    return findings


def detect_iqr(
    df: pd.DataFrame,
    enabled: set[str],
    *,
    k: float = DEFAULT_IQR_K,
) -> list[Finding]:
    """IQR fence outliers per entity+metric."""
    if not _rule_enabled(enabled, "STAT_IQR"):
        return []
    findings: list[Finding] = []
    groups = {
        key: [row for _, row in timed_rows if _is_finite_value(row.get("value"))]
        for key, timed_rows in _chronological_groups(df).items()
    }

    for (entity, metric), rows in sorted(groups.items()):
        values = [float(r["value"]) for r in rows]
        if len(values) < 4:
            continue
        arr = np.array(values, dtype=float)
        q1 = float(np.quantile(arr, 0.25))
        q3 = float(np.quantile(arr, 0.75))
        iqr = q3 - q1
        if iqr == 0.0:
            continue
        low = q1 - k * iqr
        high = q3 + k * iqr
        for row in rows:
            v = float(row["value"])
            if v < low or v > high:
                findings.append(
                    Finding(
                        rule_id="STAT_IQR",
                        severity=Severity.warn,
                        message="指标值超出 IQR 围栏",
                        evidence_text=(
                            f"entity={entity} period={row['period']} metric={metric} "
                            f"value={_r(v)} iqr_low={_r(low)} iqr_high={_r(high)}"
                        ),
                        suggestion=(
                            "检查该点是真实异常，还是由计量单位错误造成。"
                        ),
                        attribution_hypothesis=(
                            AttributionHypothesis.volume_spike
                            if v > high
                            else AttributionHypothesis.volume_drop
                        ),
                        span=EvidenceSpan(
                            row_index=int(row["_row_index"]),
                            entity_id=entity,
                            period=str(row["period"]),
                            metric=metric,
                            column="value",
                        ),
                        stats=EvidenceStats(
                            value=_r(v),
                            iqr_low=_r(low),
                            iqr_high=_r(high),
                            threshold=_r(k),
                        ),
                    )
                )
    return findings


def detect_mom_spike(
    df: pd.DataFrame,
    enabled: set[str],
    *,
    ratio_threshold: float = DEFAULT_MOM_RATIO_THRESHOLD,
) -> list[Finding]:
    """Period-over-period absolute relative change spike."""
    if not _rule_enabled(enabled, "STAT_MOM_SPIKE"):
        return []
    findings: list[Finding] = []
    for (entity, metric), timed_rows in sorted(_chronological_groups(df).items()):
        rows_sorted = [
            row
            for _, row in timed_rows
            if _is_finite_value(row.get("value"))
        ]
        prev_v: float | None = None
        prev_p: str | None = None
        for row in rows_sorted:
            v = float(row["value"])
            p = str(row["period"])
            if prev_v is not None and prev_v != 0.0:
                ratio = abs(v - prev_v) / abs(prev_v)
                if ratio >= ratio_threshold:
                    findings.append(
                        Finding(
                            rule_id="STAT_MOM_SPIKE",
                            severity=Severity.warn,
                            message="环比变化超过阈值",
                            evidence_text=(
                                f"entity={entity} metric={metric} "
                                f"from_period={prev_p} to_period={p} "
                                f"from_value={_r(prev_v)} to_value={_r(v)} "
                                f"abs_ratio={_r(ratio)} threshold={_r(ratio_threshold)}"
                            ),
                            suggestion=(
                                "与运营日历事件交叉核验；该结果仅是假设，不是因果证据。"
                            ),
                            attribution_hypothesis=(
                                AttributionHypothesis.volume_spike
                                if v > prev_v
                                else AttributionHypothesis.volume_drop
                            ),
                            span=EvidenceSpan(
                                row_index=int(row["_row_index"]),
                                entity_id=entity,
                                period=p,
                                metric=metric,
                                column="value",
                            ),
                            window=EvidenceWindow(
                                start_period=prev_p,
                                end_period=p,
                                baseline_periods=[prev_p] if prev_p else [],
                            ),
                            stats=EvidenceStats(
                                value=_r(v),
                                baseline=_r(prev_v),
                                ratio=_r(ratio),
                                threshold=_r(ratio_threshold),
                            ),
                        )
                    )
            prev_v = v
            prev_p = p
    return findings


def detect_rolling_mutation(
    df: pd.DataFrame,
    enabled: set[str],
    *,
    window: int = DEFAULT_ROLLING_WINDOW,
    z_threshold: float = DEFAULT_ZSCORE_THRESHOLD,
) -> list[Finding]:
    """Rolling mean/std z-score mutation within entity+metric series."""
    if not _rule_enabled(enabled, "STAT_ROLLING_MUTATION"):
        return []
    if window < 2:
        return []
    findings: list[Finding] = []
    for (entity, metric), timed_rows in sorted(_chronological_groups(df).items()):
        rows_sorted = [
            row
            for _, row in timed_rows
            if _is_finite_value(row.get("value"))
        ]
        if len(rows_sorted) < window + 1:
            continue
        values = [float(r["value"]) for r in rows_sorted]
        periods = [str(r["period"]) for r in rows_sorted]
        row_indexes = [int(r["_row_index"]) for r in rows_sorted]
        for i in range(window, len(values)):
            hist = values[i - window : i]
            mean = float(np.mean(np.array(hist, dtype=float)))
            std = float(np.std(np.array(hist, dtype=float), ddof=0))
            if std == 0.0:
                continue
            z = (values[i] - mean) / std
            if abs(z) >= z_threshold:
                findings.append(
                    Finding(
                        rule_id="STAT_ROLLING_MUTATION",
                        severity=Severity.warn,
                        message="滚动窗口突变超过 z-score 阈值",
                        evidence_text=(
                            f"entity={entity} metric={metric} period={periods[i]} "
                            f"value={_r(values[i])} rolling_mean={_r(mean)} "
                            f"zscore={_r(z)} window={window}"
                        ),
                        suggestion=(
                            "复核近期趋势断点；结合窗口证据把它视为待验证假设。"
                        ),
                        attribution_hypothesis=(
                            AttributionHypothesis.volume_spike
                            if z > 0
                            else AttributionHypothesis.volume_drop
                        ),
                        span=EvidenceSpan(
                            row_index=row_indexes[i],
                            entity_id=entity,
                            period=periods[i],
                            metric=metric,
                            column="value",
                        ),
                        window=EvidenceWindow(
                            start_period=periods[i - window],
                            end_period=periods[i],
                            window_size=window,
                            baseline_periods=periods[i - window : i],
                        ),
                        stats=EvidenceStats(
                            value=_r(values[i]),
                            baseline=_r(mean),
                            zscore=_r(z),
                            threshold=_r(z_threshold),
                        ),
                    )
                )
    return findings


def detect_schema_type_drift(df: pd.DataFrame, enabled: set[str]) -> list[Finding]:
    """Flag mixed non-coercible value cells via null ratio signal."""
    if not _rule_enabled(enabled, "SCHEMA_TYPE_DRIFT"):
        return []
    findings: list[Finding] = []
    null_count = 0
    total = 0
    for row in _to_rows(df):
        total += 1
        val = row.get("value")
        if not _is_finite_value(val):
            null_count += 1
    if null_count > 0 and null_count < total:
        findings.append(
            Finding(
                rule_id="SCHEMA_TYPE_DRIFT",
                severity=Severity.warn,
                message="value 列混有有效数值与无效数值",
                evidence_text=f"null_or_non_numeric={null_count} total_rows={total}",
                suggestion="诊断前在上游 ETL 统一单位和数据类型。",
                attribution_hypothesis=AttributionHypothesis.schema_drift,
                span=EvidenceSpan(column="value"),
                stats=EvidenceStats(extra={"null_or_non_numeric": null_count, "total_rows": total}),
            )
        )
    return findings


def detect_column_drift(
    drift_messages: Iterable[str],
    enabled: set[str],
) -> list[Finding]:
    """Expected column set drift findings."""
    if not _rule_enabled(enabled, "SCHEMA_COLUMN_DRIFT"):
        return []
    findings: list[Finding] = []
    for msg in drift_messages:
        findings.append(
            Finding(
                rule_id="SCHEMA_COLUMN_DRIFT",
                severity=Severity.error,
                message="实际列集合与预期结构不同",
                evidence_text=msg,
                suggestion="按已声明的列契约调整导出结构。",
                attribution_hypothesis=AttributionHypothesis.schema_drift,
                span=EvidenceSpan(column="*"),
            )
        )
    return findings


def run_all_detectors(
    df: pd.DataFrame,
    *,
    enabled: set[str],
    params: dict[str, dict[str, float | int | str | bool]],
    column_drift_messages: list[str],
) -> list[Finding]:
    """Run enabled detectors in stable order and return findings."""
    z_thr = float(params.get("STAT_ZSCORE", {}).get("threshold", DEFAULT_ZSCORE_THRESHOLD))
    iqr_k = float(params.get("STAT_IQR", {}).get("k", DEFAULT_IQR_K))
    mom_thr = float(
        params.get("STAT_MOM_SPIKE", {}).get("ratio_threshold", DEFAULT_MOM_RATIO_THRESHOLD)
    )
    roll_w = int(params.get("STAT_ROLLING_MUTATION", {}).get("window", DEFAULT_ROLLING_WINDOW))
    roll_z = float(
        params.get("STAT_ROLLING_MUTATION", {}).get("z_threshold", DEFAULT_ZSCORE_THRESHOLD)
    )

    findings: list[Finding] = []
    findings.extend(detect_column_drift(column_drift_messages, enabled))
    findings.extend(detect_missing_values(df, enabled))
    findings.extend(detect_invalid_periods(df, enabled))
    findings.extend(detect_duplicate_keys(df, enabled))
    findings.extend(detect_schema_type_drift(df, enabled))
    findings.extend(detect_time_gaps(df, enabled))
    findings.extend(detect_zscore(df, enabled, threshold=z_thr))
    findings.extend(detect_iqr(df, enabled, k=iqr_k))
    findings.extend(detect_mom_spike(df, enabled, ratio_threshold=mom_thr))
    findings.extend(detect_rolling_mutation(df, enabled, window=roll_w, z_threshold=roll_z))
    return findings
