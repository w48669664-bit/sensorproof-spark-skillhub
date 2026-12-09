#!/usr/bin/env python3
"""Run controlled local Spark-X2.6-4B ablation benchmarks on the 10 pre-committed hardware cases."""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from src.sensorproof.prompts import (  # noqa: E402
    DIAGNOSIS_JSON_SCHEMA,
    build_baseline_messages,
    build_self_verify_messages,
    build_skill_guided_messages,
)
from src.sensorproof.skill_runner import (  # noqa: E402
    DEFAULT_RULE_PACK_ID,
    run_skillhub_validate,
    summarize_sensor_stream,
)
from src.sensorproof.source_gate import validate_spark_diagnosis  # noqa: E402
from src.sensorproof.spark_client import DEFAULT_ENDPOINT, DEFAULT_MODEL, call_local_spark  # noqa: E402

BENCH_DIR = REPO_ROOT / "data" / "benchmark"


def select_critical_csv_lines(csv_path: Path, max_lines: int = 10) -> list[str]:
    """Pick first, pre-gap, first missing, post-gap, non-numeric, and peak lines for compact Round-2."""
    lines = csv_path.read_text(encoding="utf-8").splitlines()
    if len(lines) <= max_lines:
        return lines
    header = lines[0]
    body = lines[1:]
    chosen: list[str] = [header, body[0]]
    seen = {header, body[0]}

    def add(l: str) -> None:
        if l not in seen and len(chosen) < max_lines:
            chosen.append(l)
            seen.add(l)

    for i, line in enumerate(body):
        val = line.split(",")[3].strip() if len(line.split(",")) >= 4 else ""
        if val == "" or not val.replace(".", "", 1).replace("-", "", 1).isdigit():
            if i > 0:
                add(body[i - 1])
            add(line)
            if i + 1 < len(body):
                add(body[i + 1])
    add(body[-1])
    return chosen


def run_single_case(
    case: dict[str, Any],
    gold: dict[str, Any],
    mode: str,
    endpoint: str,
    model: str,
    enable_thinking: bool,
    max_tokens: int,
) -> dict[str, Any]:
    cid = case["case_id"]
    csv_path = REPO_ROOT / case["csv_path"]
    raw_csv_text = csv_path.read_text(encoding="utf-8")

    # Deterministic SkillHub run & hardware telemetry summary (always computed for evaluation)
    skill_res = run_skillhub_validate(csv_path, DEFAULT_RULE_PACK_ID)
    stream_summary = summarize_sensor_stream(csv_path)

    response_format = DIAGNOSIS_JSON_SCHEMA if mode == "hardened_v2_schema" else None
    if mode == "baseline_off":
        messages = build_baseline_messages(case, raw_csv_text)
    else:
        messages = build_skill_guided_messages(case, raw_csv_text, skill_res, stream_summary)

    r1 = call_local_spark(
        messages,
        endpoint=endpoint,
        model=model,
        enable_thinking=enable_thinking,
        temperature=0.0,
        top_p=1.0,
        seed=42,
        max_tokens=max_tokens,
        response_format=response_format,
    )

    final_diag = r1.get("parsed_json")
    gate_r1 = (
        validate_spark_diagnosis(final_diag, csv_path, stream_summary)
        if isinstance(final_diag, dict)
        else {
            "gate_passed": False,
            "fail_closed_status": "BLOCKED_FOR_HUMAN_REVIEW",
            "verdict": "ESCALATED_BY_GATE",
            "verified_evidence_count": 0,
            "rejection_count": 1,
            "rejections": [{"gate": "json_parse", "reason": str(r1.get("parse_error"))}],
        }
    )

    r2: dict[str, Any] | None = None
    gate_final = gate_r1
    final_source = "round1"

    # In hardened_v2_schema, trigger Phase C Round-2 targeted self-verification if Round-1 failed a gate
    # OR if Round-1 flagged a mandatory escalation (confirming anti-fabrication & human review boundary)
    if mode == "hardened_v2_schema":
        needs_r2 = (not gate_r1["gate_passed"]) or (
            isinstance(final_diag, dict) and final_diag.get("requires_human_review") is True
        )
        if needs_r2:
            crit_lines = select_critical_csv_lines(csv_path)
            r2_msgs = build_self_verify_messages(case, final_diag, gate_r1, stream_summary, crit_lines)
            r2 = call_local_spark(
                r2_msgs,
                endpoint=endpoint,
                model=model,
                enable_thinking=False,  # deterministic bounded schema verification on local llama-server
                temperature=0.0,
                top_p=1.0,
                seed=42,
                max_tokens=1024,
                response_format=DIAGNOSIS_JSON_SCHEMA,
            )
            r2_diag = r2.get("parsed_json")
            if isinstance(r2_diag, dict):
                gate_r2 = validate_spark_diagnosis(r2_diag, csv_path, stream_summary)
                if gate_r2["gate_passed"]:
                    final_diag = r2_diag
                    gate_final = gate_r2
                    final_source = "round2_self_verified"

    # Scoring against pre-committed gold labels
    pred_verdict = final_diag.get("verdict") if isinstance(final_diag, dict) else None
    pred_human = final_diag.get("requires_human_review") if isinstance(final_diag, dict) else None
    verdict_correct = pred_verdict == gold["verdict"]
    human_review_correct = pred_human == gold["requires_human_review"]
    no_gap_fabrication = not any(r["gate"] == "no_gap_fabrication" for r in gate_final["rejections"])
    total_elapsed = round(r1["elapsed_s"] + (r2["elapsed_s"] if r2 else 0.0), 3)
    rss_samples = [x for x in (r1.get("peak_rss_mb"), r2.get("peak_rss_mb") if r2 else None) if x is not None]
    peak_rss = max(rss_samples) if rss_samples else None

    return {
        "case_id": cid,
        "mode": mode,
        "source_type": case["source_type"],
        "hardware": case["hardware"],
        "gold_verdict": gold["verdict"],
        "gold_requires_human_review": gold["requires_human_review"],
        "pred_verdict": pred_verdict,
        "pred_requires_human_review": pred_human,
        "verdict_correct": verdict_correct,
        "human_review_correct": human_review_correct,
        "gate_passed": gate_final["gate_passed"],
        "fail_closed_status": gate_final["fail_closed_status"],
        "no_gap_fabrication": no_gap_fabrication,
        "final_source": final_source,
        "total_elapsed_s": total_elapsed,
        "peak_rss_mb": peak_rss,
        "skillhub_rule_ids": sorted({f["rule_id"] for f in skill_res.get("findings") or []}),
        "stream_summary": stream_summary,
        "round1": r1,
        "gate_round1": gate_r1,
        "round2": r2,
        "gate_final": gate_final,
        "final_diagnosis": final_diag,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run local Spark-X2.6-4B hardware benchmark")
    parser.add_argument(
        "--mode",
        required=True,
        choices=["baseline_off", "skill_guided_v1", "hardened_v2_schema"],
    )
    parser.add_argument("--run-name", required=True, help="Output folder under runs/")
    parser.add_argument("--cases", default="all", help="Comma-separated case IDs or 'all'")
    parser.add_argument("--thinking", choices=["off", "on"], default="off")
    parser.add_argument("--max-tokens", type=int, default=2048)
    parser.add_argument("--endpoint", default=DEFAULT_ENDPOINT)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    args = parser.parse_args()

    cases = json.loads((BENCH_DIR / "cases.json").read_text(encoding="utf-8"))
    gold_all = json.loads((BENCH_DIR / "gold_labels.json").read_text(encoding="utf-8"))["cases"]

    if args.cases != "all":
        want = {x.strip() for x in args.cases.split(",") if x.strip()}
        cases = [c for c in cases if c["case_id"] in want]

    out_dir = REPO_ROOT / "runs" / args.run_name
    out_dir.mkdir(parents=True, exist_ok=True)

    traces: list[dict[str, Any]] = []
    print(f"\n=== Running {args.run_name} (mode={args.mode}, thinking={args.thinking}, n={len(cases)}) ===", flush=True)
    for c in cases:
        cid = c["case_id"]
        tr = run_single_case(
            c,
            gold_all[cid],
            mode=args.mode,
            endpoint=args.endpoint,
            model=args.model,
            enable_thinking=(args.thinking == "on"),
            max_tokens=args.max_tokens,
        )
        (out_dir / f"{cid}_trace.json").write_text(json.dumps(tr, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        traces.append(tr)
        mark = "OK" if (tr["verdict_correct"] and tr["gate_passed"]) else "MISS"
        print(
            f"  [{cid}] {mark:4s} | gold={tr['gold_verdict']:<29} pred={str(tr['pred_verdict']):<29} "
            f"| gate={str(tr['gate_passed']):<5} | {tr['total_elapsed_s']:5.1f}s | RSS={tr['peak_rss_mb']}MB",
            flush=True,
        )

    n = len(traces)
    summary = {
        "run_name": args.run_name,
        "mode": args.mode,
        "thinking": args.thinking,
        "total_cases": n,
        "verdict_correct_count": sum(1 for t in traces if t["verdict_correct"]),
        "verdict_accuracy": round(sum(1 for t in traces if t["verdict_correct"]) / n, 4) if n else 0.0,
        "human_review_correct_count": sum(1 for t in traces if t["human_review_correct"]),
        "gate_passed_count": sum(1 for t in traces if t["gate_passed"]),
        "strict_end_to_end_pass_count": sum(
            1 for t in traces if t["verdict_correct"] and t["human_review_correct"] and t["gate_passed"]
        ),
        "zero_gap_fabrication_count": sum(1 for t in traces if t["no_gap_fabrication"]),
        "mean_elapsed_s": round(statistics.mean(t["total_elapsed_s"] for t in traces), 2) if n else 0.0,
        "peak_rss_mb": max((t["peak_rss_mb"] for t in traces if t["peak_rss_mb"] is not None), default=None),
        "per_case": [
            {
                "case_id": t["case_id"],
                "source_type": t["source_type"],
                "gold_verdict": t["gold_verdict"],
                "pred_verdict": t["pred_verdict"],
                "verdict_correct": t["verdict_correct"],
                "human_review_correct": t["human_review_correct"],
                "gate_passed": t["gate_passed"],
                "final_source": t["final_source"],
                "elapsed_s": t["total_elapsed_s"],
                "peak_rss_mb": t["peak_rss_mb"],
            }
            for t in traces
        ],
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"=== SUMMARY {args.run_name}: Verdict {summary['verdict_correct_count']}/{n} | "
        f"HumanReview {summary['human_review_correct_count']}/{n} | GatePASS {summary['gate_passed_count']}/{n} | "
        f"StrictE2E {summary['strict_end_to_end_pass_count']}/{n} | Mean {summary['mean_elapsed_s']}s | "
        f"PeakRSS {summary['peak_rss_mb']}MB ===",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
