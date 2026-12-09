"""Deterministic SkillHub dia-metric-anomaly-evidence-2026 runner & hardware telemetry summarizer."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import statistics
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
VENDOR_SKILL_DIR = REPO_ROOT / "vendor" / "dia-metric-anomaly-evidence-2026"
MANIFEST_PATH = REPO_ROOT / "vendor" / "SHA256SUMS.json"
DEFAULT_RULE_PACK_ID = "example_default"


def verify_vendor_integrity() -> dict[str, Any]:
    """Verify every unmodified SkillHub file against vendor/SHA256SUMS.json."""
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    expected: dict[str, str] = manifest["files"]
    mismatches: list[str] = []
    missing: list[str] = []

    for rel, sha in expected.items():
        p = VENDOR_SKILL_DIR / rel
        if not p.is_file():
            missing.append(rel)
            continue
        actual = hashlib.sha256(p.read_bytes()).hexdigest()
        if actual != sha:
            mismatches.append(rel)

    return {
        "ok": not missing and not mismatches,
        "skill": manifest["skill"],
        "version": manifest["version"],
        "checked_files": len(expected),
        "missing": missing,
        "mismatches": mismatches,
    }


def resolve_python() -> str:
    venv_py = REPO_ROOT / ".venv" / "bin" / "python"
    return str(venv_py) if venv_py.is_file() else sys.executable


def run_skillhub_validate(
    csv_path: Path,
    rule_pack_id: str | None = DEFAULT_RULE_PACK_ID,
    sandbox_root: Path | None = None,
) -> dict[str, Any]:
    """Execute unmodified vendor/dia-metric-anomaly-evidence-2026/scripts/validate_cli.py."""
    cli_script = VENDOR_SKILL_DIR / "scripts" / "validate_cli.py"
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONPATH"] = str(VENDOR_SKILL_DIR / "src")

    resolved_csv = csv_path.resolve()
    if sandbox_root is None:
        sandbox = REPO_ROOT if resolved_csv.is_relative_to(REPO_ROOT) else resolved_csv.parent
    else:
        sandbox = sandbox_root.resolve()

    cmd = [
        resolve_python(),
        str(cli_script),
        "--table",
        str(resolved_csv),
        "--sandbox-root",
        str(sandbox),
        "--format",
        "json",
    ]
    if rule_pack_id:
        cmd.extend(["--rule-pack", rule_pack_id])

    proc = subprocess.run(cmd, env=env, capture_output=True, text=True, check=False)
    stdout = proc.stdout.strip()
    if not stdout:
        return {
            "ok": False,
            "returncode": proc.returncode,
            "stderr": proc.stderr.strip(),
            "findings": [],
        }
    parsed = json.loads(stdout)
    parsed["returncode"] = proc.returncode
    return parsed


def summarize_sensor_stream(
    csv_path: Path,
    events_path: Path | None = None,
    level_shift_abs_threshold: float | None = None,
) -> dict[str, Any]:
    """Deterministically summarize contiguous dropout gaps, connected spikes, and pre/post gap shifts."""
    rows: list[dict[str, str]] = []
    with csv_path.open("r", encoding="utf-8") as f:
        for idx, row in enumerate(csv.DictReader(f)):
            row["_row_index"] = str(idx)
            rows.append(row)

    events_by_period: dict[str, dict[str, Any]] = {}
    if events_path and events_path.is_file():
        for line in events_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                ev = json.loads(line)
                events_by_period[str(ev["period"])] = ev

    numeric_points: list[tuple[int, str, float]] = []
    missing_indices: list[int] = []
    missing_periods: list[str] = []

    for i, r in enumerate(rows):
        raw = (r.get("value") or "").strip()
        try:
            val = float(raw)
            if val != val:  # NaN
                raise ValueError("nan")
            numeric_points.append((i, r["period"], val))
        except ValueError:
            missing_indices.append(i)
            missing_periods.append(r["period"])

    # Group contiguous missing indices into gap windows
    gap_windows: list[dict[str, Any]] = []
    if missing_indices:
        start = prev = missing_indices[0]
        for idx in missing_indices[1:]:
            if idx == prev + 1:
                prev = idx
            else:
                gap_windows.append({"start_row": start, "end_row": prev})
                start = prev = idx
        gap_windows.append({"start_row": start, "end_row": prev})

    # Enrich each gap window with pre-gap and post-gap medians
    vals_by_row = {i: v for i, _, v in numeric_points}
    enriched_gaps: list[dict[str, Any]] = []
    for gw in gap_windows:
        s, e = gw["start_row"], gw["end_row"]
        pre_vals = [vals_by_row[k] for k in range(max(0, s - 5), s) if k in vals_by_row]
        post_vals = [vals_by_row[k] for k in range(e + 1, min(len(rows), e + 6)) if k in vals_by_row]
        pre_med = round(statistics.median(pre_vals), 4) if pre_vals else None
        post_med = round(statistics.median(post_vals), 4) if post_vals else None
        shift = round(post_med - pre_med, 4) if (pre_med is not None and post_med is not None) else None
        statuses = sorted(
            {
                events_by_period.get(rows[k]["period"], {}).get("link_status", "MISSING")
                for k in range(s, e + 1)
            }
        )
        enriched_gaps.append(
            {
                "start_row": s,
                "end_row": e,
                "missing_count": e - s + 1,
                "start_period": rows[s]["period"],
                "end_period": rows[e]["period"],
                "pre_gap_median": pre_med,
                "post_gap_median": post_med,
                "level_shift_delta": shift,
                "link_statuses": statuses,
            }
        )

    # Connected adjacent jumps (excluding jumps across a dropout gap)
    max_connected_jump = 0.0
    max_jump_pair: dict[str, Any] | None = None
    for idx in range(1, len(numeric_points)):
        i0, p0, v0 = numeric_points[idx - 1]
        i1, p1, v1 = numeric_points[idx]
        if i1 == i0 + 1:
            jump = abs(v1 - v0)
            if jump > max_connected_jump:
                max_connected_jump = round(jump, 4)
                max_jump_pair = {"from_period": p0, "to_period": p1, "from_val": v0, "to_val": v1, "delta": round(v1 - v0, 4)}

    vals_only = [v for _, _, v in numeric_points]
    baseline_std = round(statistics.stdev(vals_only), 5) if len(vals_only) >= 2 else 0.0
    metric_name = rows[0]["metric"] if rows else "unknown"
    entity_name = rows[0]["entity_id"] if rows else "unknown"

    # Default shift threshold: barometer 0.12 hPa (~1m height), accel 0.8 m/s^2, else 3*IQR/fallback
    if level_shift_abs_threshold is None:
        if "baro" in metric_name or "hpa" in metric_name:
            level_shift_abs_threshold = 0.12
        elif "accel" in metric_name:
            level_shift_abs_threshold = 0.80
        else:
            level_shift_abs_threshold = 0.50

    has_significant_gap_shift = any(
        gw["level_shift_delta"] is not None and abs(gw["level_shift_delta"]) >= level_shift_abs_threshold
        for gw in enriched_gaps
    )

    return {
        "entity_id": entity_name,
        "metric": metric_name,
        "total_rows": len(rows),
        "connected_rows": len(numeric_points),
        "missing_rows": len(missing_indices),
        "missing_periods": missing_periods,
        "gap_windows": enriched_gaps,
        "has_dropout_gap": len(enriched_gaps) > 0,
        "has_significant_gap_shift": has_significant_gap_shift,
        "level_shift_abs_threshold": level_shift_abs_threshold,
        "min_value": min(vals_only) if vals_only else None,
        "max_value": max(vals_only) if vals_only else None,
        "median_value": round(statistics.median(vals_only), 4) if vals_only else None,
        "stdev_value": baseline_std,
        "max_connected_step_jump": max_connected_jump,
        "max_jump_pair": max_jump_pair,
    }
