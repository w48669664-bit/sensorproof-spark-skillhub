"""JSON-preserving serializers and safe Markdown renderer."""

from __future__ import annotations

import html
import re
from pathlib import Path

from dia_metric_anomaly_evidence.schemas import DiagnoseResponse, Finding, Severity

# Markdown/structure specials as numeric entities after HTML escape.
# Do NOT include '#' — would corrupt &#x27; entities.
# Include '{' and '}' so fields cannot form live {{token}} placeholders.
_MD_SPECIAL_RE = re.compile(r"[\\`|\[\]()!*_~{}]")
_MD_ENTITY: dict[str, str] = {
    "\\": "&#92;",
    "`": "&#96;",
    "|": "&#124;",
    "[": "&#91;",
    "]": "&#93;",
    "(": "&#40;",
    ")": "&#41;",
    "!": "&#33;",
    "*": "&#42;",
    "_": "&#95;",
    "~": "&#126;",
    "{": "&#123;",
    "}": "&#125;",
}
_NEWLINE_RE = re.compile(r"\r\n|\n|\r")


def escape_markdown_dynamic_text(value: str) -> str:
    """Escape untrusted text for safe Markdown template/table interpolation.

    Order:
    1. HTML-escape (quote=True)
    2. Markdown/template specials → numeric entities
    3. All newline styles → renderer-owned ``<br>``
    """
    escaped = html.escape(value, quote=True)
    escaped = _MD_SPECIAL_RE.sub(lambda m: _MD_ENTITY[m.group(0)], escaped)
    return _NEWLINE_RE.sub("<br>", escaped)


def compute_score(findings: list[Finding]) -> float:
    """Deterministic score from error/warn counts."""
    errors = sum(1 for f in findings if f.severity == Severity.error)
    warns = sum(1 for f in findings if f.severity == Severity.warn)
    score = max(0.0, 1.0 - 0.1 * errors - 0.04 * warns)
    return round(score, 4)


def _default_template_path() -> Path:
    return Path(__file__).resolve().parents[2] / "templates" / "findings_report.md"


def render_markdown(
    response_like: DiagnoseResponse,
    template_path: Path | None = None,
) -> str:
    """Render markdown report with escaped dynamic fields only."""
    path = template_path if template_path is not None else _default_template_path()
    template = path.read_text(encoding="utf-8")
    rows = [
        "| rule_id | severity | 归因假设 | 证据 | 建议 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for item in response_like.findings:
        rows.append(
            f"| {escape_markdown_dynamic_text(item.rule_id)} | "
            f"{escape_markdown_dynamic_text(item.severity.value)} | "
            f"{escape_markdown_dynamic_text(item.attribution_hypothesis.value)} | "
            f"{escape_markdown_dynamic_text(item.evidence_text)} | "
            f"{escape_markdown_dynamic_text(item.suggestion)} |"
        )
    table = "\n".join(rows)
    col_names = ", ".join(response_like.summary.column_names)
    notes = (
        "<br>".join(escape_markdown_dynamic_text(n) for n in response_like.notes)
        if response_like.notes
        else escape_markdown_dynamic_text("（无）")
    )
    return (
        template.replace(
            "{{title}}",
            escape_markdown_dynamic_text("指标异常证据报告"),
        )
        .replace("{{skill_version}}", escape_markdown_dynamic_text(response_like.skill_version))
        .replace("{{score}}", str(response_like.score))
        .replace("{{rows}}", str(response_like.summary.rows))
        .replace("{{columns}}", str(response_like.summary.columns))
        .replace("{{column_names}}", escape_markdown_dynamic_text(col_names))
        .replace("{{findings_table}}", table)
        .replace("{{notes}}", notes)
        .replace(
            "{{disclaimer}}",
            escape_markdown_dynamic_text(response_like.disclaimer),
        )
        .replace(
            "{{rule_pack}}",
            escape_markdown_dynamic_text(
                f"{response_like.rule_pack.id}@{response_like.rule_pack.version}"
            ),
        )
    )


def findings_to_jsonable(findings: list[Finding]) -> list[dict[str, object]]:
    """Serialize findings preserving raw semantic strings (no Markdown escape)."""
    return [f.model_dump(mode="json") for f in findings]
