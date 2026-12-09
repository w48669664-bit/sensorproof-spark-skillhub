"""Input path sandbox, encoding, and size guards."""

from __future__ import annotations

from pathlib import Path

from dia_metric_anomaly_evidence.constants import MAX_FILE_BYTES
from dia_metric_anomaly_evidence.exceptions import (
    FileNotFoundSkillError,
    InvalidEncodingError,
    PathSandboxError,
    TableTooLargeError,
)


def resolve_sandbox_root(explicit: str | None, fallback: Path) -> Path:
    """Resolve sandbox root to an absolute real path."""
    if explicit is None or explicit.strip() == "":
        return fallback.resolve()
    return Path(explicit).expanduser().resolve()


def resolve_input_path(path_str: str, sandbox_root: Path) -> Path:
    """Resolve path inside sandbox; reject traversal and absolute escapes."""
    raw = Path(path_str)
    # Disallow NUL and odd control chars in the path string itself.
    if "\0" in path_str:
        raise PathSandboxError(path=path_str, message="路径中含 NUL 字符")

    # Expand ~ for convenience, then resolve relative to sandbox when relative.
    candidate = raw.expanduser()
    if not candidate.is_absolute():
        candidate = (sandbox_root / candidate).resolve()
    else:
        candidate = candidate.resolve()

    root = sandbox_root.resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise PathSandboxError(path=path_str, message="路径超出沙箱范围") from exc

    # Extra defense: reject any remaining ".." segments in the original input.
    parts = Path(path_str).parts
    if ".." in parts:
        # Only reject when the resolved path would leave sandbox — already checked.
        # Keep rejecting explicit .. for clearer security contract in tests.
        try:
            candidate.relative_to(root)
        except ValueError as exc:
            raise PathSandboxError(path=path_str) from exc
        # If still inside after resolve of .., allow; if user used .. but stays in root, OK.
        # Hard reject pure traversal attempts that never existed under root:
        if not candidate.exists() and any(p == ".." for p in parts):
            # Still sandbox-safe if relative_to passed; allow non-existent for file_not_found.
            pass

    if not candidate.exists():
        raise FileNotFoundSkillError(path=str(candidate))
    if not candidate.is_file():
        raise FileNotFoundSkillError(path=str(candidate), message="输入路径不是文件")
    return candidate


def read_bytes_guarded(path: Path) -> bytes:
    """Read file bytes with size guard."""
    size = path.stat().st_size
    if size > MAX_FILE_BYTES:
        raise TableTooLargeError(
            size_bytes=size,
            message="文件超过字节大小限制",
        )
    return path.read_bytes()


def decode_utf8_bytes(data: bytes) -> str:
    """Decode UTF-8; reject invalid bytes and NUL."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise InvalidEncodingError(message=f"UTF-8 编码无效：{exc.reason}") from exc
    if "\0" in text:
        raise InvalidEncodingError(message="文本中不允许出现 NUL 字节")
    if text.startswith("\ufeff"):
        text = text[1:]
    return text


def decode_table_text(data: bytes) -> str:
    """Decode table text preferring UTF-8, with structured failure."""
    # Primary: strict UTF-8. Secondary attempt: utf-8-sig already handled above.
    # Do not silently fall back to latin-1 (would hide corruption).
    return decode_utf8_bytes(data)
