"""Table ingest: CSV primary, optional XLSX, schema/shape guards."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any

import pandas as pd
import pandera.pandas as pa
from pandera.errors import SchemaError, SchemaErrors

from dia_metric_anomaly_evidence.constants import (
    MAX_COLS,
    MAX_ROWS,
    MAX_XLSX_ARCHIVE_MEMBERS,
    MAX_XLSX_UNCOMPRESSED_BYTES,
)
from dia_metric_anomaly_evidence.exceptions import (
    EmptyTableError,
    SchemaValidationError,
    TableTooLargeError,
    UnsupportedFormatError,
)
from dia_metric_anomaly_evidence.safety import decode_table_text, read_bytes_guarded

REQUIRED_LONG_COLS = ("entity_id", "period", "metric", "value")

LONG_TABLE_SCHEMA = pa.DataFrameSchema(
    {
        "entity_id": pa.Column(str, nullable=False),
        "period": pa.Column(str, nullable=False),
        "metric": pa.Column(str, nullable=False),
        "value": pa.Column(float, nullable=True),
        "_row_index": pa.Column(int, nullable=False),
    },
    strict=True,
    coerce=True,
)


def detect_format(path: Path) -> str:
    """Detect table format from suffix."""
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return "csv"
    if suffix in {".xlsx", ".xlsm"}:
        return "xlsx"
    raise UnsupportedFormatError(format_name=suffix or "(none)")


def _guard_shape(df: pd.DataFrame) -> None:
    rows, cols = int(df.shape[0]), int(df.shape[1])
    if rows == 0:
        raise EmptyTableError()
    if rows > MAX_ROWS or cols > MAX_COLS:
        raise TableTooLargeError(rows=rows, cols=cols, message="指标表超过行列限制")


def load_csv_bytes(data: bytes) -> pd.DataFrame:
    """Load CSV from bytes with UTF-8 decode and structured errors."""
    text = decode_table_text(data)
    if text.strip() == "":
        raise EmptyTableError(message="CSV 内容为空")
    try:
        df = pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False)
    except pd.errors.EmptyDataError as exc:
        raise EmptyTableError(message="CSV 没有列") from exc
    except Exception as exc:
        raise SchemaValidationError(detail=f"CSV 解析失败：{exc}") from exc
    _guard_shape(df)
    return df


def load_xlsx_bytes(data: bytes) -> pd.DataFrame:
    """Load first sheet of XLSX from bytes (optional path; not mainline dependency crash)."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            members = archive.infolist()
    except zipfile.BadZipFile as exc:
        raise SchemaValidationError(detail="XLSX 不是有效的 ZIP 容器") from exc
    uncompressed_size = sum(member.file_size for member in members)
    if (
        len(members) > MAX_XLSX_ARCHIVE_MEMBERS
        or uncompressed_size > MAX_XLSX_UNCOMPRESSED_BYTES
    ):
        raise TableTooLargeError(
            size_bytes=uncompressed_size,
            message="XLSX 解压后大小或成员数超过限制",
        )

    engine_kwargs: dict[str, Any] = {"data_only": False}
    read_excel: Any = pd.read_excel
    try:
        df: pd.DataFrame = read_excel(
            io.BytesIO(data),
            engine="openpyxl",
            engine_kwargs=engine_kwargs,
        )
    except ImportError as exc:
        raise UnsupportedFormatError(
            format_name="xlsx",
            message="缺少 XLSX 支持所需的 openpyxl",
        ) from exc
    except Exception as exc:
        raise SchemaValidationError(detail=f"XLSX 解析失败：{exc}") from exc
    _guard_shape(df)
    return df


def load_table(path: Path) -> pd.DataFrame:
    """Load table from path (csv primary, xlsx optional)."""
    fmt = detect_format(path)
    data = read_bytes_guarded(path)
    if fmt == "csv":
        return load_csv_bytes(data)
    if fmt == "xlsx":
        return load_xlsx_bytes(data)
    raise UnsupportedFormatError(format_name=fmt)


def normalize_long_table(
    df: pd.DataFrame,
    *,
    entity_col: str,
    period_col: str,
    metric_col: str,
    value_col: str,
) -> pd.DataFrame:
    """Rename configured columns to canonical long format and coerce types."""
    missing = [
        name
        for name, col in [
            ("entity_id", entity_col),
            ("period", period_col),
            ("metric", metric_col),
            ("value", value_col),
        ]
        if col not in df.columns
    ]
    if missing:
        raise SchemaValidationError(
            detail=f"缺少必需列：{', '.join(missing)}",
        )

    for canonical_name, source_name in (
        ("entity_id", entity_col),
        ("period", period_col),
        ("metric", metric_col),
    ):
        source = df[source_name]
        blank = source.isna() | source.astype(str).str.strip().eq("")
        if bool(blank.any()):
            row_indexes = [
                row_index
                for row_index, is_blank in enumerate(blank.tolist())
                if bool(is_blank)
            ]
            raise SchemaValidationError(
                detail=f"{canonical_name} 在数据行索引 {row_indexes} 处为空",
            )

    raw_values = [None if pd.isna(value) else str(value) for value in df[value_col].tolist()]
    out = pd.DataFrame(
        {
            "entity_id": df[entity_col].astype(str),
            "period": df[period_col].astype(str),
            "metric": df[metric_col].astype(str),
            "value": pd.to_numeric(df[value_col], errors="coerce"),
        }
    )
    # Preserve original row index for evidence spans.
    out["_row_index"] = list(range(len(out)))
    try:
        validated = LONG_TABLE_SCHEMA.validate(out, lazy=True)
    except (SchemaError, SchemaErrors) as exc:
        raise SchemaValidationError(detail=f"pandera 结构校验失败：{exc}") from exc
    validated["_raw_value"] = pd.Series(raw_values, dtype=object)
    return validated


def expected_column_check(
    df: pd.DataFrame,
    expected: list[str] | None,
) -> list[str]:
    """Return drift messages for expected vs actual columns (non-fatal list)."""
    if not expected:
        return []
    actual = list(df.columns.astype(str))
    missing = [c for c in expected if c not in actual]
    extra = [c for c in actual if c not in expected]
    messages: list[str] = []
    if missing:
        messages.append(f"缺少预期列：{', '.join(missing)}")
    if extra:
        messages.append(f"存在非预期列：{', '.join(extra)}")
    return messages
