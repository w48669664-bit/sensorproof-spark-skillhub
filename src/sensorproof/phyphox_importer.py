#!/usr/bin/env python3
"""Import unmodified phyphox exported CSV ZIPs onto a deterministic 1Hz wall-clock grid.

Reads official phyphox Export Data (CSV, Comma, decimal point) ZIP archives:
  - Raw Data.csv      (high-rate physical sensor readings + relative experiment time)
  - meta/time.csv     (official phyphox START / PAUSE wall-clock event log)
  - meta/device.csv   (official iPhone hardware metadata; PII fields redacted)

Produces:
  1. raw_events.jsonl  (1Hz wall-clock audit log with CONNECTED vs PAUSE_DROPOUT_GAP)
  2. sensor_table.csv  (unmodified SkillHub dia-metric-anomaly-evidence-2026 long CSV)
  3. device_meta.json  (redacted hardware & timing provenance + source ZIP SHA-256)
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import statistics
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

REDACT_KEYS = {"deviceName", "name", "hostname", "user", "owner", "serial", "udid"}


def _parse_float(val: str | None) -> float | None:
    if val is None:
        return None
    s = val.strip()
    if not s:
        return None
    try:
        x = float(s)
        return None if (math.isnan(x) or math.isinf(x)) else x
    except ValueError:
        return None


def _detect_sensor_column(headers: list[str]) -> tuple[str, str, str]:
    """Return (value_column_name, metric_id, unit) from phyphox Raw Data.csv headers."""
    lower_map = {h.lower(): h for h in headers}
    for h in headers:
        hl = h.lower()
        if "pressure" in hl or "hpa" in hl:
            return h, "barometer_hpa", "hPa"
    for h in headers:
        hl = h.lower()
        if "absolute acceleration" in hl or "abs" in hl and "accel" in hl:
            return h, "accel_abs_ms2", "m/s^2"
    # Fallback: if Acceleration x/y/z exist without absolute column, handle specially
    if any("acceleration x" in k for k in lower_map) and any("acceleration y" in k for k in lower_map):
        return "__COMPUTE_ACCEL_MAG__", "accel_abs_ms2", "m/s^2"
    # Otherwise pick the last numeric column
    return headers[-1], "sensor_reading", "raw"


def _parse_time_events(zf: zipfile.ZipFile) -> list[dict[str, Any]]:
    """Parse meta/time.csv containing phyphox START / PAUSE wall-clock events."""
    names = {n.lower(): n for n in zf.namelist()}
    key = names.get("meta/time.csv")
    if not key:
        return []
    text = zf.read(key).decode("utf-8-sig", errors="replace")
    events: list[dict[str, Any]] = []
    for row in csv.DictReader(io.StringIO(text)):
        ev = (row.get("event") or "").strip().upper()
        exp_t = _parse_float(row.get("experiment time"))
        sys_t = _parse_float(row.get("system time"))
        sys_str = (row.get("system time text") or "").strip()
        if ev and exp_t is not None and sys_t is not None:
            events.append(
                {
                    "event": ev,
                    "experiment_time_s": exp_t,
                    "system_time_epoch": sys_t,
                    "system_time_text": sys_str,
                }
            )
    return events


def _parse_device_meta(zf: zipfile.ZipFile) -> dict[str, str]:
    """Parse meta/device.csv with privacy redaction."""
    names = {n.lower(): n for n in zf.namelist()}
    key = names.get("meta/device.csv")
    if not key:
        return {}
    text = zf.read(key).decode("utf-8-sig", errors="replace")
    meta: dict[str, str] = {}
    for row in csv.DictReader(io.StringIO(text)):
        k = (row.get("property") or "").strip()
        v = (row.get("value") or "").strip()
        if not k:
            continue
        if any(rk in k.lower() for rk in REDACT_KEYS):
            meta[k] = "[REDACTED]"
        else:
            meta[k] = v
    return meta


def _build_segments(time_events: list[dict[str, Any]], max_exp_t: float) -> list[dict[str, float]]:
    """Convert START/PAUSE events into contiguous active recording segments."""
    segments: list[dict[str, float]] = []
    cur_start: dict[str, Any] | None = None
    for ev in time_events:
        if ev["event"] == "START":
            cur_start = ev
        elif ev["event"] == "PAUSE" and cur_start is not None:
            segments.append(
                {
                    "exp_start": cur_start["experiment_time_s"],
                    "exp_end": ev["experiment_time_s"],
                    "sys_start": cur_start["system_time_epoch"],
                    "sys_end": ev["system_time_epoch"],
                }
            )
            cur_start = None
    if cur_start is not None:
        dur = max(0.0, max_exp_t - cur_start["experiment_time_s"])
        segments.append(
            {
                "exp_start": cur_start["experiment_time_s"],
                "exp_end": max_exp_t,
                "sys_start": cur_start["system_time_epoch"],
                "sys_end": cur_start["system_time_epoch"] + dur,
            }
        )
    return segments


def _map_exp_time_to_epoch(exp_t: float, segments: list[dict[str, float]], fallback_epoch: float) -> float:
    if not segments:
        return fallback_epoch + exp_t
    for seg in segments:
        if seg["exp_start"] - 1e-4 <= exp_t <= seg["exp_end"] + 1e-4:
            return seg["sys_start"] + (exp_t - seg["exp_start"])
    # Nearest segment fallback
    nearest = min(segments, key=lambda s: min(abs(exp_t - s["exp_start"]), abs(exp_t - s["exp_end"])))
    return nearest["sys_start"] + (exp_t - nearest["exp_start"])


def import_phyphox_zip(
    zip_path: Path,
    out_dir: Path,
    case_id: str,
    entity_id: str = "iphone_sensor_01",
    agg_mode: str = "auto",
) -> dict[str, Any]:
    """Convert an unmodified phyphox ZIP into 1Hz raw_events.jsonl, sensor_table.csv, and device_meta.json."""
    zip_bytes = zip_path.read_bytes()
    zip_sha256 = hashlib.sha256(zip_bytes).hexdigest()

    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        names = {n.lower(): n for n in zf.namelist()}
        raw_key = names.get("raw data.csv")
        if not raw_key:
            csv_candidates = [n for n in zf.namelist() if n.lower().endswith(".csv") and not n.lower().startswith("meta/")]
            if not csv_candidates:
                raise FileNotFoundError(f"No sensor CSV found in {zip_path}")
            raw_key = csv_candidates[0]

        time_events = _parse_time_events(zf)
        device_meta = _parse_device_meta(zf)
        raw_text = zf.read(raw_key).decode("utf-8-sig", errors="replace")

    reader = csv.DictReader(io.StringIO(raw_text))
    headers = reader.fieldnames or []
    if len(headers) < 2:
        raise ValueError(f"Unexpected CSV headers in {zip_path}: {headers}")

    time_col = headers[0]
    val_col, metric, unit = _detect_sensor_column(headers)
    ax_col = next((h for h in headers if "acceleration x" in h.lower()), None)
    ay_col = next((h for h in headers if "acceleration y" in h.lower()), None)
    az_col = next((h for h in headers if "acceleration z" in h.lower()), None)

    raw_samples: list[tuple[float, float]] = []
    for row in reader:
        t = _parse_float(row.get(time_col))
        if t is None:
            continue
        if val_col == "__COMPUTE_ACCEL_MAG__" and ax_col and ay_col and az_col:
            ax, ay, az = _parse_float(row.get(ax_col)), _parse_float(row.get(ay_col)), _parse_float(row.get(az_col))
            if ax is None or ay is None or az is None:
                continue
            v = math.sqrt(ax * ax + ay * ay + az * az)
        else:
            v = _parse_float(row.get(val_col))
            if v is None:
                continue
        raw_samples.append((t, v))

    if not raw_samples:
        raise ValueError(f"No valid numeric sensor readings found in {zip_path}")

    max_exp_t = max(t for t, _ in raw_samples)
    segments = _build_segments(time_events, max_exp_t)
    fallback_epoch = datetime.now(timezone.utc).timestamp() - max_exp_t

    # Bucket samples by integer UTC second
    buckets: dict[int, list[float]] = {}
    for exp_t, val in raw_samples:
        ep = _map_exp_time_to_epoch(exp_t, segments, fallback_epoch)
        sec = int(math.floor(ep))
        buckets.setdefault(sec, []).append(val)

    min_sec = min(buckets)
    max_sec = max(buckets)

    # Choose aggregation: barometer -> median per 1s (noise-resistant), accel -> max per 1s (preserves knock spikes!)
    effective_agg = agg_mode
    if effective_agg == "auto":
        effective_agg = "max" if "accel" in metric else "median"

    out_dir.mkdir(parents=True, exist_ok=True)
    events_path = out_dir / "raw_events.jsonl"
    csv_path = out_dir / "sensor_table.csv"
    meta_path = out_dir / "device_meta.json"

    connected_count = 0
    dropout_count = 0
    valid_vals: list[float] = []

    with events_path.open("w", encoding="utf-8") as ef, csv_path.open("w", encoding="utf-8", newline="") as cf:
        writer = csv.writer(cf)
        writer.writerow(["entity_id", "period", "metric", "value"])

        for seq, sec in enumerate(range(min_sec, max_sec + 1)):
            dt = datetime.fromtimestamp(sec, tz=timezone.utc)
            period_iso = dt.strftime("%Y-%m-%dT%H:%M:%SZ")
            vals = buckets.get(sec)
            if vals:
                connected_count += 1
                if effective_agg == "max":
                    agg_val = round(max(vals), 4)
                else:
                    agg_val = round(statistics.median(vals), 4)
                valid_vals.append(agg_val)
                csv_val = f"{agg_val:.4f}"
                ev = {
                    "seq": seq,
                    "period": period_iso,
                    "elapsed_s": seq,
                    "entity_id": entity_id,
                    "metric": metric,
                    "unit": unit,
                    "link_status": "CONNECTED",
                    "raw_sample_count": len(vals),
                    "aggregation": effective_agg,
                    "value": agg_val,
                }
            else:
                dropout_count += 1
                csv_val = ""
                ev = {
                    "seq": seq,
                    "period": period_iso,
                    "elapsed_s": seq,
                    "entity_id": entity_id,
                    "metric": metric,
                    "unit": unit,
                    "link_status": "PAUSE_DROPOUT_GAP",
                    "raw_sample_count": 0,
                    "aggregation": effective_agg,
                    "value": None,
                }
            ef.write(json.dumps(ev, ensure_ascii=False) + "\n")
            writer.writerow([entity_id, period_iso, metric, csv_val])

    # Compute pause windows directly from meta/time.csv for provenance
    pause_windows: list[dict[str, Any]] = []
    for i in range(1, len(segments)):
        gap_s = round(segments[i]["sys_start"] - segments[i - 1]["sys_end"], 2)
        if gap_s > 0.5:
            pause_windows.append(
                {
                    "pause_start_utc": datetime.fromtimestamp(segments[i - 1]["sys_end"], tz=timezone.utc).strftime(
                        "%Y-%m-%dT%H:%M:%SZ"
                    ),
                    "resume_utc": datetime.fromtimestamp(segments[i]["sys_start"], tz=timezone.utc).strftime(
                        "%Y-%m-%dT%H:%M:%SZ"
                    ),
                    "duration_s": gap_s,
                }
            )

    meta = {
        "case_id": case_id,
        "entity_id": entity_id,
        "metric": metric,
        "unit": unit,
        "source_zip": zip_path.name,
        "source_zip_sha256": zip_sha256,
        "raw_csv_member": raw_key,
        "raw_sample_count": len(raw_samples),
        "aggregation": effective_agg,
        "total_1hz_ticks": max_sec - min_sec + 1,
        "connected_ticks": connected_count,
        "dropout_ticks": dropout_count,
        "official_phyphox_pause_windows": pause_windows,
        "device_meta_redacted": device_meta,
        "stats": {
            "min": min(valid_vals) if valid_vals else None,
            "max": max(valid_vals) if valid_vals else None,
            "median": round(statistics.median(valid_vals), 4) if valid_vals else None,
            "span": round(max(valid_vals) - min(valid_vals), 4) if len(valid_vals) >= 2 else None,
        },
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return meta


def main() -> int:
    parser = argparse.ArgumentParser(description="Import phyphox CSV ZIP to 1Hz SensorProof format")
    parser.add_argument("--zip", required=True, help="Path to phyphox exported ZIP")
    parser.add_argument("--case-id", required=True, help="Case ID, e.g. H01")
    parser.add_argument("--label", required=True, help="Case label, e.g. baseline_desk")
    parser.add_argument("--entity-id", default="iphone_baro_01", help="CSV entity_id")
    parser.add_argument("--out-root", default="data/captures", help="Output root directory")
    args = parser.parse_args()

    out_dir = Path(args.out_root) / f"{args.case_id}_{args.label}"
    meta = import_phyphox_zip(Path(args.zip), out_dir, args.case_id, args.entity_id)
    print(json.dumps(meta, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
