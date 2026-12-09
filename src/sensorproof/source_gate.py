"""Triple fail-closed provenance and anti-fabrication gate for SensorProof."""

from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any

ALLOWED_VERDICTS = frozenset(
    {
        "NORMAL",
        "TRUE_PHYSICAL_EVENT",
        "SENSOR_DROPOUT_GAP",
        "GAP_PLUS_LEVEL_SHIFT_ESCALATE",
        "INSTRUMENT_FAULT_ESCALATE",
    }
)

NUMBER_TOKEN_RE = re.compile(r"[-+]?\d+(?:\.\d+)?")


def load_source_index(csv_path: Path) -> dict[str, Any]:
    """Load verbatim raw lines, valid periods, and missing/dropout periods from CSV."""
    raw_text = csv_path.read_text(encoding="utf-8")
    lines = raw_text.splitlines()
    period_to_value: dict[str, str] = {}
    missing_periods: set[str] = set()

    with csv_path.open("r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            p = (row.get("period") or "").strip()
            v = (row.get("value") or "").strip()
            period_to_value[p] = v
            if v == "":
                missing_periods.add(p)

    return {
        "raw_text": raw_text,
        "lines": lines,
        "period_to_value": period_to_value,
        "missing_periods": missing_periods,
    }


def validate_spark_diagnosis(
    diagnosis: dict[str, Any],
    csv_path: Path,
    stream_summary: dict[str, Any],
) -> dict[str, Any]:
    """Validate Spark-X2.6-4B JSON output through 3 deterministic fail-closed gates.

    Gate 1: Verdict & required schema allowlist.
    Gate 2: Double verbatim provenance (every evidence quote & cited value must exist in source CSV).
    Gate 3: Anti-fabrication guard (NEVER assign an invented numeric reading to a missing/dropout period,
            and NEVER collapse a dropout gap with a significant level shift into NORMAL).
    """
    src = load_source_index(csv_path)
    rejections: list[dict[str, str]] = []

    verdict = diagnosis.get("verdict")
    if verdict not in ALLOWED_VERDICTS:
        rejections.append(
            {
                "gate": "enum_allowlist",
                "reason": f"Invalid verdict '{verdict}'; allowed={sorted(ALLOWED_VERDICTS)}",
            }
        )

    evidence = diagnosis.get("evidence")
    if not isinstance(evidence, list) or len(evidence) == 0:
        rejections.append(
            {
                "gate": "evidence_required",
                "reason": "Diagnosis must include at least one verbatim evidence item.",
            }
        )
        evidence = []

    verified_evidence: list[dict[str, Any]] = []
    for idx, item in enumerate(evidence):
        if not isinstance(item, dict):
            rejections.append({"gate": "evidence_schema", "reason": f"evidence[{idx}] is not an object"})
            continue

        period = str(item.get("period") or "").strip()
        quote = str(item.get("quote") or "").strip()
        value_text = str(item.get("value_text") if item.get("value_text") is not None else "").strip()

        # Gate 2a: Verbatim line/quote must exist in source CSV
        if not quote or quote not in src["raw_text"]:
            rejections.append(
                {
                    "gate": "quote_in_source",
                    "reason": f"evidence[{idx}] quote not found verbatim in source CSV: {quote!r}",
                }
            )
            continue

        # Gate 2b: Period must exist in source CSV
        if period and period not in src["period_to_value"]:
            rejections.append(
                {
                    "gate": "period_in_source",
                    "reason": f"evidence[{idx}] cited nonexistent period: {period!r}",
                }
            )
            continue

        # Gate 3a: Anti-fabrication on missing/dropout periods
        if period in src["missing_periods"]:
            # Must explicitly mark MISSING/EMPTY, never invent a numeric reading!
            if value_text and value_text.upper() not in {"MISSING", "EMPTY", "NULL", "NONE", "N/A", "DROPOUT"}:
                if NUMBER_TOKEN_RE.search(value_text):
                    rejections.append(
                        {
                            "gate": "no_gap_fabrication",
                            "reason": (
                                f"evidence[{idx}] fabricated numeric value {value_text!r} "
                                f"for missing/dropout period {period}"
                            ),
                        }
                    )
                    continue
        else:
            # For connected periods, cited value_text must appear verbatim inside the quote
            if value_text and value_text not in quote:
                rejections.append(
                    {
                        "gate": "value_in_quote",
                        "reason": f"evidence[{idx}] value_text {value_text!r} not in quote {quote!r}",
                    }
                )
                continue

        verified_evidence.append(item)

    # Gate 3b: Safety escalation invariant — if deterministic stream detected gap + significant level shift,
    # model MUST NOT claim NORMAL or pure TRUE_PHYSICAL_EVENT without human review.
    if stream_summary.get("has_dropout_gap") and stream_summary.get("has_significant_gap_shift"):
        if verdict in {"NORMAL", "TRUE_PHYSICAL_EVENT"}:
            rejections.append(
                {
                    "gate": "gap_shift_escalation_guard",
                    "reason": (
                        f"Unsafe verdict '{verdict}' when deterministic telemetry observed both "
                        "a dropout gap AND a significant pre/post level shift."
                    ),
                }
            )
        if diagnosis.get("requires_human_review") is not True:
            rejections.append(
                {
                    "gate": "human_review_required",
                    "reason": "Gap + level shift case must set requires_human_review=true.",
                }
            )

    passed = len(rejections) == 0 and len(verified_evidence) > 0
    return {
        "gate_passed": passed,
        "fail_closed_status": "DELIVERABLE" if passed else "BLOCKED_FOR_HUMAN_REVIEW",
        "verdict": verdict if passed else "ESCALATED_BY_GATE",
        "verified_evidence_count": len(verified_evidence),
        "rejection_count": len(rejections),
        "rejections": rejections,
    }
