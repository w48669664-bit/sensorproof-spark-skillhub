"""Shared constants for the DIA metric anomaly evidence skill."""

from __future__ import annotations

from typing import Final

__all__ = [
    "SKILL_NAME",
    "SKILL_VERSION",
    "DEFAULT_RULE_PACK_ID",
    "DISCLAIMER",
    "MAX_FILE_BYTES",
    "MAX_ROWS",
    "MAX_COLS",
    "MAX_XLSX_UNCOMPRESSED_BYTES",
    "MAX_XLSX_ARCHIVE_MEMBERS",
    "DEFAULT_ZSCORE_THRESHOLD",
    "DEFAULT_IQR_K",
    "DEFAULT_MOM_RATIO_THRESHOLD",
    "DEFAULT_ROLLING_WINDOW",
    "FLOAT_ROUND_DIGITS",
]

SKILL_NAME: Final[str] = "dia-metric-anomaly-evidence"
SKILL_VERSION: Final[str] = "2.0.1"
DEFAULT_RULE_PACK_ID: Final[str] = "example_default"
DISCLAIMER: Final[str] = (
    "本结果基于可替换示例规则包（authority=example_only）与确定性统计规则，"
    "仅供指标运维预检演练；输出为归因假设与证据，不构成因果认定或业务审计结论。"
)
MAX_FILE_BYTES: Final[int] = 20 * 1024 * 1024
MAX_ROWS: Final[int] = 200_000
MAX_COLS: Final[int] = 256
MAX_XLSX_UNCOMPRESSED_BYTES: Final[int] = 100 * 1024 * 1024
MAX_XLSX_ARCHIVE_MEMBERS: Final[int] = 10_000
DEFAULT_ZSCORE_THRESHOLD: Final[float] = 3.0
DEFAULT_IQR_K: Final[float] = 1.5
DEFAULT_MOM_RATIO_THRESHOLD: Final[float] = 0.5
DEFAULT_ROLLING_WINDOW: Final[int] = 3
FLOAT_ROUND_DIGITS: Final[int] = 6
