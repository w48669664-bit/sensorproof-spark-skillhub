#!/usr/bin/env python3
"""1Hz USB/LAN offline phyphox hardware sensor collector for SensorProof.

Polls a local iPhone running phyphox (Allow remote access) over USB Personal Hotspot
or local LAN with ZERO internet required. Writes:
  1. raw_events.jsonl  — full 1Hz heartbeat & USB disconnect audit trail
  2. sensor_table.csv  — unmodified SkillHub dia-metric-anomaly-evidence-2026 long CSV
  3. device_meta.json  — redacted hardware, Wi-Fi offline status, and capture stats
"""

from __future__ import annotations

import argparse
import csv
import json
import socket
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Preferred phyphox buffer candidates mapped to (metric_name, unit, time_buffer)
BUFFER_PREFERENCES: list[tuple[str, str, str, str]] = [
    ("p", "barometer_hpa", "hPa", "t"),
    ("pressure", "barometer_hpa", "hPa", "t"),
    ("acc", "accel_abs_ms2", "m/s^2", "acc_time"),
    ("accZ", "accel_z_ms2", "m/s^2", "acc_time"),
    ("mag", "magnetic_ut", "uT", "mag_time"),
    ("illum", "illuminance_lx", "lx", "t"),
    ("dB", "sound_db", "dB", "t"),
]


def detect_macos_network_state() -> dict[str, Any]:
    """Capture macOS Wi-Fi power state and active USB/bridge interfaces (PII-free)."""
    info: dict[str, Any] = {"wifi_power": "unknown", "iphone_usb_detected": False, "usb_interfaces": []}
    try:
        out = subprocess.check_output(
            ["networksetup", "-getairportpower", "en0"], text=True, stderr=subprocess.DEVNULL, timeout=3
        ).strip()
        info["wifi_power"] = out
    except Exception:
        pass

    try:
        usb = subprocess.check_output(
            ["system_profiler", "SPUSBDataType"], text=True, stderr=subprocess.DEVNULL, timeout=5
        )
        info["iphone_usb_detected"] = "iPhone" in usb
    except Exception:
        pass

    try:
        ports = subprocess.check_output(
            ["networksetup", "-listallhardwareports"], text=True, stderr=subprocess.DEVNULL, timeout=3
        )
        blocks = ports.split("\n\n")
        for b in blocks:
            if "iPhone USB" in b:
                for line in b.splitlines():
                    if line.startswith("Device:"):
                        info["usb_interfaces"].append(line.split(":", 1)[1].strip())
    except Exception:
        pass
    return info


def http_get_json(url: str, timeout_s: float = 0.85) -> tuple[dict[str, Any] | None, float, str | None]:
    """Fetch JSON from phyphox local server without proxies."""
    t0 = time.perf_counter()
    # Explicitly bypass any macOS HTTP proxy so local USB/LAN requests go direct
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(url, headers={"Accept": "application/json", "Cache-Control": "no-cache"})
    try:
        with opener.open(req, timeout=timeout_s) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return json.loads(raw), ms, None
    except urllib.error.URLError as exc:
        ms = round((time.perf_counter() - t0) * 1000.0, 2)
        reason = getattr(exc, "reason", exc)
        if isinstance(reason, socket.timeout) or "timed out" in str(reason).lower():
            return None, ms, "DISCONNECTED_TIMEOUT"
        return None, ms, f"DISCONNECTED_CONN_ERR:{type(reason).__name__}"
    except socket.timeout:
        ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return None, ms, "DISCONNECTED_TIMEOUT"
    except Exception as exc:
        ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return None, ms, f"DISCONNECTED_ERR:{type(exc).__name__}"


def probe_phyphox(base_url: str) -> dict[str, Any]:
    """Probe phyphox /config to discover experiment title and available buffers."""
    base = base_url.rstrip("/")
    cfg, ms, err = http_get_json(f"{base}/config", timeout_s=2.0)
    if err or not cfg:
        return {"ok": False, "url": base, "error": err or "empty_config", "http_ms": ms}

    buffers = [b.get("name") for b in cfg.get("buffers", []) if isinstance(b, dict) and b.get("name")]
    title = cfg.get("localTitle") or cfg.get("title") or "unknown_experiment"

    chosen = None
    for buf_key, metric_name, unit, t_key in BUFFER_PREFERENCES:
        if buf_key in buffers:
            chosen = {
                "value_buffer": buf_key,
                "time_buffer": t_key if t_key in buffers else (buffers[0] if buffers else None),
                "metric": metric_name,
                "unit": unit,
            }
            break
    if not chosen and buffers:
        chosen = {
            "value_buffer": buffers[-1],
            "time_buffer": buffers[0],
            "metric": f"sensor_{buffers[-1]}",
            "unit": "raw",
        }

    sample = None
    if chosen:
        q_keys = [chosen["value_buffer"]]
        if chosen["time_buffer"] and chosen["time_buffer"] != chosen["value_buffer"]:
            q_keys.append(chosen["time_buffer"])
        data, sample_ms, sample_err = http_get_json(f"{base}/get?{'&'.join(q_keys)}", timeout_s=2.0)
        sample = {"data": data, "http_ms": sample_ms, "error": sample_err}

    return {
        "ok": True,
        "url": base,
        "experiment_title": title,
        "available_buffers": buffers,
        "recommended": chosen,
        "sample": sample,
        "macos_network": detect_macos_network_state(),
    }


def extract_latest(payload: dict[str, Any], key: str | None) -> float | None:
    if not key or not payload:
        return None
    buf = payload.get("buffer", {}).get(key, {})
    arr = buf.get("buffer")
    if isinstance(arr, list) and arr:
        val = arr[-1]
        if isinstance(val, (int, float)):
            return float(val)
    return None


def capture_session(
    base_url: str,
    out_dir: Path,
    case_id: str,
    entity_id: str,
    metric: str,
    unit: str,
    value_buffer: str,
    time_buffer: str | None,
    duration_s: int,
    interval_s: float = 1.0,
    timeout_s: float = 0.8,
) -> dict[str, Any]:
    """Run fixed-grid 1Hz capture and write raw_events.jsonl, sensor_table.csv, device_meta.json."""
    base = base_url.rstrip("/")
    out_dir.mkdir(parents=True, exist_ok=True)
    events_path = out_dir / "raw_events.jsonl"
    csv_path = out_dir / "sensor_table.csv"
    meta_path = out_dir / "device_meta.json"

    q_keys = [value_buffer]
    if time_buffer and time_buffer != value_buffer:
        q_keys.append(time_buffer)
    query_url = f"{base}/get?{'&'.join(q_keys)}"

    net_start = detect_macos_network_state()
    start_wall = time.monotonic()
    start_utc = datetime.now(timezone.utc)
    ticks = max(1, int(round(duration_s / interval_s)))

    events: list[dict[str, Any]] = []
    valid_vals: list[float] = []
    last_phyphox_t: float | None = None
    stale_streak = 0

    print(
        f"\n[SensorProof] Capturing {case_id} ({entity_id} / {metric} [{unit}]) "
        f"for {duration_s}s @ {1.0/interval_s:.1f}Hz from {base}",
        flush=True,
    )
    print(f"[Network] {net_start['wifi_power']} | iPhone USB detected: {net_start['iphone_usb_detected']}", flush=True)
    print("-" * 78, flush=True)

    with events_path.open("w", encoding="utf-8") as ef, csv_path.open("w", encoding="utf-8", newline="") as cf:
        writer = csv.writer(cf)
        writer.writerow(["entity_id", "period", "metric", "value"])

        for seq in range(ticks):
            target_t = start_wall + seq * interval_s
            sleep_s = target_t - time.monotonic()
            if sleep_s > 0:
                time.sleep(sleep_s)

            now_utc = datetime.now(timezone.utc)
            period_iso = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
            elapsed = round(time.monotonic() - start_wall, 2)

            payload, http_ms, err = http_get_json(query_url, timeout_s=timeout_s)
            raw_val: float | None = None
            ph_t: float | None = None
            status = "CONNECTED"
            detail = ""

            if err or payload is None:
                status = err or "DISCONNECTED_UNKNOWN"
                detail = "no response from phyphox endpoint"
            else:
                measuring = payload.get("status", {}).get("measuring")
                raw_val = extract_latest(payload, value_buffer)
                ph_t = extract_latest(payload, time_buffer)
                if measuring is False:
                    status = "STALE_PAUSED"
                    raw_val = None
                    detail = "phyphox experiment paused on device"
                elif raw_val is None:
                    status = "MISSING_BUFFER_VALUE"
                    detail = f"buffer '{value_buffer}' empty"
                elif ph_t is not None and last_phyphox_t is not None and ph_t == last_phyphox_t:
                    stale_streak += 1
                    if stale_streak >= 2:
                        status = "STALE_FROZEN_BUFFER"
                        raw_val = None
                        detail = f"phyphox timestamp frozen at {ph_t}"
                else:
                    stale_streak = 0
                    last_phyphox_t = ph_t

            if status == "CONNECTED" and raw_val is not None:
                rounded = round(raw_val, 4)
                valid_vals.append(rounded)
                csv_val = f"{rounded:.4f}"
                badge = "CONNECTED   "
                val_disp = f"{rounded:10.4f} {unit}"
            else:
                csv_val = ""
                badge = "DROPOUT/GAP "
                val_disp = f"{'--':>10} ({status})"

            ev = {
                "seq": seq,
                "period": period_iso,
                "elapsed_s": elapsed,
                "entity_id": entity_id,
                "metric": metric,
                "unit": unit,
                "link_status": status,
                "http_ms": http_ms,
                "phyphox_t": ph_t,
                "value": round(raw_val, 4) if (status == "CONNECTED" and raw_val is not None) else None,
                "detail": detail,
            }
            events.append(ev)
            ef.write(json.dumps(ev, ensure_ascii=False) + "\n")
            ef.flush()
            writer.writerow([entity_id, period_iso, metric, csv_val])
            cf.flush()

            print(f"[{seq+1:02d}/{ticks:02d}] {period_iso} | {badge} | {val_disp:<28} | {http_ms:5.1f} ms", flush=True)

    net_end = detect_macos_network_state()
    connected_count = sum(1 for e in events if e["link_status"] == "CONNECTED")
    dropout_count = len(events) - connected_count
    meta = {
        "case_id": case_id,
        "entity_id": entity_id,
        "metric": metric,
        "unit": unit,
        "value_buffer": value_buffer,
        "time_buffer": time_buffer,
        "source_endpoint": base,
        "interval_s": interval_s,
        "requested_duration_s": duration_s,
        "total_ticks": len(events),
        "connected_ticks": connected_count,
        "dropout_ticks": dropout_count,
        "start_utc": start_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "end_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "stats": {
            "min": min(valid_vals) if valid_vals else None,
            "max": max(valid_vals) if valid_vals else None,
            "median": round(statistics.median(valid_vals), 4) if valid_vals else None,
            "span": round(max(valid_vals) - min(valid_vals), 4) if len(valid_vals) >= 2 else None,
        },
        "macos_network_start": net_start,
        "macos_network_end": net_end,
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("-" * 78)
    print(f"[DONE] Saved {len(events)} ticks ({connected_count} connected, {dropout_count} dropout) -> {out_dir}")
    return meta


def main() -> int:
    parser = argparse.ArgumentParser(description="1Hz USB/LAN offline phyphox collector")
    parser.add_argument("--url", required=True, help="Local phyphox URL, e.g. http://172.20.10.1:80")
    parser.add_argument("--probe", action="store_true", help="Probe phyphox buffers and exit")
    parser.add_argument("--case-id", default="H01", help="Capture case identifier")
    parser.add_argument("--label", default="capture", help="Short label for output folder")
    parser.add_argument("--entity-id", default="iphone_baro_01", help="CSV entity_id")
    parser.add_argument("--duration", type=int, default=40, help="Capture duration in seconds")
    parser.add_argument("--interval", type=float, default=1.0, help="Sampling interval in seconds")
    parser.add_argument("--buffer", default=None, help="Explicit phyphox value buffer name")
    parser.add_argument("--time-buffer", default=None, help="Explicit phyphox time buffer name")
    parser.add_argument("--metric", default=None, help="Override CSV metric name")
    parser.add_argument("--unit", default=None, help="Override physical unit label")
    parser.add_argument("--out-root", default="data/captures", help="Output directory root")
    args = parser.parse_args()

    probe = probe_phyphox(args.url)
    if args.probe:
        print(json.dumps(probe, ensure_ascii=False, indent=2))
        return 0 if probe.get("ok") else 1

    if not probe.get("ok"):
        print(f"ERROR: Could not reach phyphox at {args.url}: {probe.get('error')}", file=sys.stderr)
        return 1

    rec = probe.get("recommended") or {}
    val_buf = args.buffer or rec.get("value_buffer") or "p"
    t_buf = args.time_buffer or rec.get("time_buffer")
    metric = args.metric or rec.get("metric") or f"sensor_{val_buf}"
    unit = args.unit or rec.get("unit") or "raw"

    out_dir = Path(args.out_root) / f"{args.case_id}_{args.label}"
    capture_session(
        base_url=args.url,
        out_dir=out_dir,
        case_id=args.case_id,
        entity_id=args.entity_id,
        metric=metric,
        unit=unit,
        value_buffer=val_buf,
        time_buffer=t_buf,
        duration_s=args.duration,
        interval_s=args.interval,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
