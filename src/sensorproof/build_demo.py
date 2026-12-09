#!/usr/bin/env python3
"""Build self-contained interactive SensorProof HTML hardware workbench (demo/index.html)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from src.sensorproof.skill_runner import DEFAULT_RULE_PACK_ID, run_skillhub_validate  # noqa: E402

BENCH_DIR = REPO_ROOT / "data" / "benchmark"
RUNS_DIR = REPO_ROOT / "runs"
DEMO_DIR = REPO_ROOT / "demo"


def load_json_if_exists(path: Path) -> Any:
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return None


def collect_demo_payload() -> dict[str, Any]:
    cases = json.loads((BENCH_DIR / "cases.json").read_text(encoding="utf-8"))
    gold = json.loads((BENCH_DIR / "gold_labels.json").read_text(encoding="utf-8"))

    run_names = ["baseline_off", "skill_guided_v1", "hardened_v2_schema", "hardened_v2_1_full"]
    summaries: dict[str, Any] = {}
    traces_by_run: dict[str, dict[str, Any]] = {}

    for rn in run_names:
        s = load_json_if_exists(RUNS_DIR / rn / "summary.json")
        if s:
            summaries[rn] = s
        traces_by_run[rn] = {}
        for c in cases:
            tr = load_json_if_exists(RUNS_DIR / rn / f"{c['case_id']}_trace.json")
            if tr:
                traces_by_run[rn][c["case_id"]] = tr

    ablation_think = load_json_if_exists(RUNS_DIR / "ablation_thinking_h04" / "H04_trace.json")

    enriched_cases: list[dict[str, Any]] = []
    for c in cases:
        cid = c["case_id"]
        csv_path = REPO_ROOT / c["csv_path"]
        raw_csv_lines = csv_path.read_text(encoding="utf-8").splitlines()
        skill_res = run_skillhub_validate(csv_path, DEFAULT_RULE_PACK_ID)
        primary_trace = (
            traces_by_run.get("hardened_v2_1_full", {}).get(cid)
            or traces_by_run.get("hardened_v2_schema", {}).get(cid)
            or traces_by_run.get("skill_guided_v1", {}).get(cid)
            or traces_by_run.get("baseline_off", {}).get(cid)
        )
        enriched_cases.append(
            {
                **c,
                "gold": gold["cases"][cid],
                "raw_csv_lines": raw_csv_lines,
                "skillhub_report_md": skill_res.get("report_markdown", ""),
                "skillhub_disclaimer": skill_res.get("disclaimer", ""),
                "skillhub_rule_counts": {
                    rid: sum(1 for f in (skill_res.get("findings") or []) if f["rule_id"] == rid)
                    for rid in sorted({f["rule_id"] for f in (skill_res.get("findings") or [])})
                },
                "primary_trace": primary_trace,
                "baseline_trace": traces_by_run.get("baseline_off", {}).get(cid),
                "v1_trace": traces_by_run.get("skill_guided_v1", {}).get(cid),
                "v2_trace": traces_by_run.get("hardened_v2_schema", {}).get(cid),
                "v2_1_trace": traces_by_run.get("hardened_v2_1_full", {}).get(cid),
            }
        )

    photos = []
    photo_specs = [
        ("photos/02_physical_iphone_holding_barometer.jpg", "Physical Apple iPhone18,1 displaying real phyphox barometer curve (1025.4 → 1025.9 hPa across 4 red pause markers)"),
        ("photos/01_iphone_phyphox_barometer_curve.jpg", "Native iPhone phyphox Barometer capture (Upstairs 1025.38 hPa → 239.5s Pause → Downstairs 1025.91 hPa → Continuous -0.19 hPa Lift → 26.4s Stationary Dropout)"),
        ("photos/03_iphone_phyphox_accel_knocks.jpg", "Native iPhone phyphox 100Hz 3-Axis Accelerometer capture (3 physical desk knocks peaking at 11.21 m/s² + 14.9s stationary pause)"),
        ("photos/04_mac_offline_workbench_live.jpg", "MacBook M4 running offline (Wi-Fi OFF) with local Spark-X2.6-4B and SensorProof workbench"),
    ]
    for rel, caption in photo_specs:
        if (DEMO_DIR / rel).is_file():
            photos.append({"src": rel, "caption": caption})

    return {
        "project": "SensorProof · 物理传感器断流与真异常验真台",
        "pre_commit_sha": "fd75fe6",
        "raw_provenance": gold["raw_hardware_provenance"],
        "summaries": summaries,
        "ablation_thinking_h04": ablation_think,
        "cases": enriched_cases,
        "photos": photos,
    }


HTML_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>SensorProof · On-Device Hardware Dropout vs Physical Anomaly Workbench</title>
<style>
:root{--bg:#0b111e;--panel:#111a2c;--panel2:#162238;--line:#23324d;--fg:#f1f5f9;--muted:#94a3b8;--green:#34d399;--amber:#f59e0b;--red:#f87171;--blue:#38bdf8;--violet:#a78bfa}
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:-apple-system,BlinkMacSystemFont,'Inter','SF Pro Text','Segoe UI',sans-serif;background:var(--bg);color:var(--fg);line-height:1.5}
.top{background:linear-gradient(135deg,#0f172a 0%,#12263a 60%,#0d2e2a 100%);border-bottom:1px solid var(--line);padding:18px 28px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px}
.brand h1{font-size:21px;font-weight:800;letter-spacing:-.02em}
.brand h1 span{color:var(--green)}
.brand p{font-size:13px;color:var(--muted);margin-top:2px}
.badges{display:flex;flex-wrap:wrap;gap:8px}
.badge{font-size:11.5px;font-weight:600;padding:5px 10px;border-radius:999px;background:rgba(15,23,42,.7);border:1px solid var(--line);color:#cbd5e1}
.badge.ok{border-color:rgba(52,211,153,.45);color:var(--green)}
.badge.warn{border-color:rgba(245,158,11,.45);color:#fcd34d}
.nav{display:flex;gap:8px;padding:12px 28px;background:#0d1424;border-bottom:1px solid var(--line);flex-wrap:wrap}
.tab{background:transparent;border:1px solid var(--line);color:var(--muted);padding:8px 14px;border-radius:10px;cursor:pointer;font-size:13px;font-weight:600;transition:.15s}
.tab.active{background:var(--panel2);border-color:var(--green);color:var(--fg)}
.wrap{max-width:1460px;margin:0 auto;padding:20px 28px 40px}
.view{display:none}.view.active{display:block}
.casebar{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:16px}
.cbtn{background:var(--panel);border:1px solid var(--line);color:#cbd5e1;padding:7px 11px;border-radius:10px;cursor:pointer;font-size:12px;font-weight:600;display:flex;align-items:center;gap:6px}
.cbtn.active{border-color:var(--blue);background:#162944;color:#fff}
.dot{width:8px;height:8px;border-radius:50%;display:inline-block}
.dot.NORMAL{background:var(--green)}.dot.TRUE_PHYSICAL_EVENT{background:var(--blue)}.dot.SENSOR_DROPOUT_GAP{background:var(--amber)}.dot.GAP_PLUS_LEVEL_SHIFT_ESCALATE,.dot.INSTRUMENT_FAULT_ESCALATE{background:var(--red)}
.pill{display:inline-block;padding:3px 9px;border-radius:999px;font-size:11.5px;font-weight:700;letter-spacing:.02em}
.pill.NORMAL{background:rgba(52,211,153,.15);color:var(--green);border:1px solid rgba(52,211,153,.4)}
.pill.TRUE_PHYSICAL_EVENT{background:rgba(56,189,248,.15);color:var(--blue);border:1px solid rgba(56,189,248,.4)}
.pill.SENSOR_DROPOUT_GAP{background:rgba(245,158,11,.15);color:#fcd34d;border:1px solid rgba(245,158,11,.4)}
.pill.GAP_PLUS_LEVEL_SHIFT_ESCALATE,.pill.INSTRUMENT_FAULT_ESCALATE,.pill.BLOCKED{background:rgba(248,113,113,.15);color:var(--red);border:1px solid rgba(248,113,113,.45)}
.card{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:16px 18px;margin-bottom:16px}
.card h2{font-size:15px;font-weight:700;margin-bottom:10px;display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap}
.grid2{display:grid;grid-template-columns:1.05fr 1fr;gap:16px}
@media(max-width:1024px){.grid2{grid-template-columns:1fr}}
.chartbox{background:#09101d;border:1px solid var(--line);border-radius:12px;padding:10px 12px;overflow-x:auto}
.csvbox{background:#09101d;border:1px solid var(--line);border-radius:10px;max-height:430px;overflow-y:auto;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px;line-height:1.65;padding:10px 0}
.csvline{padding:1px 12px;white-space:pre;display:flex;gap:10px}
.csvline .ln{color:#475569;min-width:26px;text-align:right;user-select:none}
.csvline.missing{background:rgba(248,113,113,.09);color:#fca5a5}
.csvline.hl{background:rgba(245,158,11,.28)!important;color:#fef08a!important;font-weight:700;border-left:3px solid var(--amber)}
.evitem{background:var(--panel2);border:1px solid var(--line);border-radius:10px;padding:10px 12px;margin-bottom:8px;cursor:pointer;transition:.15s}
.evitem:hover{border-color:var(--amber)}
.evitem code{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:11.5px;color:#e2e8f0;word-break:break-all}
.kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin-bottom:16px}
@media(max-width:900px){.kpis{grid-template-columns:repeat(2,1fr)}}
.kpi{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:14px 16px}
.kpi .k{font-size:11.5px;color:var(--muted);text-transform:uppercase;letter-spacing:.06em}
.kpi .v{font-size:24px;font-weight:800;margin-top:4px;font-variant-numeric:tabular-nums}
.kpi .s{font-size:12px;color:var(--muted);margin-top:2px}
table{width:100%;border-collapse:collapse;font-size:13px}
th,td{padding:9px 10px;border-bottom:1px solid var(--line);text-align:left}
th{color:var(--muted);font-weight:600;font-size:12px}
td.r,th.r{text-align:right;font-variant-numeric:tabular-nums}
.pre{background:#09101d;border:1px solid var(--line);border-radius:10px;padding:12px;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:11.5px;max-height:240px;overflow:auto;white-space:pre-wrap;color:#cbd5e1}
.signoff{display:flex;flex-direction:column;gap:8px;margin-top:10px;padding-top:10px;border-top:1px dashed var(--line)}
.signoff textarea{background:#09101d;border:1px solid var(--line);border-radius:8px;color:var(--fg);padding:8px 10px;font-size:12.5px;resize:vertical;min-height:58px}
.sbtns{display:flex;gap:8px;flex-wrap:wrap}
.sbtn{padding:7px 12px;border-radius:8px;border:1px solid var(--line);background:var(--panel2);color:var(--fg);font-size:12px;font-weight:700;cursor:pointer}
.sbtn.ok{border-color:var(--green);color:var(--green)}.sbtn.esc{border-color:var(--red);color:var(--red)}
.photos{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:16px}
.photo-card{background:var(--panel);border:1px solid var(--line);border-radius:14px;overflow:hidden}
.photo-card img{width:100%;height:300px;object-fit:contain;background:#070c16;display:block}
.photo-card .cap{padding:12px 14px;font-size:12.5px;color:#cbd5e1;border-top:1px solid var(--line)}
</style>
</head>
<body>
<div class="top">
  <div class="brand">
    <h1>Sensor<span>Proof</span> · On-Device Hardware Dropout vs Physical Anomaly Workbench</h1>
    <p>Apple iPhone18,1 (phyphox 1.3.0) + SkillHub <code>global/dia-metric-anomaly-evidence-2026</code> v2.0.1 + Local <code>Spark-X2.6-4B-Q4_K_M</code> (Apple M4 Offline)</p>
  </div>
  <div class="badges">
    <span class="badge ok">7 Real iPhone18,1 Captures + 3 Edge Cases</span>
    <span class="badge warn">Pre-Commit Gold SHA: fd75fe6</span>
    <span class="badge">Zero Cloud · 100% Local Metal GPU</span>
  </div>
</div>

<div class="nav">
  <button class="tab active" data-view="workbench">1. Hardware Audit Workbench</button>
  <button class="tab" data-view="ablation">2. 10-Case Controlled Ablation</button>
  <button class="tab" data-view="hardware">3. Real Hardware Photos &amp; Provenance</button>
  <button class="tab" data-view="skillhub">4. Unmodified SkillHub Report</button>
</div>

<div class="wrap">
  <div id="view-workbench" class="view active">
    <div id="casebar" class="casebar"></div>
    <div id="case-header" class="card"></div>
    <div class="card">
      <h2>Physical Time-Series Telemetry (Unobserved Gaps Shaded — Zero Fake Line Interpolation) <span id="chart-meta" style="font-size:12px;color:var(--muted)"></span></h2>
      <div id="chart-container" class="chartbox"></div>
    </div>
    <div class="grid2">
      <div class="card">
        <h2>Raw Verbatim Sensor CSV <span style="font-size:12px;color:var(--muted)">Click any Spark evidence row on the right to highlight source</span></h2>
        <div id="csv-viewer" class="csvbox"></div>
      </div>
      <div>
        <div class="card" id="verdict-card"></div>
        <div class="card">
          <h2>Raw Local Spark-X2.6-4B Trace &amp; Fail-Closed Gate</h2>
          <div id="trace-meta" style="font-size:12px;color:var(--muted);margin-bottom:8px"></div>
          <div id="raw-trace" class="pre"></div>
        </div>
      </div>
    </div>
  </div>

  <div id="view-ablation" class="view">
    <div id="ablation-kpis" class="kpis"></div>
    <div class="card">
      <h2>3-Way Controlled Ablation Comparison (10 Pre-Committed Cases · Local Apple M4 Spark-X2.6-4B)</h2>
      <div id="ablation-summary-table"></div>
    </div>
    <div class="card">
      <h2>Per-Case Breakdown (Baseline vs SkillHub v1 vs Hardened GBNF v2)</h2>
      <div id="ablation-per-case"></div>
    </div>
  </div>

  <div id="view-hardware" class="view">
    <div class="card">
      <h2>Physical Hardware Data Path &amp; Real Engineering Findings</h2>
      <div style="font-size:13.5px;color:#cbd5e1;display:grid;gap:8px">
        <p><strong>Data Path:</strong> Apple iPhone18,1 (CoreMotion CMAltimeter Barometer ~0.97 Hz &amp; 3-Axis Accelerometer 100 Hz via <code>phyphox 1.3.0</code>) → Exported Official CSV + <code>meta/time.csv</code> (wall-clock START/PAUSE events) → AirDrop P2P Local Transfer (Zero Cloud) → MacBook M4 Offline (<code>dia-metric-anomaly-evidence-2026</code> v2.0.1 + <code>llama.cpp b12359</code> + <code>Spark-X2.6-4B-Q4_K_M</code>).</p>
        <p><strong>Real Hardware Catch #1 — iOS CMAltimeter <code>-0.53s</code> Post-Resume Buffer Offset:</strong> Across all 4 real pause boundaries in <code>barometer_20261209/Raw Data.csv</code>, the first resumed CoreMotion sample carries a <code>-0.53s</code> timestamp offset relative to <code>meta/time.csv</code>'s START marker, causing naive plots to draw a false vertical spike across the pause line. SensorProof aligns samples using this measured offset and shades the true unobserved pause window.</p>
        <p><strong>Real Hardware Catch #2 — <code>0.97 Hz (1.031s)</code> Beat-Aliasing &amp; SkillHub <code>TS_GAP &gt; 1h</code> Boundary:</strong> iPhone's barometer fires every <code>1.031s</code>, so a naive 1.0s grid creates phantom single-second empty slots every 32s; a 2.0s grid eliminates false dropouts completely. Meanwhile, unmodified SkillHub <code>detectors.py:208</code> hardcodes <code>expected * 1.5 + 1 hour</code> for <code>TS_GAP</code>, so SensorProof combines fixed-grid <code>DQ_MISSING_VALUE</code> slots with Spark physical calibration.</p>
      </div>
    </div>
    <div id="photos-grid" class="photos"></div>
  </div>

  <div id="view-skillhub" class="view">
    <div class="card">
      <h2>Unmodified SkillHub <code>global/dia-metric-anomaly-evidence-2026</code> v2.0.1 Output <span id="sh-case-label" style="font-size:12px;color:var(--green)"></span></h2>
      <div id="skillhub-md" class="pre" style="max-height:560px"></div>
    </div>
  </div>
</div>

<script>
const DATA = __DEMO_DATA__;
let activeCaseId = DATA.cases.find(c => c.case_id === "H04")?.case_id || DATA.cases[0].case_id;
const signoffs = {};

document.querySelectorAll(".tab").forEach(btn => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach(b => b.classList.remove("active"));
    document.querySelectorAll(".view").forEach(v => v.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById("view-" + btn.dataset.view).classList.add("active");
  });
});

function esc(s){return String(s??"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;")}

function renderCaseBar(){
  const bar = document.getElementById("casebar");
  bar.innerHTML = DATA.cases.map(c => {
    const tr = c.primary_trace;
    const v = tr?.pred_verdict || c.gold.verdict;
    const tag = c.source_type === "real_hardware_capture" ? "REAL" : "EDGE";
    return `<button class="cbtn ${c.case_id===activeCaseId?'active':''}" onclick="selectCase('${c.case_id}')">
      <span class="dot ${v}"></span><strong>${c.case_id}</strong> <span style="opacity:.7">${tag}</span>
    </button>`;
  }).join("");
}

function renderChart(c){
  const lines = c.raw_csv_lines.slice(1);
  const pts = lines.map((l, idx) => {
    const parts = l.split(",");
    const val = parts[3] === "" || isNaN(Number(parts[3])) ? null : Number(parts[3]);
    return { idx, period: parts[1] || "", val };
  });
  const valid = pts.filter(p => p.val !== null);
  const minV = Math.min(...valid.map(p => p.val));
  const maxV = Math.max(...valid.map(p => p.val));
  const pad = Math.max((maxV - minV) * 0.18, c.sensor_unit === "hPa" ? 0.04 : 0.15);
  const y0 = minV - pad, y1 = maxV + pad;
  const W = 1120, H = 220, ML = 76, MR = 24, MT = 18, MB = 32;
  const xPos = i => ML + (pts.length <= 1 ? 0 : (i / (pts.length - 1)) * (W - ML - MR));
  const yPos = v => MT + ((y1 - v) / (y1 - y0)) * (H - MT - MB);

  // Shaded dropout gap bands
  let gapRects = "";
  let inGap = false, gs = 0;
  pts.forEach((p, i) => {
    if (p.val === null && !inGap){ inGap = true; gs = i; }
    if ((p.val !== null || i === pts.length - 1) && inGap){
      const ge = p.val === null ? i : i - 1;
      const xA = Math.max(ML, xPos(Math.max(0, gs - 0.4)));
      const xB = Math.min(W - MR, xPos(Math.min(pts.length - 1, ge + 0.4)));
      gapRects += `<rect x="${xA.toFixed(1)}" y="${MT}" width="${Math.max(6, xB - xA).toFixed(1)}" height="${H-MT-MB}" fill="rgba(248,113,113,0.18)" stroke="rgba(248,113,113,0.45)" stroke-dasharray="4 3"/>`;
      gapRects += `<text x="${((xA+xB)/2).toFixed(1)}" y="${MT+16}" fill="#fca5a5" font-size="11" font-weight="700" text-anchor="middle">DROPOUT GAP (${ge-gs+1} ticks)</text>`;
      inGap = false;
    }
  });

  // Separate polyline per contiguous connected segment (NEVER interpolate across gaps!)
  let segPaths = "", seg = [];
  pts.forEach((p, i) => {
    if (p.val !== null){ seg.push(`${xPos(i).toFixed(1)},${yPos(p.val).toFixed(1)}`); }
    else if (seg.length){
      segPaths += `<polyline fill="none" stroke="#38bdf8" stroke-width="2.6" points="${seg.join(' ')}" />`;
      seg = [];
    }
  });
  if (seg.length) segPaths += `<polyline fill="none" stroke="#38bdf8" stroke-width="2.6" points="${seg.join(' ')}" />`;

  const dots = valid.map(p => `<circle cx="${xPos(p.idx).toFixed(1)}" cy="${yPos(p.val).toFixed(1)}" r="3.2" fill="#34d399"><title>${p.period}: ${p.val} ${c.sensor_unit}</title></circle>`).join("");
  const yTicks = [y0, (y0+y1)/2, y1].map(v => `<line x1="${ML}" y1="${yPos(v).toFixed(1)}" x2="${W-MR}" y2="${yPos(v).toFixed(1)}" stroke="#1e293b"/><text x="${ML-8}" y="${(yPos(v)+4).toFixed(1)}" fill="#94a3b8" font-size="11" text-anchor="end">${v.toFixed(2)}</text>`).join("");

  document.getElementById("chart-meta").textContent = `Min ${minV.toFixed(4)} · Max ${maxV.toFixed(4)} · Span ${(maxV-minV).toFixed(4)} ${c.sensor_unit} · Missing ${pts.length - valid.length}/${pts.length}`;
  document.getElementById("chart-container").innerHTML = `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto;display:block">${yTicks}${gapRects}${segPaths}${dots}<text x="${ML}" y="${H-8}" fill="#94a3b8" font-size="11">${esc(pts[0]?.period||"")}</text><text x="${W-MR}" y="${H-8}" fill="#94a3b8" font-size="11" text-anchor="end">${esc(pts[pts.length-1]?.period||"")}</text></svg>`;
}

function highlightCsv(quote){
  document.querySelectorAll(".csvline").forEach(el => {
    const match = quote && el.dataset.raw === quote;
    el.classList.toggle("hl", match);
    if (match) el.scrollIntoView({ behavior: "smooth", block: "center" });
  });
}

function saveSignoff(cid, decision){
  const note = document.getElementById("signoff-note").value.trim();
  if (!note){ alert("Please enter a non-empty engineer verification note before recording sign-off."); return; }
  signoffs[cid] = { decision, note, ts: new Date().toISOString() };
  renderCase(cid);
}

function renderCase(cid){
  activeCaseId = cid;
  renderCaseBar();
  const c = DATA.cases.find(x => x.case_id === cid);
  const tr = c.primary_trace;
  const diag = tr?.final_diagnosis || {};
  const gate = tr?.gate_final || {};
  const verdict = tr?.pred_verdict || c.gold.verdict;
  const srcBadge = c.source_type === "real_hardware_capture"
    ? `<span class="badge ok">REAL iPhone18,1 Capture</span>`
    : `<span class="badge warn">Calibrated Edge Fixture</span>`;

  document.getElementById("case-header").innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px;flex-wrap:wrap">
      <div>
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:6px">
          <strong style="font-size:17px">${esc(c.case_id)} — ${esc(c.title)}</strong>
          ${srcBadge}
          <span class="pill ${verdict}">${esc(verdict)}</span>
        </div>
        <div style="font-size:13px;color:var(--muted)">${esc(c.physical_context)}</div>
      </div>
      <div style="text-align:right;font-size:12px;color:var(--muted)">
        <div>Gold Verdict: <strong style="color:#fff">${esc(c.gold.verdict)}</strong></div>
        <div>SkillHub Rules: <code>${esc((c.gold.expected_skillhub_rules||[]).join(", ") || "NONE")}</code></div>
      </div>
    </div>`;

  renderChart(c);

  const csvBox = document.getElementById("csv-viewer");
  csvBox.innerHTML = c.raw_csv_lines.map((line, i) => {
    const isMiss = i > 0 && (line.endsWith(",") || line.includes("CRC_ERR"));
    return `<div class="csvline ${isMiss?'missing':''}" data-raw="${esc(line)}"><span class="ln">${i}</span><span>${esc(line)}</span></div>`;
  }).join("");

  const evHtml = (diag.evidence || []).map((ev, i) => `
    <div class="evitem" onclick="highlightCsv(${JSON.stringify(ev.quote||'')})">
      <div style="display:flex;justify-content:space-between;font-size:12px;margin-bottom:4px">
        <span><strong>Evidence #${i+1}</strong> · <code>${esc(ev.period)}</code></span>
        <span style="color:${ev.value_text==='MISSING'?'#fca5a5':'#34d399'};font-weight:700">${esc(ev.value_text)}</span>
      </div>
      <code>${esc(ev.quote)}</code>
    </div>`).join("");

  const so = signoffs[cid];
  const soHtml = so
    ? `<div style="padding:10px;border-radius:8px;background:rgba(52,211,153,.12);border:1px solid rgba(52,211,153,.4);font-size:12.5px">
        <strong>Recorded Human Decision: ${esc(so.decision)}</strong><br/>Note: ${esc(so.note)}<br/><span style="color:var(--muted)">${esc(so.ts)}</span>
       </div>`
    : `<div class="signoff">
        <div style="font-size:12px;color:var(--muted)"><strong>Human Hardware Auditor Sign-Off</strong> (Nothing auto-approved — mandatory non-empty note)</div>
        <textarea id="signoff-note" placeholder="e.g., Confirmed 239.5s pause gap with +0.54 hPa shift matches physical walk downstairs; do not interpolate missing interval."></textarea>
        <div class="sbtns">
          <button class="sbtn ok" onclick="saveSignoff('${cid}','CONFIRMED_VERIFIED')">Confirm Verified</button>
          <button class="sbtn esc" onclick="saveSignoff('${cid}','ESCALATED_FIELD_INSPECTION')">Escalate Field Check</button>
        </div>
       </div>`;

  document.getElementById("verdict-card").innerHTML = `
    <h2>Local Spark-X2.6-4B Diagnosis <span class="pill ${gate.gate_passed?'NORMAL':'BLOCKED'}">${gate.gate_passed?'GATE PASS · DELIVERABLE':'FAIL-CLOSED BLOCKED'}</span></h2>
    <p style="font-size:13px;color:#e2e8f0;margin-bottom:8px">${esc(diag.summary || "No diagnosis yet.")}</p>
    <p style="font-size:12px;color:#fcd34d;margin-bottom:12px"><strong>Gap Handling:</strong> ${esc(diag.gap_handling_note || "—")}</p>
    <div style="font-size:12px;color:var(--muted);margin-bottom:6px">Verified Verbatim Evidence (${gate.verified_evidence_count ?? 0}) — click to highlight CSV source:</div>
    ${evHtml || '<div style="color:var(--muted);font-size:12px">No verified evidence items.</div>'}
    ${soHtml}`;

  document.getElementById("trace-meta").textContent = tr
    ? `Mode: ${tr.mode} (${tr.final_source}) · Elapsed: ${tr.total_elapsed_s}s · Peak llama-server RSS: ${tr.peak_rss_mb ?? 'N/A'} MB · Rejections: ${gate.rejection_count ?? 0}`
    : "No trace loaded.";
  document.getElementById("raw-trace").textContent = tr ? (tr.round1?.raw_content || JSON.stringify(tr.final_diagnosis, null, 2)) : "";
  document.getElementById("sh-case-label").textContent = `${c.case_id} (${c.title})`;
  document.getElementById("skillhub-md").textContent = c.skillhub_report_md || "";
  if (diag.evidence?.[0]?.quote) highlightCsv(diag.evidence[0].quote);
}

function renderAblation(){
  const sBase = DATA.summaries.baseline_off;
  const sV1 = DATA.summaries.skill_guided_v1;
  const sV2 = DATA.summaries.hardened_v2_schema;
  const sV21 = DATA.summaries.hardened_v2_1_full;
  const best = sV21 || sV2 || sV1 || sBase;
  document.getElementById("ablation-kpis").innerHTML = best ? `
    <div class="kpi"><div class="k">Strict End-to-End Pass</div><div class="v" style="color:var(--green)">${best.strict_end_to_end_pass_count}/${best.total_cases}</div><div class="s">Baseline: ${sBase?.strict_end_to_end_pass_count ?? '—'}/${sBase?.total_cases ?? 10}</div></div>
    <div class="kpi"><div class="k">Verdict Accuracy</div><div class="v" style="color:var(--blue)">${Math.round(best.verdict_accuracy*100)}%</div><div class="s">${best.verdict_correct_count}/${best.total_cases} (Baseline ${sBase ? Math.round(sBase.verdict_accuracy*100)+'%' : '—'})</div></div>
    <div class="kpi"><div class="k">Zero Gap Fabrication</div><div class="v" style="color:#fcd34d">${best.zero_gap_fabrication_count}/${best.total_cases}</div><div class="s">Fail-Closed Gate PASS: ${best.gate_passed_count}/${best.total_cases}</div></div>
    <div class="kpi"><div class="k">Local M4 Speed &amp; RAM</div><div class="v">${best.mean_elapsed_s}s</div><div class="s">Peak llama-server RSS: ${best.peak_rss_mb ?? 'N/A'} MB</div></div>
  ` : "";

  const rows = [
    ["baseline_off (Fair Generic Prompt, No SkillHub)", sBase],
    ["skill_guided_v1 (SkillHub + Gap Telemetry, Plain JSON)", sV1],
    ["hardened_v2_schema (SkillHub + GBNF Schema + Phase C)", sV2],
    ["hardened_v2_1_full (v2.1 Reason-Before-Verdict + TS_GAP Sync)", sV21],
  ].filter(x => x[1]).map(([name, s]) => `<tr>
    <td><strong>${esc(name)}</strong></td>
    <td class="r">${s.verdict_correct_count}/${s.total_cases} (${Math.round(s.verdict_accuracy*100)}%)</td>
    <td class="r">${s.human_review_correct_count}/${s.total_cases}</td>
    <td class="r">${s.gate_passed_count}/${s.total_cases}</td>
    <td class="r"><strong>${s.strict_end_to_end_pass_count}/${s.total_cases}</strong></td>
    <td class="r">${s.mean_elapsed_s}s</td>
    <td class="r">${s.peak_rss_mb ?? 'N/A'} MB</td>
  </tr>`).join("");

  const thinkRow = DATA.ablation_thinking_h04 ? `<tr>
    <td>ablation_thinking_h04 (Diagnostic: H04 Round-1 Thinking ON)</td>
    <td class="r">${DATA.ablation_thinking_h04.verdict_correct ? '1/1' : '0/1'}</td>
    <td class="r">${DATA.ablation_thinking_h04.human_review_correct ? '1/1' : '0/1'}</td>
    <td class="r">${DATA.ablation_thinking_h04.gate_passed ? '1/1' : '0/1'}</td>
    <td class="r">${(DATA.ablation_thinking_h04.verdict_correct && DATA.ablation_thinking_h04.gate_passed) ? '1/1' : '0/1'}</td>
    <td class="r">${DATA.ablation_thinking_h04.total_elapsed_s}s</td>
    <td class="r">${DATA.ablation_thinking_h04.peak_rss_mb ?? 'N/A'} MB</td>
  </tr>` : "";

  document.getElementById("ablation-summary-table").innerHTML = `<table>
    <thead><tr><th>Configuration</th><th class="r">Verdict Acc</th><th class="r">Human Review</th><th class="r">Gate PASS</th><th class="r">Strict E2E PASS</th><th class="r">Mean Latency</th><th class="r">Peak RSS</th></tr></thead>
    <tbody>${rows}${thinkRow}</tbody></table>`;

  const perRows = DATA.cases.map(c => {
    const b = c.baseline_trace, v1 = c.v1_trace, v2 = c.v2_trace, v21 = c.v2_1_trace;
    const fmt = t => !t ? "—" : `${t.verdict_correct && t.gate_passed ? '✅' : '❌'} ${t.pred_verdict || 'PARSE_ERR'}${t.gate_passed ? '' : ' [BLOCKED]'}`;
    return `<tr>
      <td><strong>${c.case_id}</strong> (${c.source_type==='real_hardware_capture'?'REAL':'EDGE'})</td>
      <td><code>${c.gold.verdict}</code></td>
      <td>${esc(fmt(b))}</td>
      <td>${esc(fmt(v1))}</td>
      <td>${esc(fmt(v2))}</td>
      <td><strong>${esc(fmt(v21))}</strong></td>
    </tr>`;
  }).join("");
  document.getElementById("ablation-per-case").innerHTML = `<table>
    <thead><tr><th>Case</th><th>Pre-Committed Gold</th><th>baseline_off</th><th>skill_guided_v1</th><th>hardened_v2_schema</th><th>hardened_v2_1_full</th></tr></thead>
    <tbody>${perRows}</tbody></table>`;
}

function renderPhotos(){
  document.getElementById("photos-grid").innerHTML = DATA.photos.map(p => `
    <div class="photo-card"><img src="${esc(p.src)}" alt="${esc(p.caption)}"/><div class="cap">${esc(p.caption)}</div></div>
  `).join("");
}

renderCase(activeCaseId);
renderAblation();
renderPhotos();
window.selectCase = renderCase;
window.highlightCsv = highlightCsv;
window.saveSignoff = saveSignoff;
</script>
</body>
</html>
"""


def main() -> int:
    payload = collect_demo_payload()
    DEMO_DIR.mkdir(parents=True, exist_ok=True)
    html = HTML_TEMPLATE.replace("__DEMO_DATA__", json.dumps(payload, ensure_ascii=False))
    out = DEMO_DIR / "index.html"
    out.write_text(html, encoding="utf-8")
    print(f"Built interactive hardware workbench -> {out} ({len(html):,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
