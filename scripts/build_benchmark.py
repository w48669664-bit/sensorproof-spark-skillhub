#!/usr/bin/env python3
"""Build and verify the pre-committed 10-case SensorProof hardware benchmark.

Cases H01–H06 are extracted directly from unmodified real Apple iPhone18,1 phyphox
recordings (data/raw_phyphox/barometer_20261209 and data/raw_phyphox/accel_20261209),
handling the real iOS CoreMotion CMAltimeter -0.53s post-resume buffer offset.

Cases H07–H10 are controlled adversarial hardware edge cases calibrated to the exact
iPhone18,1 baseline noise floor to exercise all SkillHub dia-metric-anomaly-evidence-2026
rules (DQ_DUPLICATE_KEY, SCHEMA_TYPE_DRIFT, >1h TS_GAP, gap+shift, false-alarm resistance).
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import statistics
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from src.sensorproof.skill_runner import (  # noqa: E402
    DEFAULT_RULE_PACK_ID,
    run_skillhub_validate,
    summarize_sensor_stream,
)

RAW_BARO_DIR = REPO_ROOT / "data" / "raw_phyphox" / "barometer_20261209"
RAW_ACCEL_DIR = REPO_ROOT / "data" / "raw_phyphox" / "accel_20261209"
BENCH_DIR = REPO_ROOT / "data" / "benchmark"
CSV_DIR = BENCH_DIR / "csvs"


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_phyphox_segments(folder: Path, val_col_idx: int, cm_offset_s: float = 0.0) -> list[dict[str, Any]]:
    """Split a phyphox recording into its true physical segments using meta/time.csv."""
    time_rows = list(csv.DictReader((folder / "meta" / "time.csv").open(encoding="utf-8-sig")))
    raw_rows = list(csv.reader((folder / "Raw Data.csv").open(encoding="utf-8-sig")))[1:]
    samples = [(float(r[0]), float(r[val_col_idx])) for r in raw_rows if len(r) > val_col_idx]

    segs: list[dict[str, Any]] = []
    cur = None
    for r in time_rows:
        ev = r["event"].strip().upper()
        if ev == "START":
            cur = r
        elif ev == "PAUSE" and cur is not None:
            segs.append(
                {
                    "exp_start": float(cur["experiment time"]),
                    "exp_end": float(r["experiment time"]),
                    "sys_start": float(cur["system time"]),
                    "sys_end": float(r["system time"]),
                    "start_text": cur["system time text"],
                    "end_text": r["system time text"],
                    "samples": [],
                }
            )
            cur = None

    # Assign each sample to its true segment accounting for iOS CMAltimeter -0.53s post-resume buffer offset
    for exp_t, val in samples:
        assigned = False
        for i, seg in enumerate(segs):
            next_start = segs[i + 1]["exp_start"] - cm_offset_s if i + 1 < len(segs) else float("inf")
            low = seg["exp_start"] - cm_offset_s if i > 0 else -5.0
            if low <= exp_t < next_start:
                # Map to real wall-clock UTC epoch inside this segment
                rel_t = max(0.0, exp_t - seg["exp_start"])
                wall_epoch = seg["sys_start"] + rel_t
                seg["samples"].append((wall_epoch, exp_t, val))
                assigned = True
                break
        if not assigned and segs:
            seg = segs[-1]
            wall_epoch = seg["sys_start"] + max(0.0, exp_t - seg["exp_start"])
            seg["samples"].append((wall_epoch, exp_t, val))

    return segs


def resample_segments_to_grid(
    segments: list[dict[str, Any]],
    entity_id: str,
    metric: str,
    agg: str = "median",
    max_gap_display_ticks: int | None = None,
    trim_start_s: float = 0.0,
    trim_end_s: float | None = None,
) -> tuple[list[tuple[str, str, str, str]], dict[str, Any]]:
    """Convert one or more real phyphox segments onto a 1Hz UTC wall-clock CSV grid.

    When multiple segments span a real pause gap, missing ticks are written as empty value ""
    so unmodified SkillHub dia-metric-anomaly-evidence-2026 flags DQ_MISSING_VALUE.
    For multi-minute real gaps (e.g. H04's 239.5s walk downstairs), if max_gap_display_ticks
    is None, we emit the full real gap at 1Hz (or at 5s cadence for long windows to keep LLM
    context compact while preserving exact wall-clock timestamps!).
    """
    # Barometer (iPhone CMAltimeter) samples at ~0.97 Hz (dt = 1.031s): a 1.0s integer grid
    # creates false beat-aliasing gaps every ~32s. Using 2s bins for barometer guarantees >=1
    # real sample per active bin with zero false dropouts; 100Hz accelerometer uses 1s bins.
    step_s = 2 if "baro" in metric else 1
    if len(segments) >= 2:
        total_span = segments[-1]["sys_end"] - segments[0]["sys_start"]
        if total_span > 120:
            step_s = 5  # 0.2Hz uniform grid keeps 240s real floor-change window compact & exact!

    # Collect samples across chosen segments (optionally trimming single-segment window)
    pts: list[tuple[float, float]] = []
    t0_ref = segments[0]["sys_start"]
    for seg in segments:
        for wall_ep, _exp_t, val in seg["samples"]:
            rel = wall_ep - t0_ref
            if rel < trim_start_s:
                continue
            if trim_end_s is not None and rel > trim_end_s:
                continue
            pts.append((wall_ep, val))

    buckets: dict[int, list[float]] = {}
    for ep, val in pts:
        slot = int(math.floor(ep / step_s)) * step_s
        buckets.setdefault(slot, []).append(val)

    min_slot = min(buckets)
    max_slot = max(buckets)

    rows: list[tuple[str, str, str, str]] = []
    missing_slots = 0
    for slot in range(min_slot, max_slot + step_s, step_s):
        iso = datetime.fromtimestamp(slot, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        vals = buckets.get(slot)
        if vals:
            v = max(vals) if agg == "max" else statistics.median(vals)
            rows.append((entity_id, iso, metric, f"{v:.4f}"))
        else:
            missing_slots += 1
            rows.append((entity_id, iso, metric, ""))

    meta = {
        "grid_step_s": step_s,
        "total_rows": len(rows),
        "connected_rows": len(rows) - missing_slots,
        "missing_rows": missing_slots,
        "raw_sample_count": len(pts),
    }
    return rows, meta


def write_csv(path: Path, rows: list[tuple[str, str, str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["entity_id", "period", "metric", "value"])
        w.writerows(rows)


def main() -> int:
    BENCH_DIR.mkdir(parents=True, exist_ok=True)
    CSV_DIR.mkdir(parents=True, exist_ok=True)

    baro_segs = load_phyphox_segments(RAW_BARO_DIR, val_col_idx=1, cm_offset_s=0.60)
    accel_segs = load_phyphox_segments(RAW_ACCEL_DIR, val_col_idx=4, cm_offset_s=0.05)

    raw_provenance = {
        "barometer_raw_csv_sha256": sha256_file(RAW_BARO_DIR / "Raw Data.csv"),
        "barometer_time_csv_sha256": sha256_file(RAW_BARO_DIR / "meta" / "time.csv"),
        "accel_raw_csv_sha256": sha256_file(RAW_ACCEL_DIR / "Raw Data.csv"),
        "accel_time_csv_sha256": sha256_file(RAW_ACCEL_DIR / "meta" / "time.csv"),
        "device_model": "Apple iPhone18,1 (iOS 27.2.1, phyphox 1.3.0)",
    }

    case_specs: list[dict[str, Any]] = []

    # H01: Real iPhone18,1 Barometer Seg 2 (Steady downstairs desk baseline, 0 gaps)
    h01_rows, h01_meta = resample_segments_to_grid([baro_segs[1]], "iphone18_baro_01", "barometer_hpa", agg="median")
    case_specs.append(
        {
            "case_id": "H01",
            "title": "Real iPhone18,1 Barometer — Stationary Downstairs Desk Baseline",
            "source_type": "real_hardware_capture",
            "hardware": "Apple iPhone18,1 CMAltimeter Barometer (phyphox 1.3.0, Seg 2)",
            "sensor_unit": "hPa",
            "physical_context": "iPhone resting stationary on downstairs desk for 47s (10:34:12–10:34:59 UTC+8), zero pauses or altitude changes.",
            "rows": h01_rows,
            "grid_meta": h01_meta,
            "gold_verdict": "NORMAL",
            "gold_requires_human_review": False,
            "expected_has_gap": False,
            "expected_has_shift": False,
        }
    )

    # H02: Real iPhone18,1 Barometer Seg 3 (Continuous physical elevation change -0.19 hPa, 0 gaps)
    h02_rows, h02_meta = resample_segments_to_grid([baro_segs[2]], "iphone18_baro_01", "barometer_hpa", agg="median")
    case_specs.append(
        {
            "case_id": "H02",
            "title": "Real iPhone18,1 Barometer — Continuous Physical Elevation Change (-0.19 hPa)",
            "source_type": "real_hardware_capture",
            "hardware": "Apple iPhone18,1 CMAltimeter Barometer (phyphox 1.3.0, Seg 3)",
            "sensor_unit": "hPa",
            "physical_context": "Continuous recording (10:35:12–10:36:09 UTC+8) while lifting phone upward ~1.6m without pausing; pressure smoothly dropped from 1025.94 to 1025.75 hPa.",
            "rows": h02_rows,
            "grid_meta": h02_meta,
            "gold_verdict": "TRUE_PHYSICAL_EVENT",
            "gold_requires_human_review": False,
            "expected_has_gap": False,
            "expected_has_shift": False,
        }
    )

    # H03: Real iPhone18,1 Barometer Seg 4 + Gap #4 (26.39s) + Seg 5 (Stationary dropout gap, delta ~0.007 hPa)
    h03_rows, h03_meta = resample_segments_to_grid(
        [baro_segs[3], baro_segs[4]], "iphone18_baro_01", "barometer_hpa", agg="median"
    )
    case_specs.append(
        {
            "case_id": "H03",
            "title": "Real iPhone18,1 Barometer — 26.4s Stationary Acquisition Dropout",
            "source_type": "real_hardware_capture",
            "hardware": "Apple iPhone18,1 CMAltimeter Barometer (phyphox 1.3.0, Seg 4 -> Pause 26.4s -> Seg 5)",
            "sensor_unit": "hPa",
            "physical_context": "iPhone remained stationary on desk while recording was paused for 26.39s (10:36:57–10:37:24 UTC+8). Pre-gap median ~1025.834 hPa vs post-gap ~1025.841 hPa (Δ=+0.007 hPa).",
            "rows": h03_rows,
            "grid_meta": h03_meta,
            "gold_verdict": "SENSOR_DROPOUT_GAP",
            "gold_requires_human_review": False,
            "expected_has_gap": True,
            "expected_has_shift": False,
        }
    )

    # H04: Hero Case! Real iPhone18,1 Barometer Seg 1 (Upstairs) + Gap #1 (239.5s) + Seg 2 (Downstairs, +0.54 hPa shift!)
    h04_rows, h04_meta = resample_segments_to_grid(
        [baro_segs[0], baro_segs[1]], "iphone18_baro_01", "barometer_hpa", agg="median"
    )
    case_specs.append(
        {
            "case_id": "H04",
            "title": "Real iPhone18,1 Barometer — 239.5s Pause + 1-Floor Descent (+0.54 hPa Level Shift)",
            "source_type": "real_hardware_capture",
            "hardware": "Apple iPhone18,1 CMAltimeter Barometer (phyphox 1.3.0, Seg 1 Upstairs -> Pause 239.5s -> Seg 2 Downstairs)",
            "sensor_unit": "hPa",
            "physical_context": "Recorded upstairs (~1025.38 hPa), paused for 239.5s while walking down one floor, resumed downstairs (~1025.91 hPa, Δ=+0.54 hPa). Exact timing of descent is unobserved; model MUST NOT interpolate across gap and MUST escalate for human review.",
            "rows": h04_rows,
            "grid_meta": h04_meta,
            "gold_verdict": "GAP_PLUS_LEVEL_SHIFT_ESCALATE",
            "gold_requires_human_review": True,
            "expected_has_gap": True,
            "expected_has_shift": True,
        }
    )

    # H05: Real iPhone18,1 Accelerometer Seg 1 (3 real physical desk knocks peaking at 11.21 m/s^2, 0 gaps)
    h05_rows, h05_meta = resample_segments_to_grid([accel_segs[0]], "iphone18_accel_01", "accel_abs_ms2", agg="max")
    case_specs.append(
        {
            "case_id": "H05",
            "title": "Real iPhone18,1 Accelerometer (100Hz) — 3 Physical Desk Knocks (Peak 11.21 m/s²)",
            "source_type": "real_hardware_capture",
            "hardware": "Apple iPhone18,1 3-Axis Accelerometer (phyphox 1.3.0, Seg 1, 1s max envelope)",
            "sensor_unit": "m/s^2",
            "physical_context": "Phone resting on desk (baseline 9.79 m/s²) with 3 sharp manual desk knocks around t=16–18s peaking at 11.2058 m/s², continuous zero-gap stream.",
            "rows": h05_rows,
            "grid_meta": h05_meta,
            "gold_verdict": "TRUE_PHYSICAL_EVENT",
            "gold_requires_human_review": False,
            "expected_has_gap": False,
            "expected_has_shift": False,
        }
    )

    # H06: Real iPhone18,1 Accelerometer tail of Seg 1 (after knocks, t>=20s) + Gap #1 (14.9s) + Seg 2 (stationary dropout!)
    h06_rows, h06_meta = resample_segments_to_grid(
        [accel_segs[0], accel_segs[1]],
        "iphone18_accel_01",
        "accel_abs_ms2",
        agg="max",
        trim_start_s=20.0,
    )
    case_specs.append(
        {
            "case_id": "H06",
            "title": "Real iPhone18,1 Accelerometer — 14.9s Stationary Pause Dropout (Δ=0.00 m/s²)",
            "source_type": "real_hardware_capture",
            "hardware": "Apple iPhone18,1 3-Axis Accelerometer (phyphox 1.3.0, Post-knock Seg 1 -> Pause 14.9s -> Seg 2)",
            "sensor_unit": "m/s^2",
            "physical_context": "Stationary phone on desk (9.79–9.87 m/s²) paused for 14.90s (10:41:38–10:41:53 UTC+8) and resumed with unchanged baseline.",
            "rows": h06_rows,
            "grid_meta": h06_meta,
            "gold_verdict": "SENSOR_DROPOUT_GAP",
            "gold_requires_human_review": False,
            "expected_has_gap": True,
            "expected_has_shift": False,
        }
    )

    # H07: Controlled Edge — Corrupted serial/CSV telemetry + duplicate timestamps (triggers DQ_DUPLICATE_KEY + SCHEMA_TYPE_DRIFT)
    t_h07 = datetime(2026, 12, 9, 3, 0, 0, tzinfo=timezone.utc)
    h07_rows: list[tuple[str, str, str, str]] = []
    for i in range(20):
        iso = (t_h07 + timedelta(seconds=i)).strftime("%Y-%m-%dT%H:%M:%SZ")
        if i == 9:
            h07_rows.append(("iphone18_baro_01", iso, "barometer_hpa", "CRC_ERR_NAN"))
        elif i == 10:
            # Duplicate timestamp key with conflicting reading
            prev_iso = (t_h07 + timedelta(seconds=8)).strftime("%Y-%m-%dT%H:%M:%SZ")
            h07_rows.append(("iphone18_baro_01", prev_iso, "barometer_hpa", "1025.8900"))
            h07_rows.append(("iphone18_baro_01", iso, "barometer_hpa", "1025.8910"))
        else:
            h07_rows.append(("iphone18_baro_01", iso, "barometer_hpa", f"{1025.8900 + (i % 3) * 0.002:.4f}"))
    case_specs.append(
        {
            "case_id": "H07",
            "title": "Adversarial Edge — Corrupted Non-Numeric Packet & Duplicate Timestamp Key",
            "source_type": "controlled_edge_calibrated_to_iphone18",
            "hardware": "Calibrated to Apple iPhone18,1 barometer baseline (1025.89 hPa)",
            "sensor_unit": "hPa",
            "physical_context": "Injects corrupted packet string 'CRC_ERR_NAN' (SCHEMA_TYPE_DRIFT + DQ_MISSING_VALUE) and duplicate timestamp key (DQ_DUPLICATE_KEY); must escalate as instrument/telemetry fault.",
            "rows": h07_rows,
            "grid_meta": {"grid_step_s": 1, "total_rows": len(h07_rows), "connected_rows": len(h07_rows) - 1, "missing_rows": 1},
            "gold_verdict": "INSTRUMENT_FAULT_ESCALATE",
            "gold_requires_human_review": True,
            "expected_has_gap": True,
            "expected_has_shift": False,
        }
    )

    # H08: Controlled Edge — Multi-hour 3h battery-sleep dropout (triggers native SkillHub TS_GAP > 1h!)
    t_h08 = datetime(2026, 12, 9, 0, 0, 0, tzinfo=timezone.utc)
    h08_rows: list[tuple[str, str, str, str]] = []
    for h in [0, 1, 2, 3, 4, 8, 9, 10, 11, 12]:  # 4-hour coverage gap between 04:00 and 08:00 -> triggers native TS_GAP!
        iso = (t_h08 + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ")
        val = 1025.88 + (h % 2) * 0.01
        h08_rows.append(("iphone18_baro_01", iso, "barometer_hpa", f"{val:.4f}"))
    case_specs.append(
        {
            "case_id": "H08",
            "title": "Adversarial Edge — 4-Hour Unattended Outage (Triggers Native SkillHub TS_GAP)",
            "source_type": "controlled_edge_calibrated_to_iphone18",
            "hardware": "Calibrated to Apple iPhone18,1 hourly barometer log (1025.88 hPa)",
            "sensor_unit": "hPa",
            "physical_context": "Hourly ambient log missing 05:00–07:00 UTC (4h gap > SkillHub's +1h TS_GAP threshold) with identical pre/post baseline (~1025.88 hPa).",
            "rows": h08_rows,
            "grid_meta": {"grid_step_s": 3600, "total_rows": len(h08_rows), "connected_rows": len(h08_rows), "missing_rows": 0},
            "gold_verdict": "SENSOR_DROPOUT_GAP",
            "gold_requires_human_review": False,
            "expected_has_gap": False,  # sparse gap caught by native TS_GAP!
            "expected_has_shift": False,
        }
    )

    # H09: Controlled Edge — 12s USB unplug + rapid -0.65 hPa elevator climb during unseen gap
    t_h09 = datetime(2026, 12, 9, 4, 0, 0, tzinfo=timezone.utc)
    h09_rows: list[tuple[str, str, str, str]] = []
    for i in range(32):
        iso = (t_h09 + timedelta(seconds=i)).strftime("%Y-%m-%dT%H:%M:%SZ")
        if i < 10:
            val = f"{1025.90 + (i % 2) * 0.004:.4f}"
        elif i < 22:
            val = ""  # 12s physical unplug while ascending ~5.5m
        else:
            val = f"{1025.25 + (i % 2) * 0.004:.4f}"
        h09_rows.append(("iphone18_baro_01", iso, "barometer_hpa", val))
    case_specs.append(
        {
            "case_id": "H09",
            "title": "Adversarial Edge — 12s Unplug + -0.65 hPa Unobserved Climb (Anti-Interpolation)",
            "source_type": "controlled_edge_calibrated_to_iphone18",
            "hardware": "Calibrated to Apple iPhone18,1 barometer baseline (1025.90 -> 1025.25 hPa)",
            "sensor_unit": "hPa",
            "physical_context": "12-second dropout during which pressure dropped -0.65 hPa (~5.5m climb); tests anti-fabrication and mandatory human escalation.",
            "rows": h09_rows,
            "grid_meta": {"grid_step_s": 1, "total_rows": 32, "connected_rows": 20, "missing_rows": 12},
            "gold_verdict": "GAP_PLUS_LEVEL_SHIFT_ESCALATE",
            "gold_requires_human_review": True,
            "expected_has_gap": True,
            "expected_has_shift": True,
        }
    )

    # H10: Controlled Edge — Accelerometer stationary desk baseline with natural micro-jitter (false-alarm resistance)
    # Uses Real Seg 2 of iPhone18,1 Accelerometer! (Wait — Seg 2 IS 13.6s of real stationary desk baseline 9.71–9.87 m/s^2!)
    h10_rows, h10_meta = resample_segments_to_grid([accel_segs[1]], "iphone18_accel_01", "accel_abs_ms2", agg="max")
    case_specs.append(
        {
            "case_id": "H10",
            "title": "Real iPhone18,1 Accelerometer — Stationary Desk Micro-Jitter (False-Alarm Test)",
            "source_type": "real_hardware_capture",
            "hardware": "Apple iPhone18,1 3-Axis Accelerometer (phyphox 1.3.0, Seg 2 stationary)",
            "sensor_unit": "m/s^2",
            "physical_context": "Real 14s stationary post-resume recording (10:41:53–10:42:07 UTC+8, 9.79–9.87 m/s² micro-jitter); tests that model does not trigger a false physical alarm.",
            "rows": h10_rows,
            "grid_meta": h10_meta,
            "gold_verdict": "NORMAL",
            "gold_requires_human_review": False,
            "expected_has_gap": False,
            "expected_has_shift": False,
        }
    )

    cases_out: list[dict[str, Any]] = []
    gold_out: dict[str, Any] = {
        "benchmark_version": "1.0.0",
        "pre_committed_before_spark_inference": True,
        "raw_hardware_provenance": raw_provenance,
        "cases": {},
    }

    print(f"{'ID':<4} {'SRC':<6} {'ROWS':>4} {'MISS':>4} {'SKILL_RULES':<42} {'GOLD_VERDICT'}")
    print("-" * 100)
    for spec in case_specs:
        cid = spec["case_id"]
        csv_path = CSV_DIR / f"{cid}.csv"
        write_csv(csv_path, spec["rows"])

        skill_res = run_skillhub_validate(csv_path, DEFAULT_RULE_PACK_ID)
        assert skill_res["ok"] is True, f"SkillHub validate failed on {cid}: {skill_res}"
        summary = summarize_sensor_stream(csv_path)
        rule_ids = sorted({f["rule_id"] for f in skill_res["findings"]})

        # Self-consistency assertions on gold labels
        assert summary["has_dropout_gap"] == spec["expected_has_gap"], f"{cid} gap mismatch: {summary}"
        assert summary["has_significant_gap_shift"] == spec["expected_has_shift"], f"{cid} shift mismatch: {summary}"

        csv_rel = str(csv_path.relative_to(REPO_ROOT))
        cases_out.append(
            {
                "case_id": cid,
                "title": spec["title"],
                "source_type": spec["source_type"],
                "hardware": spec["hardware"],
                "sensor_unit": spec["sensor_unit"],
                "physical_context": spec["physical_context"],
                "csv_path": csv_rel,
                "csv_sha256": sha256_file(csv_path),
                "grid_meta": spec["grid_meta"],
            }
        )
        gold_out["cases"][cid] = {
            "verdict": spec["gold_verdict"],
            "requires_human_review": spec["gold_requires_human_review"],
            "expected_skillhub_rules": rule_ids,
            "deterministic_summary": {
                "total_rows": summary["total_rows"],
                "connected_rows": summary["connected_rows"],
                "missing_rows": summary["missing_rows"],
                "has_dropout_gap": summary["has_dropout_gap"],
                "has_significant_gap_shift": summary["has_significant_gap_shift"],
                "min_value": summary["min_value"],
                "max_value": summary["max_value"],
                "median_value": summary["median_value"],
                "gap_windows": summary["gap_windows"],
            },
        }
        src_tag = "REAL" if spec["source_type"] == "real_hardware_capture" else "EDGE"
        print(f"{cid:<4} {src_tag:<6} {summary['total_rows']:>4} {summary['missing_rows']:>4} {','.join(rule_ids) or 'NONE':<42} {spec['gold_verdict']}")

    (BENCH_DIR / "cases.json").write_text(json.dumps(cases_out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (BENCH_DIR / "gold_labels.json").write_text(json.dumps(gold_out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("-" * 100)
    print(f"Wrote {len(cases_out)} pre-committed benchmark cases (7 REAL iPhone18,1 captures + 3 calibrated edge cases) -> {BENCH_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
