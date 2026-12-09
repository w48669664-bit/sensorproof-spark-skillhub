#!/usr/bin/env python3
"""Package tree and ZIP self-check for DIA skill submission hygiene."""

from __future__ import annotations

import argparse
import re
import stat
import sys
import tomllib
import zipfile
from pathlib import Path

SKILL_NAME = "dia-metric-anomaly-evidence"
ALLOWED_SUFFIXES = {
    "",
    ".md",
    ".txt",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".py",
    ".sh",
    ".csv",
}
MAX_ZIP_BYTES = 100 * 1024 * 1024
MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_FILES = 500
SECRET_PATTERNS = [
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(
        r"(?i)(api_key|access_key|secret|password|token)\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{12,}"
    ),
]
PLACEHOLDER_WORDS = (
    "your",
    "example",
    "sample",
    "placeholder",
    "changeme",
    "replace",
    "dummy",
    "mock",
    "test",
    "fake",
    "todo",
    "xxx",
    "redacted",
)
REQUIRED_RELATIVE = [
    "SKILL.md",
    "README.md",
    "THIRD_PARTY_NOTICES.md",
    "pyproject.toml",
    "rules/example_default.yaml",
    "rules/pack_schema.json",
    "scripts/validate_cli.py",
    "scripts/self_check.py",
    "scripts/build_skill_zip.py",
    "src/dia_metric_anomaly_evidence/__init__.py",
    "references/disclaimer.md",
    "templates/findings_report.md",
]


def parse_frontmatter(path: Path) -> dict[str, str]:
    """Parse simple YAML frontmatter from SKILL.md."""
    text = path.read_text(encoding="utf-8")
    match = re.match(r"^---\n(.*?)\n---\n", text, flags=re.DOTALL)
    if match is None:
        return {}
    data: dict[str, str] = {}
    parent = ""
    for line in match.group(1).splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip().strip("\"'")
        if line[:1].isspace() and parent:
            data[f"{parent}.{key}"] = value
        else:
            data[key] = value
            parent = key if value == "" else ""
    return data


def check_name_slug(name: str) -> list[str]:
    """Validate slug rules."""
    errors: list[str] = []
    reserved = {
        "admin",
        "api",
        "dashboard",
        "search",
        "auth",
        "me",
        "global",
        "system",
        "static",
        "assets",
        "health",
    }
    if not (2 <= len(name) <= 64):
        errors.append(f"name length invalid: {name}")
    if name != name.lower():
        errors.append("name must be lowercase")
    if name.startswith("-") or name.endswith("-"):
        errors.append("name cannot start/end with -")
    if "--" in name:
        errors.append("name cannot contain --")
    if not re.fullmatch(r"[a-z0-9-]+", name):
        errors.append("name has invalid characters")
    if name in reserved:
        errors.append(f"name is reserved: {name}")
    return errors


def _is_placeholder(text: str) -> bool:
    lower = text.lower()
    return any(word in lower for word in PLACEHOLDER_WORDS)


def _scan_secrets(text: str, rel: str) -> list[str]:
    errors: list[str] = []
    for pattern in SECRET_PATTERNS:
        for match in pattern.finditer(text):
            snippet = match.group(0)
            window = text[max(0, match.start() - 20) : match.end() + 20]
            if _is_placeholder(snippet) or _is_placeholder(window):
                continue
            errors.append(f"possible secret in {rel}: {snippet[:24]}...")
    return errors


def check_tree(root: Path) -> list[str]:
    """Check source package tree hygiene and required files."""
    errors: list[str] = []
    skill_md = root / "SKILL.md"
    if not skill_md.is_file():
        return ["missing SKILL.md"]
    fm = parse_frontmatter(skill_md)
    name = fm.get("name", "")
    if name != SKILL_NAME:
        errors.append(f"frontmatter name mismatch: {name}")
    errors.extend(check_name_slug(name or "x"))
    desc = fm.get("description", "")
    if len(desc) < 20:
        errors.append("description too short")
    if not fm.get("version"):
        errors.append("version missing")
    try:
        project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
        project_version = str(project["project"]["version"])
    except (KeyError, OSError, tomllib.TOMLDecodeError) as exc:
        errors.append(f"invalid pyproject version: {exc}")
    else:
        if fm.get("version") != project_version:
            errors.append("SKILL.md version does not match pyproject.toml")
    for rel in REQUIRED_RELATIVE:
        if not (root / rel).exists():
            errors.append(f"missing required path: {rel}")
    hard_ban_dir_names = {
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "__MACOSX",
        ".git",
    }
    hard_ban_file_names = {".DS_Store"}
    for path in root.rglob("*"):
        rel = path.relative_to(root).as_posix()
        parts = Path(rel).parts
        parts_set = set(parts)
        if parts_set & hard_ban_dir_names:
            errors.append(f"banned path present: {rel}")
            continue
        if path.name in hard_ban_file_names or path.name.startswith("._"):
            errors.append(f"banned path present: {rel}")
            continue
        if path.is_dir():
            continue
        if any(part.endswith(".egg-info") for part in parts):
            errors.append(f"banned path present: {rel}")
            continue
        suffix = path.suffix.lower()
        if suffix not in ALLOWED_SUFFIXES:
            errors.append(f"disallowed suffix: {rel}")
        if path.stat().st_size > MAX_FILE_BYTES:
            errors.append(f"file too large: {rel}")
        if suffix in {".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".py", ".sh", ".csv"}:
            try:
                data = path.read_bytes()
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                errors.append(f"non UTF-8 text: {rel}")
                continue
            if b"\0" in data:
                errors.append(f"NUL in text file: {rel}")
            errors.extend(_scan_secrets(text, rel))
    return errors


def check_zip(zip_path: Path) -> list[str]:
    """Check method-B ZIP structure, limits, and exclusions."""
    errors: list[str] = []
    if not zip_path.is_file():
        return [f"zip missing: {zip_path}"]
    size = zip_path.stat().st_size
    if size > MAX_ZIP_BYTES:
        errors.append(f"zip too large: {size}")
    with zipfile.ZipFile(zip_path) as zf:
        corrupt = zf.testzip()
        if corrupt is not None:
            errors.append(f"corrupt zip member: {corrupt}")
        names = zf.namelist()
        if len(names) > MAX_FILES:
            errors.append(f"too many zip members: {len(names)}")
        if not names:
            return ["zip empty"]
        banned_fragments = (
            ".venv",
            "venv/",
            "__pycache__",
            ".pytest_cache",
            ".git/",
            ".DS_Store",
            "__MACOSX",
            "node_modules",
            ".egg-info",
        )
        for info in zf.infolist():
            name = info.filename
            normalized = name.replace("\\", "/")
            if normalized.startswith("/"):
                errors.append(f"absolute zip member: {name}")
            if stat.S_ISLNK((info.external_attr >> 16) & 0xFFFF):
                errors.append(f"symlink zip member: {name}")
            if name.endswith(".zip"):
                errors.append(f"nested zip: {name}")
            for frag in banned_fragments:
                if frag in name:
                    errors.append(f"banned zip member: {name}")
                    break
            if ".." in Path(normalized).parts:
                errors.append(f"path traversal in zip member: {name}")
        required_in_zip = REQUIRED_RELATIVE
        for req in required_in_zip:
            if req not in names and not any(n == req or n.rstrip("/") == req for n in names):
                errors.append(f"missing zip member: {req}")
    return errors


def main(argv: list[str] | None = None) -> int:
    """CLI entry."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=str, default=".")
    parser.add_argument("--zip", type=str, default=None)
    ns = parser.parse_args(argv)
    root = Path(str(ns.root)).resolve()
    errors = check_tree(root)
    if ns.zip:
        errors.extend(check_zip(Path(str(ns.zip)).resolve()))
    if errors:
        for e in errors:
            print(f"ERROR: {e}", file=sys.stderr)
        print(f"self_check FAILED ({len(errors)} issues)", file=sys.stderr)
        return 1
    print("self_check OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
