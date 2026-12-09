"""Typed domain exceptions for the metric anomaly skill."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SkillError(Exception):
    """Base domain error with stable error_code."""

    message: str
    error_code: str

    def __str__(self) -> str:
        return f"{self.error_code}: {self.message}"


@dataclass(frozen=True, slots=True)
class EmptyTableError(SkillError):
    """Raised when table has no data rows."""

    message: str = "指标表为空"
    error_code: str = "empty_table"


@dataclass(frozen=True, slots=True)
class TableTooLargeError(SkillError):
    """Raised when rows/cols/bytes exceed guardrails."""

    rows: int = 0
    cols: int = 0
    size_bytes: int = 0
    message: str = "指标表超过大小限制"
    error_code: str = "table_too_large"

    def __str__(self) -> str:
        return (
            f"{self.error_code}: {self.message} "
            f"(rows={self.rows}, cols={self.cols}, bytes={self.size_bytes})"
        )


@dataclass(frozen=True, slots=True)
class InvalidEncodingError(SkillError):
    """Raised for invalid UTF-8 or NUL bytes."""

    message: str = "编码无效或内容不是文本"
    error_code: str = "invalid_encoding"


@dataclass(frozen=True, slots=True)
class PathSandboxError(SkillError):
    """Raised when path escapes the allowed root."""

    path: str = ""
    message: str = "路径超出沙箱范围"
    error_code: str = "path_sandbox_violation"

    def __str__(self) -> str:
        return f"{self.error_code}: {self.message} ({self.path})"


@dataclass(frozen=True, slots=True)
class FileNotFoundSkillError(SkillError):
    """Raised when input file is missing."""

    path: str = ""
    message: str = "找不到输入文件"
    error_code: str = "file_not_found"

    def __str__(self) -> str:
        return f"{self.error_code}: {self.message} ({self.path})"


@dataclass(frozen=True, slots=True)
class UnsupportedFormatError(SkillError):
    """Raised for unsupported table file formats."""

    format_name: str = ""
    message: str = "不支持的表格格式"
    error_code: str = "unsupported_format"

    def __str__(self) -> str:
        return f"{self.error_code}: {self.message} ({self.format_name})"


@dataclass(frozen=True, slots=True)
class SchemaValidationError(SkillError):
    """Raised when required columns are missing or invalid."""

    detail: str = ""
    message: str = "表格结构校验失败"
    error_code: str = "schema_validation_failed"

    def __str__(self) -> str:
        return f"{self.error_code}: {self.message} ({self.detail})"


@dataclass(frozen=True, slots=True)
class RulePackNotFoundError(SkillError):
    """Raised when rule pack file is missing."""

    pack_id: str = ""
    message: str = "找不到规则包"
    error_code: str = "rule_pack_not_found"

    def __str__(self) -> str:
        return f"{self.error_code}: {self.message} ({self.pack_id})"


@dataclass(frozen=True, slots=True)
class RulePackInvalidError(SkillError):
    """Raised when rule pack fails schema validation."""

    pack_id: str = ""
    message: str = "规则包无效"
    error_code: str = "rule_pack_invalid"

    def __str__(self) -> str:
        return f"{self.error_code}: {self.message} ({self.pack_id})"


@dataclass(frozen=True, slots=True)
class UnsupportedActionError(SkillError):
    """Raised when action is not supported."""

    action: str = ""
    message: str = "不支持的操作"
    error_code: str = "unsupported_action"

    def __str__(self) -> str:
        return f"{self.error_code}: {self.message} ({self.action})"
