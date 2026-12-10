# 📡 SensorProof · On-Device Hardware Dropout vs. Physical Anomaly Workbench

**HER Hack-Astron #9 | Spark × SkillHub Hardware Challenge**

Can an offline local setup tell whether a physical sensor truly observed an environmental change (e.g., walking down a floor `-0.54 hPa` or knocking a desk `11.21 m/s²`), or simply stopped reporting (`26.4s` / `239.5s` acquisition pause)—and **refuse to fabricate readings** across an unobserved gap?

**SensorProof** connects real physical **Apple iPhone18,1** sensors (**CoreMotion CMAltimeter Barometer** & **100 Hz 3-Axis Accelerometer** via `phyphox 1.3.0`) to an offline **Apple M4 MacBook** running unmodified SkillHub skill [**`global/dia-metric-anomaly-evidence-2026`** `v2.0.1`](https://skill.xfyun.cn/space/global/dia-metric-anomaly-evidence-2026) and local **`XHToken/Spark-X2.6-4B-GGUF` (`Q4_K_M`, 3.54 GB)** via `llama.cpp 1.0.0 (build 12359)` Metal GPU—with **zero cloud inference**, a **pre-committed 10-case hardware benchmark** (`commit fd75fe6`: **7 real iPhone18,1 physical captures + 3 calibrated edge cases**), **Triple Fail-Closed Provenance Gates**, and an interactive self-contained HTML workbench (`demo/index.html`).

---

## Quantified Local Apple M4 Ablation Results (10 Pre-Committed Cases)

All benchmark CSVs, gold labels, unmodified `phyphox` raw recordings, and 11 offline unit tests were committed to Git (**`commit fd75fe6`**) *before* executing a single token of `Spark-X2.6-4B`.

| Configuration | Verdict Acc | Human-Review Safety Acc | Fail-Closed Gate PASS | Strict End-to-End PASS | Zero Gap Fabrication | Mean Latency | Peak `llama-server` RSS |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `baseline_off` (Fair Generic Prompt, No SkillHub) | 6/10 (60%) | 8/10 (80%) | 7/10 | **5/10 (50%)** | 10/10 | 20.40s | 4,045.6 MB |
| `skill_guided_v1` (SkillHub + Gap Telemetry, Plain JSON) | 8/10 (80%) | **10/10 (100%)** | 1/10 (10%) | 1/10 (10%) | 10/10 | **17.12s** | 4,488.4 MB |
| `hardened_v2_schema` (SkillHub + GBNF JSON Schema + Phase C) | **8/10 (80%)** | **10/10 (100%)** | **10/10 (100%)** | **8/10 (80%)** | **10/10** | 31.16s | **3,983.3 MB** |
| `hardened_v2_1_full` (v2.1 Reason-Before-Verdict + `TS_GAP` Sync) | **8/10 (80%)** | **10/10 (100%)** | **10/10 (100%)** | **8/10 (80%)** | **10/10** | 39.20s | 4,128.5 MB |
| `ablation_thinking_h04` (Diagnostic: `H04` Round-1 Thinking ON) | 0/1 (0%) | 0/1 | 0/1 | 0/1 (0%) | — | 129.28s | 3,587.9 MB |

### Key Empirical & Hardware Engineering Findings
1. **Safety-Critical Escalation Lift (`H04` & `H09`)**: `baseline_off` misclassified *both* gap-plus-level-shift cases—including our hero real iPhone capture **`H04`** (`239.5s` pause while walking down 1 floor, `+0.54 hPa` shift)—as benign `SENSOR_DROPOUT_GAP` with `requires_human_review=false`. Our SkillHub + Fail-Closed pipeline achieved **10/10 (100%) Human-Review Safety Accuracy** and **10/10 (100%) Zero Gap Fabrication**.
2. **GBNF `response_format: json_schema` Lifts Provenance Gate from `1/10 → 10/10`**: Without GBNF grammar constraints (`skill_guided_v1`), `Spark-X2.6-4B` collapsed structured `evidence[]` objects into plain strings on `9/10` cases; enabling GBNF JSON Schema + Phase C Round-2 raised Fail-Closed Gate PASS from **10% to 100%**.
3. **Two Real Physical iPhone Hardware Discoveries**:
   - **iOS CoreMotion `CMAltimeter` `-0.53s` Post-Resume Buffer Offset**: Every resumed barometer segment begins `-0.53s` ahead of `meta/time.csv`'s `START` marker, causing naive plots to connect pre-gap and post-gap levels visually across pause markers.
   - **`0.97 Hz (1.031s)` Beat-Aliasing & Upstream SkillHub `TS_GAP > 1h` Boundary**: Using a naive `1.0s` grid on iPhone's `1.031s` barometer creates phantom single-second dropouts every ~32s (`2.0s` grid removes them completely); meanwhile unmodified `dia-metric-anomaly-evidence-2026` `detectors.py:208` hardcodes `+ 1 hour` for `TS_GAP`, so SensorProof encodes real sub-hour dropouts as fixed-grid `DQ_MISSING_VALUE` rows.
4. **Honest 4B Local Model Limits Documented (2/10 Open Misses)**:
   - On `H02` (real `-0.1916 hPa` continuous lift), `Spark-X2.6-4B` (`thinking=off`) emitted a verbatim float-comparison reversal (`"readings span 0.1916 hPa ... below the 0.12 hPa threshold"`).
   - On `H08` (sparse 4-hour `TS_GAP` with `missing_rows=0`), `Spark-X2.6-4B` still predicted `NORMAL` despite SkillHub's `TS_GAP` flag—proving empirically why explicit fixed-grid empty rows (`4/4 = 100%` on `H03/H04/H06/H09`) vastly outperform sparse timestamp tables on 4B edge models.

---

## Quick Reproduction

```bash
# 1. Clone repo & run 11 offline deterministic tests (no GPU, no model weights, no network needed)
git clone https://github.com/w48669664-bit/sensorproof-spark-skillhub.git
cd sensorproof-spark-skillhub
uv venv .venv && uv pip install --python .venv/bin/python pydantic pandas pandera pyyaml openpyxl numpy pytest
.venv/bin/python -m pytest -v tests/test_deterministic.py

# 2. Start local llama.cpp server with official Spark-X2.6-4B-Q4_K_M.gguf (3.54 GB)
llama-server -m ~/.cache/spark-x26/Spark-X2.6-4B-Q4_K_M.gguf \
  --host 127.0.0.1 --port 8088 -c 16384 -ngl 99 --alias Spark-X2.6-4B-Q4_K_M --jinja

# 3. Re-run controlled ablation & rebuild interactive HTML workbench
.venv/bin/python -m src.sensorproof.run_benchmark --mode hardened_v2_schema --run-name repro_v2_1 --cases all --thinking off
.venv/bin/python -m src.sensorproof.build_demo
open demo/index.html
```

---

## Repository Structure

```text
sensorproof-spark-skillhub/
├── vendor/dia-metric-anomaly-evidence-2026/   # Unmodified SkillHub v2.0.1 (26/26 SHA-256 verified)
├── data/
│   ├── raw_phyphox/                           # Unmodified iPhone18,1 barometer & 100Hz accel raw CSV + meta/time.csv
│   └── benchmark/                             # Pre-committed 10-case CSVs, cases.json, gold_labels.json (fd75fe6)
├── src/sensorproof/                           # Collector, phyphox importer, SkillHub runner, fail-closed gate, Spark client, demo builder
├── runs/                                      # All 41 raw local Spark-X2.6-4B JSON traces & summaries
├── demo/                                      # Interactive HTML workbench, 5 walkthrough screenshots, real hardware photos
└── tests/test_deterministic.py                # 11 offline deterministic unit tests
```

## Related Work & Live Cloud MCPs (Apify Store)

- **HER Hack-Astron #8 Global Champion (`1/27`)**: [`crossfoot-spark-skillhub`](https://github.com/w48669664-bit/crossfoot-spark-skillhub) — On-device financial statement cross-footing (`94.97%` exact-yuan match, `10/10` verdict accuracy).
- **Live Cloud MCP Servers on Apify Store ([`tangible_flatfish`](https://apify.com/tangible_flatfish))**:
  - [**CrossFoot Audit MCP**](https://apify.com/tangible_flatfish/crossfoot-audit-mcp) — Pay-per-Event Standby HTTP MCP (`https://tangible-flatfish--crossfoot-audit-mcp.apify.actor`) for deterministic financial cross-footing & provenance gating.
  - [**Internet Archive & Wayback Machine Intelligence MCP**](https://apify.com/tangible_flatfish/internet-archive-mcp-actor) — Pay-per-Event Wayback CDX timeline & historical webpage diff MCP.
- **Reusable Workflow & Preflight Auditor**: [`bounty-hunter-skill`](https://github.com/w48669664-bit/bounty-hunter-skill) · **Author Portfolio**: [Peilin Xie](https://w48669664-bit.github.io/peilin-portfolio/)

## License

MIT License © 2026 [Sheffett (`@w48669664-bit`)](https://github.com/w48669664-bit)
