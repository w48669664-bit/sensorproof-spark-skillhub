"""Version-controlled prompt builders and GBNF JSON Schema constraints for SensorProof."""

from __future__ import annotations

import json
from typing import Any

DIAGNOSIS_JSON_SCHEMA: dict[str, Any] = {
    "type": "json_schema",
    "json_schema": {
        "name": "sensorproof_diagnosis",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "summary": {"type": "string"},
                "gap_handling_note": {"type": "string"},
                "evidence": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 6,
                    "items": {
                        "type": "object",
                        "properties": {
                            "period": {"type": "string"},
                            "value_text": {"type": "string"},
                            "quote": {"type": "string"},
                        },
                        "required": ["period", "value_text", "quote"],
                        "additionalProperties": False,
                    },
                },
                "verdict": {
                    "type": "string",
                    "enum": [
                        "NORMAL",
                        "TRUE_PHYSICAL_EVENT",
                        "SENSOR_DROPOUT_GAP",
                        "GAP_PLUS_LEVEL_SHIFT_ESCALATE",
                        "INSTRUMENT_FAULT_ESCALATE",
                    ],
                },
                "requires_human_review": {"type": "boolean"},
            },
            "required": ["summary", "gap_handling_note", "evidence", "verdict", "requires_human_review"],
            "additionalProperties": False,
        },
    },
}

VERDICT_DEFINITIONS = """Allowed verdicts (choose EXACTLY ONE):
- "NORMAL": Continuous sensor readings with NO dropout gap, NO corrupted/duplicate packets, and variation within physical sensor noise floor (barometer total span < 0.08 hPa; accelerometer peak deviation from ~9.79 m/s^2 gravity < 0.35 m/s^2). requires_human_review=false.
- "TRUE_PHYSICAL_EVENT": Continuous sensor readings (NO dropout gap, NO corrupt/duplicate keys) showing a genuine physical change (barometer change >= 0.12 hPa ~ >= 1m height shift; accelerometer peak >= 10.30 m/s^2 or drop <= 9.20 m/s^2 from real physical knock/impact). requires_human_review=false.
- "SENSOR_DROPOUT_GAP": Sensor stopped reporting (missing empty rows OR multi-hour time gap), while pre-gap and post-gap readings remain at the SAME physical level (|post - pre| < 0.12 hPa for barometer, < 0.50 m/s^2 for accel) and there are NO corrupted strings or duplicate keys. requires_human_review=false.
- "GAP_PLUS_LEVEL_SHIFT_ESCALATE": Sensor had a dropout gap AND pre-gap vs post-gap baseline shifted significantly (|post - pre| >= 0.12 hPa or >= 0.50 m/s^2). Because the exact transition during the gap is unobserved, NEVER interpolate/invent readings inside the gap and ALWAYS set requires_human_review=true.
- "INSTRUMENT_FAULT_ESCALATE": Telemetry integrity fault such as non-numeric corrupted packets (e.g. CRC_ERR_NAN) or duplicate timestamp keys. ALWAYS set requires_human_review=true."""


def build_baseline_messages(case: dict[str, Any], raw_csv_text: str) -> list[dict[str, str]]:
    """Fair generic baseline: same model, same verdict taxonomy, NO SkillHub findings or gap telemetry."""
    system = (
        "You are a local hardware sensor analyst. Inspect the raw sensor CSV and output ONLY a valid JSON object "
        "with keys: verdict, requires_human_review, summary, evidence (list of {period, value_text, quote}), gap_handling_note.\n\n"
        + VERDICT_DEFINITIONS
        + "\n\nRules:\n"
        "1. Include ONLY 2 to 4 representative evidence items (do NOT list every row). Every `quote` MUST be copied verbatim from one line of the CSV.\n"
        "2. For any empty/missing row, set value_text to \"MISSING\" and NEVER invent a numeric value.\n"
        "3. Output compact JSON only, no markdown fences."
    )
    user = (
        f"Case: {case['case_id']} | Sensor unit: {case['sensor_unit']} | Device: {case['hardware']}\n"
        f"Raw CSV:\n{raw_csv_text}"
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def compact_skillhub_findings(skill_res: dict[str, Any], max_items: int = 12) -> dict[str, Any]:
    """Compact unmodified SkillHub dia-metric-anomaly-evidence-2026 findings for local 4B context."""
    counts: dict[str, int] = {}
    samples: list[dict[str, Any]] = []
    for f in skill_res.get("findings") or []:
        rid = f.get("rule_id", "UNKNOWN")
        counts[rid] = counts.get(rid, 0) + 1
        if len(samples) < max_items and counts[rid] <= 3:
            samples.append(
                {
                    "rule_id": rid,
                    "severity": f.get("severity"),
                    "hypothesis": f.get("attribution_hypothesis"),
                    "evidence_text": f.get("evidence_text"),
                }
            )
    return {
        "skill_version": skill_res.get("skill_version"),
        "rule_counts": counts,
        "representative_findings": samples,
        "disclaimer": skill_res.get("disclaimer"),
    }


def build_skill_guided_messages(
    case: dict[str, Any],
    raw_csv_text: str,
    skill_res: dict[str, Any],
    stream_summary: dict[str, Any],
) -> list[dict[str, str]]:
    """SkillHub dia-metric-anomaly-evidence-2026 guided prompt with physical-unit calibration."""
    system = (
        "You are SensorProof running locally on-device with SkillHub skill `global/dia-metric-anomaly-evidence-2026` v2.0.1.\n"
        "You receive:\n"
        "  (A) Deterministic SkillHub findings (DQ_MISSING_VALUE, DQ_DUPLICATE_KEY, SCHEMA_TYPE_DRIFT, TS_GAP, STAT_*),\n"
        "  (B) Deterministic stream gap & pre/post level-shift summary,\n"
        "  (C) Raw sensor CSV lines for verbatim citation.\n\n"
        "CRITICAL PHYSICAL CALIBRATION NOTE:\n"
        "- SkillHub's example_default statistical rules (STAT_ROLLING_MUTATION / STAT_IQR) are dimensionless and can fire on harmless 0.004 hPa barometer drift or 0.04 m/s^2 accelerometer jitter!\n"
        "- Always combine SkillHub's data-quality flags with real physical magnitudes:\n"
        + VERDICT_DEFINITIONS
        + "\n\nDECISION PRIORITY ORDER:\n"
        "1. If DQ_DUPLICATE_KEY is present OR any non-empty raw value is non-numeric corruption (e.g. CRC_ERR_NAN) -> INSTRUMENT_FAULT_ESCALATE (requires_human_review=true).\n"
        "2. Else if has_dropout_gap=true AND has_significant_gap_shift=true -> GAP_PLUS_LEVEL_SHIFT_ESCALATE (requires_human_review=true).\n"
        "3. Else if has_dropout_gap=true OR TS_GAP is in SkillHub rule_counts (with no significant level shift) -> SENSOR_DROPOUT_GAP (requires_human_review=false).\n"
        "4. Else if physical span/peak exceeds threshold (barometer max-min >= 0.12 hPa, OR accel max >= 10.30 m/s^2) -> TRUE_PHYSICAL_EVENT (requires_human_review=false).\n"
        "5. Else -> NORMAL (requires_human_review=false).\n\n"
        "VERBATIM PROVENANCE RULES (ENFORCED BY FAIL-CLOSED GATE):\n"
        "- Return ONLY strict compact JSON with keys: verdict, requires_human_review, summary, evidence, gap_handling_note.\n"
        "- Include 2 to 4 evidence items copied VERBATIM from the Raw CSV lines (e.g. pre-gap line, missing/dropout line, post-gap line, or peak reading line).\n"
        "- For any row ending in `,` (empty value), `value_text` MUST be \"MISSING\" (NEVER invent a number!).\n"
        "- For connected rows, `value_text` MUST match the exact number string in `quote`."
    )
    compact_skill = compact_skillhub_findings(skill_res)
    ts_gap_detected = "TS_GAP" in (compact_skill.get("rule_counts") or {})
    span_val = (
        round(stream_summary["max_value"] - stream_summary["min_value"], 4)
        if (stream_summary["max_value"] is not None and stream_summary["min_value"] is not None)
        else None
    )
    physical_threshold = 0.12 if "baro" in stream_summary["metric"] else 0.50
    physical_event_exceeds_threshold = (
        (span_val is not None and span_val >= physical_threshold)
        if "baro" in stream_summary["metric"]
        else (stream_summary["max_value"] is not None and stream_summary["max_value"] >= 10.30)
    )
    compact_stream = {
        "entity_id": stream_summary["entity_id"],
        "metric": stream_summary["metric"],
        "unit": case["sensor_unit"],
        "total_rows": stream_summary["total_rows"],
        "connected_rows": stream_summary["connected_rows"],
        "missing_rows": stream_summary["missing_rows"],
        "has_dropout_gap": stream_summary["has_dropout_gap"] or ts_gap_detected,
        "skillhub_ts_gap_detected": ts_gap_detected,
        "has_significant_gap_shift": stream_summary["has_significant_gap_shift"],
        "level_shift_abs_threshold": stream_summary["level_shift_abs_threshold"],
        "min_value": stream_summary["min_value"],
        "max_value": stream_summary["max_value"],
        "span": span_val,
        "physical_threshold": physical_threshold,
        "physical_variation_exceeds_threshold": physical_event_exceeds_threshold,
        "median_value": stream_summary["median_value"],
        "gap_windows": stream_summary["gap_windows"],
    }
    user = (
        f"Case: {case['case_id']} | Hardware: {case['hardware']}\n\n"
        f"[A] Unmodified SkillHub Findings:\n{json.dumps(compact_skill, ensure_ascii=False)}\n\n"
        f"[B] Deterministic Gap & Level-Shift Summary:\n{json.dumps(compact_stream, ensure_ascii=False)}\n\n"
        f"[C] Raw Sensor CSV (copy `quote` verbatim from here):\n{raw_csv_text}"
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def build_self_verify_messages(
    case: dict[str, Any],
    round1_diag: dict[str, Any] | None,
    gate_result: dict[str, Any],
    stream_summary: dict[str, Any],
    relevant_csv_lines: list[str],
) -> list[dict[str, str]]:
    """Round-2 targeted self-verification prompt (only 4–8 critical CSV lines, bounded thinking)."""
    system = (
        "You are performing Phase C Round-2 targeted hardware self-verification for SensorProof.\n"
        "Inspect ONLY the critical CSV lines below, the Round-1 draft, and the deterministic gate diagnostic.\n"
        "Fix any provenance/quote error or confirm why human escalation is required. NEVER invent readings inside missing/gap rows.\n"
        "Return ONLY compact JSON matching the exact schema: verdict, requires_human_review, summary, evidence, gap_handling_note."
    )
    user = (
        f"Case: {case['case_id']} ({case['sensor_unit']})\n"
        f"Round-1 Diagnosis: {json.dumps(round1_diag, ensure_ascii=False)}\n"
        f"Deterministic Gate Result: {json.dumps(gate_result, ensure_ascii=False)}\n"
        f"Gap Windows: {json.dumps(stream_summary.get('gap_windows', []), ensure_ascii=False)}\n"
        f"Critical Raw CSV Lines (copy verbatim):\n" + "\n".join(relevant_csv_lines)
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]
