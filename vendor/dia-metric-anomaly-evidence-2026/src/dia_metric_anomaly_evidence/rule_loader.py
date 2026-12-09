"""Load and validate example rule packs (YAML + lightweight schema)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from dia_metric_anomaly_evidence.exceptions import RulePackInvalidError, RulePackNotFoundError
from dia_metric_anomaly_evidence.schemas import RuleListItem, RulePackMeta, Severity

# Single safe basename only: letter, then alnum/underscore (matches example_default).
_RULE_PACK_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


class RuleDefinition(BaseModel):
    """Single detector rule definition from pack YAML."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rule_id: str = Field(min_length=1)
    severity: Severity
    description: str = Field(min_length=1)
    enabled: bool = True
    params: dict[str, float | int | str | bool] = Field(default_factory=dict)


class RulePackDocument(BaseModel):
    """Full rule pack document."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    version: str
    authority: str
    title: str
    source_note: str
    rules: list[RuleDefinition]


def default_rules_dir() -> Path:
    """Package rules directory."""
    return Path(__file__).resolve().parents[2] / "rules"


def validate_rule_pack_id(pack_id: str) -> str:
    """Reject anything that is not a single safe basename identifier.

    Allowed: ``^[a-z][a-z0-9_]{0,63}$`` (e.g. ``example_default``).
    Rejects empty, traversal, separators, absolute paths, dots, and non-ASCII
    separator tricks by construction (only ASCII [a-z0-9_] after first letter).
    """
    if not isinstance(pack_id, str) or pack_id == "":
        raise RulePackInvalidError(
            pack_id=str(pack_id) if pack_id is not None else "",
            message="规则包 id 为空或不是字符串",
        )
    if "\0" in pack_id:
        raise RulePackInvalidError(
            pack_id=pack_id.replace("\0", ""),
            message="规则包 id 含 NUL 字符",
        )
    if not _RULE_PACK_ID_RE.fullmatch(pack_id):
        raise RulePackInvalidError(
            pack_id=pack_id,
            message=(
                "规则包 id 必须是单个安全文件基名 "
                "（^[a-z][a-z0-9_]{0,63}$）；不接受路径分隔符和目录穿越"
            ),
        )
    # Defense in depth: basename identity (no accidental separators).
    if Path(pack_id).name != pack_id:
        raise RulePackInvalidError(
            pack_id=pack_id,
            message="规则包 id 必须等于其文件基名",
        )
    return pack_id


def resolve_rule_pack_path(pack_id: str, rules_dir: Path) -> Path:
    """Resolve pack YAML under rules_dir; prove final path stays confined.

    Validates identifier syntax first, then joins only the safe basename,
    resolves symlinks, and requires the real path to remain under the
    real rules directory before any content is returned for reading.
    """
    safe_id = validate_rule_pack_id(pack_id)
    try:
        base = rules_dir.resolve()
    except OSError as exc:
        raise RulePackInvalidError(
            pack_id=safe_id,
            message=f"无法解析规则目录：{exc}",
        ) from exc

    if not base.is_dir():
        raise RulePackNotFoundError(pack_id=safe_id, message="规则目录不存在")

    candidates = (base / f"{safe_id}.yaml", base / f"{safe_id}.yml")
    found: Path | None = None
    for candidate in candidates:
        # Lexical confinement before resolve (basename-only join already safe).
        if candidate.name not in {f"{safe_id}.yaml", f"{safe_id}.yml"}:
            raise RulePackInvalidError(
                pack_id=safe_id,
                message="规则包路径不是 rules/ 下的单个文件基名",
            )
        try:
            resolved = candidate.resolve(strict=False)
        except OSError as exc:
            raise RulePackInvalidError(
                pack_id=safe_id,
                message=f"无法解析规则包路径：{exc}",
            ) from exc

        try:
            resolved.relative_to(base)
        except ValueError as exc:
            raise RulePackInvalidError(
                pack_id=safe_id,
                message="规则包路径超出规则目录",
            ) from exc

        # Reject symlink targets that leave the tree after resolve.
        # relative_to above already enforces this for followed links.
        if (candidate.exists() or resolved.exists()) and resolved.is_file():
            # Final re-check after existence (TOCTOU-light defense).
            try:
                resolved.resolve().relative_to(base)
            except ValueError as exc:
                raise RulePackInvalidError(
                    pack_id=safe_id,
                    message="规则包路径超出规则目录",
                ) from exc
            found = resolved
            break

    if found is None:
        raise RulePackNotFoundError(pack_id=safe_id)
    return found


def load_rule_pack(
    pack_id: str, rules_dir: Path | None = None
) -> tuple[RulePackMeta, list[RuleDefinition]]:
    """Load rule pack by id from YAML file under the canonical rules directory."""
    base = rules_dir if rules_dir is not None else default_rules_dir()
    path = resolve_rule_pack_path(pack_id, base)

    try:
        raw: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise RulePackInvalidError(pack_id=pack_id, message=f"YAML 解析错误：{exc}") from exc
    except OSError as exc:
        raise RulePackInvalidError(
            pack_id=pack_id, message=f"读取规则包失败：{exc}"
        ) from exc

    if not isinstance(raw, dict):
        raise RulePackInvalidError(pack_id=pack_id, message="根节点必须是映射")

    try:
        doc = RulePackDocument.model_validate(raw)
    except ValidationError as exc:
        raise RulePackInvalidError(pack_id=pack_id, message=str(exc)) from exc

    if doc.authority != "example_only":
        raise RulePackInvalidError(
            pack_id=pack_id,
            message="authority 必须是 example_only",
        )
    if doc.id != pack_id:
        raise RulePackInvalidError(
            pack_id=pack_id,
            message=f"id 不匹配：{doc.id}",
        )

    meta = RulePackMeta(
        id=doc.id,
        version=doc.version,
        authority="example_only",
        title=doc.title,
        source_note=doc.source_note,
    )
    return meta, list(doc.rules)


def rules_to_list_items(rules: list[RuleDefinition]) -> list[RuleListItem]:
    """Convert rule definitions to list_rules items."""
    return [
        RuleListItem(
            rule_id=r.rule_id,
            severity=r.severity,
            description=r.description,
            enabled=r.enabled,
        )
        for r in rules
    ]


def rule_params_map(rules: list[RuleDefinition]) -> dict[str, dict[str, float | int | str | bool]]:
    """Map rule_id → params for detectors."""
    return {r.rule_id: dict(r.params) for r in rules if r.enabled}


def enabled_rule_ids(rules: list[RuleDefinition]) -> set[str]:
    """Set of enabled rule ids."""
    return {r.rule_id for r in rules if r.enabled}
