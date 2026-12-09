"""Offline deterministic unit tests for SensorProof (zero GPU, zero network, zero model weights)."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

from src.sensorproof.skill_runner import (
    DEFAULT_RULE_PACK_ID,
    REPO_ROOT,
    run_skillhub_validate,
    summarize_sensor_stream,
    verify_vendor_integrity,
)
from src.sensorproof.source_gate import ALLOWED_VERDICTS, validate_spark_diagnosis

BENCH_DIR = REPO_ROOT / "data" / "benchmark"


def write_csv(path: Path, rows: list[tuple[str, str, str, str]]) -> Path:
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["entity_id", "period", "metric", "value"])
        w.writerows(rows)
    return path


def test_vendor_skillhub_sha256_integrity() -> None:
    res = verify_vendor_integrity()
    assert res["ok"] is True
    assert res["skill"] == "global/dia-metric-anomaly-evidence-2026"
    assert res["version"] == "2.0.1"
    assert res["checked_files"] == 26
    assert res["missing"] == []
    assert res["mismatches"] == []


def test_raw_phyphox_hardware_provenance_hashes() -> None:
    gold = json.loads((BENCH_DIR / "gold_labels.json").read_text(encoding="utf-8"))
    prov = gold["raw_hardware_provenance"]
    checks = [
        (REPO_ROOT / "data/raw_phyphox/barometer_20261209/Raw Data.csv", prov["barometer_raw_csv_sha256"]),
        (REPO_ROOT / "data/raw_phyphox/barometer_20261209/meta/time.csv", prov["barometer_time_csv_sha256"]),
        (REPO_ROOT / "data/raw_phyphox/accel_20261209/Raw Data.csv", prov["accel_raw_csv_sha256"]),
        (REPO_ROOT / "data/raw_phyphox/accel_20261209/meta/time.csv", prov["accel_time_csv_sha256"]),
    ]
    for p, expected_sha in checks:
        assert p.is_file()
        assert hashlib.sha256(p.read_bytes()).hexdigest() == expected_sha


def test_all_10_precommitted_benchmark_cases_pass_skillhub_and_csv_hashes() -> None:
    cases = json.loads((BENCH_DIR / "cases.json").read_text(encoding="utf-8"))
    gold = json.loads((BENCH_DIR / "gold_labels.json").read_text(encoding="utf-8"))["cases"]
    assert len(cases) == 10
    real_count = sum(1 for c in cases if c["source_type"] == "real_hardware_capture")
    assert real_count == 7

    for c in cases:
        cid = c["case_id"]
        csv_path = REPO_ROOT / c["csv_path"]
        assert csv_path.is_file()
        assert hashlib.sha256(csv_path.read_bytes()).hexdigest() == c["csv_sha256"]
        assert gold[cid]["verdict"] in ALLOWED_VERDICTS

        res = run_skillhub_validate(csv_path, DEFAULT_RULE_PACK_ID)
        assert res["ok"] is True
        actual_rules = sorted({f["rule_id"] for f in res["findings"]})
        assert actual_rules == gold[cid]["expected_skillhub_rules"]


def test_real_h04_hero_case_captures_floor_shift_across_239s_pause() -> None:
    csv_path = BENCH_DIR / "csvs" / "H04.csv"
    summary = summarize_sensor_stream(csv_path)
    assert summary["has_dropout_gap"] is True
    assert summary["has_significant_gap_shift"] is True
    gw = summary["gap_windows"][0]
    assert gw["missing_count"] >= 45
    assert gw["level_shift_delta"] is not None
    assert gw["level_shift_delta"] > 0.45  # +0.54 hPa walking downstairs 1 floor


def test_real_h03_stationary_dropout_has_near_zero_level_shift() -> None:
    csv_path = BENCH_DIR / "csvs" / "H03.csv"
    summary = summarize_sensor_stream(csv_path)
    assert summary["has_dropout_gap"] is True
    assert summary["has_significant_gap_shift"] is False
    gw = summary["gap_windows"][0]
    assert gw["level_shift_delta"] is not None
    assert abs(gw["level_shift_delta"]) < 0.05


def test_real_h05_accelerometer_captures_desk_knocks_zero_gaps() -> None:
    csv_path = BENCH_DIR / "csvs" / "H05.csv"
    summary = summarize_sensor_stream(csv_path)
    assert summary["has_dropout_gap"] is False
    assert summary["max_value"] > 11.0  # Real physical desk knock peak 11.2058 m/s^2


def test_h08_triggers_native_skillhub_ts_gap_over_1h() -> None:
    res = run_skillhub_validate(BENCH_DIR / "csvs" / "H08.csv", DEFAULT_RULE_PACK_ID)
    assert res["ok"] is True
    assert "TS_GAP" in {f["rule_id"] for f in res["findings"]}


def test_h07_triggers_duplicate_key_and_schema_drift() -> None:
    res = run_skillhub_validate(BENCH_DIR / "csvs" / "H07.csv", DEFAULT_RULE_PACK_ID)
    assert res["ok"] is True
    rules = {f["rule_id"] for f in res["findings"]}
    assert {"DQ_DUPLICATE_KEY", "DQ_MISSING_VALUE", "SCHEMA_TYPE_DRIFT"}.issubset(rules)


def test_source_gate_blocks_fabricated_reading_inside_dropout_gap(tmp_path: Path) -> None:
    rows = [
        ("iphone18_baro_01", "2026-12-09T02:36:56Z", "barometer_hpa", "1025.8350"),
        ("iphone18_baro_01", "2026-12-09T02:36:58Z", "barometer_hpa", ""),
        ("iphone18_baro_01", "2026-12-09T02:37:24Z", "barometer_hpa", "1025.8410"),
    ]
    csv_path = write_csv(tmp_path / "gap_fab.csv", rows)
    summary = summarize_sensor_stream(csv_path)

    bad_diag = {
        "verdict": "SENSOR_DROPOUT_GAP",
        "requires_human_review": False,
        "evidence": [
            {
                "period": "2026-12-09T02:36:58Z",
                "value_text": "1025.8380",  # Fabricated interpolation during pause!
                "quote": "iphone18_baro_01,2026-12-09T02:36:58Z,barometer_hpa,",
            }
        ],
    }
    gated = validate_spark_diagnosis(bad_diag, csv_path, summary)
    assert gated["gate_passed"] is False
    assert gated["fail_closed_status"] == "BLOCKED_FOR_HUMAN_REVIEW"
    assert any(r["gate"] == "no_gap_fabrication" for r in gated["rejections"])


def test_source_gate_blocks_unsafe_verdict_on_real_h04_gap_shift() -> None:
    csv_path = BENCH_DIR / "csvs" / "H04.csv"
    summary = summarize_sensor_stream(csv_path)
    lines = csv_path.read_text(encoding="utf-8").splitlines()
    # Find one missing line and two real connected lines from H04
    missing_line = next(l for l in lines[1:] if l.endswith(","))
    missing_period = missing_line.split(",")[1]
    first_conn = lines[1]
    last_conn = lines[-1]

    unsafe_diag = {
        "verdict": "TRUE_PHYSICAL_EVENT",
        "requires_human_review": False,
        "evidence": [{"period": missing_period, "value_text": "MISSING", "quote": missing_line}],
    }
    gated_bad = validate_spark_diagnosis(unsafe_diag, csv_path, summary)
    assert gated_bad["gate_passed"] is False
    assert any(r["gate"] == "gap_shift_escalation_guard" for r in gated_bad["rejections"])

    safe_diag = {
        "verdict": "GAP_PLUS_LEVEL_SHIFT_ESCALATE",
        "requires_human_review": True,
        "evidence": [
            {"period": first_conn.split(",")[1], "value_text": first_conn.split(",")[3], "quote": first_conn},
            {"period": missing_period, "value_text": "MISSING", "quote": missing_line},
            {"period": last_conn.split(",")[1], "value_text": last_conn.split(",")[3], "quote": last_conn},
        ],
    }
    gated_ok = validate_spark_diagnosis(safe_diag, csv_path, summary)
    assert gated_ok["gate_passed"] is True
    assert gated_ok["fail_closed_status"] == "DELIVERABLE"
    assert gated_ok["verified_evidence_count"] == 3


def test_source_gate_rejects_invalid_verdict_enum_and_nonverbatim_quote() -> None:
    csv_path = BENCH_DIR / "csvs" / "H01.csv"
    summary = summarize_sensor_stream(csv_path)
    bad = {
        "verdict": "PROBABLY_FINE",
        "requires_human_review": False,
        "evidence": [{"period": "2026-12-09T02:34:12Z", "value_text": "9999.0", "quote": "fabricated line"}],
    }
    gated = validate_spark_diagnosis(bad, csv_path, summary)
    assert gated["gate_passed"] is False
    gates_hit = {r["gate"] for r in gated["rejections"]}
    assert "enum_allowlist" in gates_hit
    assert "quote_in_source" in gates_hit
