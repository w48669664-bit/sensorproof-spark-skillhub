#!/usr/bin/env python3
"""Build official method-B Skill ZIP from package source tree."""

from __future__ import annotations

import argparse
import fnmatch
import zipfile
from pathlib import Path

DEFAULT_NAME = "dia-metric-anomaly-evidence"
ZIP_TIMESTAMP = (1980, 1, 1, 0, 0, 0)
REGULAR_FILE_MODE = 0o100644
EXCLUDE_PATTERNS = [
    ".git/**",
    "**/.git/**",
    ".venv/**",
    "**/venv/**",
    "**/__pycache__/**",
    "**/*.pyc",
    "**/*.pyo",
    "**/.DS_Store",
    "**/__MACOSX/**",
    "**/._*",
    "**/*.zip",
    "**/*.tar",
    "**/*.gz",
    "**/*.7z",
    "**/*.rar",
    "**/.env",
    "**/*secret*",
    "**/*credentials*",
    "tests/**",
    "**/tests/**",
    "**/.pytest_cache/**",
    "**/.mypy_cache/**",
    "**/.ruff_cache/**",
    "**/node_modules/**",
    "**/*.egg-info/**",
    "**/uv.lock",
]


def should_exclude(rel_path: str) -> bool:
    """Return True if relative path matches exclusion patterns."""
    normalized = rel_path.replace("\\", "/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    name = Path(normalized).name
    parts = Path(normalized).parts
    if name == ".DS_Store" or name.startswith("._"):
        return True
    banned_dir_names = {
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "__MACOSX",
        "node_modules",
        ".egg-info",
        "tests",
    }
    if any(part in banned_dir_names or part.endswith(".egg-info") for part in parts):
        return True
    for pattern in EXCLUDE_PATTERNS:
        if fnmatch.fnmatch(normalized, pattern) or fnmatch.fnmatch(name, pattern):
            return True
        if pattern.endswith("/**"):
            prefix = pattern[:-3]
            if prefix.startswith("**/"):
                bare = prefix[3:]
                if bare in parts or normalized == bare or normalized.startswith(bare + "/"):
                    return True
            elif normalized == prefix or normalized.startswith(prefix + "/"):
                return True
    return False


def iter_files(source: Path) -> list[Path]:
    """Iterate includable files under source."""
    files: list[Path] = []
    for path in sorted(source.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(source).as_posix()
        if should_exclude(rel):
            continue
        files.append(path)
    return files


def build_zip(
    source: Path,
    output: Path,
    name: str = DEFAULT_NAME,
) -> Path:
    """Build Skill ZIP with public overview files at the archive root."""
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in iter_files(source):
            rel = path.relative_to(source).as_posix()
            info = zipfile.ZipInfo(rel, date_time=ZIP_TIMESTAMP)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = REGULAR_FILE_MODE << 16
            zf.writestr(info, path.read_bytes())
    return output


def main(argv: list[str] | None = None) -> int:
    """CLI entry for ZIP builder."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=str, required=True)
    parser.add_argument("--output", type=str, required=True)
    parser.add_argument("--name", type=str, default=DEFAULT_NAME)
    ns = parser.parse_args(argv)
    source = Path(str(ns.source)).resolve()
    output = Path(str(ns.output)).resolve()
    name = str(ns.name)
    build_zip(source, output, name=name)
    print(f"wrote {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
