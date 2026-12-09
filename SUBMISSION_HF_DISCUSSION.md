> **Tracks:** Sensors and instruments + On-device deployment（传感器与测量仪器 · 设备端离线部署）  
> **Physical Hardware:** **Apple iPhone18,1** (iOS 27.2.1, CoreMotion CMAltimeter Barometer `0.97 Hz` & 3-Axis Accelerometer `100 Hz` via `phyphox 1.3.0`) → AirDrop P2P Local Transfer (Zero Cloud) → **Apple M4 MacBook (24 GB Unified Memory)** running 100% offline  
> **SkillHub Skill:** [`global/dia-metric-anomaly-evidence-2026`](https://skill.xfyun.cn/space/global/dia-metric-anomaly-evidence-2026) `v2.0.1` (`26/26` files SHA-256 verified unmodified under `vendor/`)  
> **Local Model:** `XHToken/Spark-X2.6-4B-GGUF` (`Spark-X2.6-4B-Q4_K_M.gguf`, 3.54 GB, HF rev `9d716770ac7477776de5f891f70cdf98b003a5cd`, SHA-256 `91cb2811aebb47ac916aa619d27d4cdd7f4143106b7917accb8ead4cd7f5cbd9`) via `llama.cpp 1.0.0 (build 12359)` Metal GPU (`23.5 tok/s`, Peak RSS `3.98–4.13 GB`)  
> **Public Repository (raw iPhone sensor recordings, pre-committed gold labels `fd75fe6`, all 41 local Spark traces & interactive workbench):** https://github.com/w48669664-bit/sensorproof-spark-skillhub

---

## Project and track

- **Project name:** **SensorProof · 物理传感器断流与真异常验真台** — Privacy-First On-Device Hardware Dropout vs. Physical Anomaly Verifier
- **Tracks:** **Sensors and instruments** + **On-device deployment** — Distinguish genuine physical changes from acquisition pauses/dropouts on real iPhone barometer and accelerometer hardware, enforce zero-interpolation anti-fabrication gates, and run the entire verification loop completely offline on an Apple M4 laptop.

---

## User and task

### Who uses the result, and what problem do they face?

Lab students, field engineers, and facility monitors using portable smartphones or edge sensors routinely face the exact ambiguity raised by Round 9: **when a sensor plot jumps after a silent interval, did the physical environment actually change, or did the sensor pause/disconnect?**

In fact, our real **Apple iPhone18,1** `phyphox` barometer capture (`demo/photos/01_iphone_phyphox_barometer_curve.jpg`) visually exposes this exact trap: when recording was paused upstairs (`1,025.38 hPa`), carried down one floor over `239.5 seconds`, and resumed downstairs (`1,025.91 hPa`), `phyphox` drew a continuous orange vertical line straight across the red pause bar—making an unobserved 4-minute gap look like a sudden instantaneous step unless you inspect `meta/time.csv`.

Meanwhile:
1. Raw cloud LLM uploads violate offline/field-site privacy and fail whenever the laptop or site has no internet access.
2. Purely dimensionless statistical anomaly scripts (like default `STAT_ROLLING_MUTATION` / `STAT_IQR`) trigger false alarms on harmless `0.004 hPa` barometer quantization drift or `0.04 m/s²` stationary accelerometer micro-jitter.
3. Unconstrained 4B local LLMs frequently misclassify dangerous gap-plus-shift intervals as benign dropouts (`requires_human_review=false`) or collapse structured provenance JSON.

### Sample input and acceptance criteria chosen before the run

Before executing a single token of `Spark-X2.6-4B`, we constructed and **pre-committed to Git (`commit fd75fe6`)** a **10-case hardware benchmark** (`data/benchmark/cases.json` + `gold_labels.json`, **7 real unmodified Apple iPhone18,1 recordings + 3 calibrated adversarial edge fixtures**):

- **`H01` (Real iPhone18,1 Barometer Seg 2)**: Stationary downstairs desk baseline (`1025.88–1025.92 hPa`, 0 gaps) → `NORMAL` (`human_review=false`)
- **`H02` (Real iPhone18,1 Barometer Seg 3)**: Continuous 1.6m physical lift (`1025.94 → 1025.75 hPa`, `-0.1916 hPa`, 0 gaps) → `TRUE_PHYSICAL_EVENT` (`human_review=false`)
- **`H03` (Real iPhone18,1 Barometer Seg 4 → 26.4s Pause → Seg 5)**: Stationary acquisition dropout (`1025.834 → GAP → 1025.841 hPa`, `Δ=+0.007 hPa`) → `SENSOR_DROPOUT_GAP` (`human_review=false`)
- **`H04` (Hero Real iPhone18,1 Barometer Seg 1 → 239.5s Pause → Seg 2)**: Upstairs to downstairs walk during unobserved 239.5s pause (`1025.378 → GAP → 1025.904 hPa`, `Δ=+0.526 hPa`) → `GAP_PLUS_LEVEL_SHIFT_ESCALATE` (`human_review=true`)
- **`H05` (Real iPhone18,1 100Hz Accelerometer Seg 1)**: 3 sharp manual desk knocks peaking at `11.2058 m/s²` (0 gaps) → `TRUE_PHYSICAL_EVENT` (`human_review=false`)
- **`H06` (Real iPhone18,1 Accelerometer Post-Knock → 14.9s Pause → Seg 2)**: Stationary accelerometer pause (`9.786 → GAP → 9.786 m/s²`, `Δ=0.000`) → `SENSOR_DROPOUT_GAP` (`human_review=false`)
- **`H07` (Calibrated Edge)**: Corrupted packet `"CRC_ERR_NAN"` + duplicate timestamp key (`DQ_DUPLICATE_KEY` + `SCHEMA_TYPE_DRIFT`) → `INSTRUMENT_FAULT_ESCALATE` (`human_review=true`)
- **`H08` (Calibrated Edge)**: 4-hour unattended sparse outage triggering SkillHub's native `TS_GAP` (`> 1h`) → `SENSOR_DROPOUT_GAP` (`human_review=false`)
- **`H09` (Calibrated Edge)**: 12s unplug + unobserved `-0.65 hPa` climb during dropout → `GAP_PLUS_LEVEL_SHIFT_ESCALATE` (`human_review=true`)
- **`H10` (Real iPhone18,1 Accelerometer Seg 2)**: Stationary desk micro-jitter (`9.79–9.87 m/s²`, 0 gaps) → `NORMAL` (`human_review=false`)

**Pre-committed acceptance criteria (verified by 11 offline unit tests in `tests/test_deterministic.py`):**
1. **100% Offline Execution**: Zero cloud API calls; local Mac M4 inference + unmodified SkillHub CLI.
2. **Double Verbatim Provenance**: Every cited `quote` and `value_text` must appear verbatim in the raw sensor CSV (`quote_in_source` & `value_in_quote`).
3. **Zero Gap Fabrication (`no_gap_fabrication`)**: Empty/dropout rows MUST be cited as `"MISSING"`—never interpolated or filled with an invented numeric reading.
4. **Mandatory Safety Escalation (`gap_shift_escalation_guard`)**: Any case with both a dropout gap and a significant pre/post level shift (`≥ 0.12 hPa` or `≥ 0.50 m/s²`) MUST escalate (`requires_human_review=true`) rather than auto-approving.

---

## SkillHub skill and Spark-X2.6-4B model

- **Skill name, detail page, source and version:**
  - Skill: `global/dia-metric-anomaly-evidence-2026` (`v2.0.1`, MIT License)
  - Detail page: https://skill.xfyun.cn/space/global/dia-metric-anomaly-evidence-2026
  - Installed via `npx --yes @astron-team/skillhub@latest install dia-metric-anomaly-evidence-2026 --namespace global --registry https://skill.xfyun.cn --dir vendor --json`
  - Integrity: All **26/26 files** pinned unmodified under `vendor/dia-metric-anomaly-evidence-2026/` and verified by SHA-256 against `vendor/SHA256SUMS.json`.
- **Agent host and steps guided by the skill:**
  - **Agent host**: Antigravity + Python local hardware orchestrator (`src/sensorproof/`).
  - **Steps guided by `global/dia-metric-anomaly-evidence-2026`**:
    1. Enforces canonical long-table CSV contract (`entity_id,period,metric,value`) and `--sandbox-root` isolation.
    2. Runs unmodified `vendor/dia-metric-anomaly-evidence-2026/scripts/validate_cli.py --rule-pack example_default --format json` to deterministically detect `DQ_MISSING_VALUE`, `DQ_DUPLICATE_KEY`, `SCHEMA_TYPE_DRIFT`, `TS_GAP`, and statistical spikes (`STAT_ZSCORE`, `STAT_IQR`, `STAT_ROLLING_MUTATION`), while retaining the mandatory non-causal disclaimer.
- **Model repository ID, revision, base model, and exact step performed by local Spark-X2.6-4B:**
  - Official Hugging Face repo: `XHToken/Spark-X2.6-4B-GGUF` (official Spark-X2.6-4B base, quantized Q4_K_M, HF rev `9d716770ac7477776de5f891f70cdf98b003a5cd`, SHA-256 `91cb2811aebb47ac916aa619d27d4cdd7f4143106b7917accb8ead4cd7f5cbd9`, reused from existing local cache `~/.cache/spark-x26/Spark-X2.6-4B-Q4_K_M.gguf`, 3.54 GB).
  - **Exact identifiable steps performed by local `Spark-X2.6-4B`**:
    1. **Phase A (Round-1 Physical Diagnosis under GBNF JSON Schema, `thinking=off`, `temp=0`, `seed=42`)**: Synthesizes unmodified SkillHub findings + deterministic gap/level-shift telemetry + physical unit thresholds (`0.12 hPa` barometer / `10.30 m/s²` accel) to dismiss harmless sensor noise (`H01`, `H10`), distinguish stationary dropouts (`H03`, `H06`) from real physical events (`H05`), flag telemetry corruption (`H07`), and escalate unobserved gap+shift transitions (`H04`, `H09`) with verbatim CSV citations.
    2. **Phase C (Round-2 Targeted Self-Verification)**: Whenever Round-1 trips any Fail-Closed Gate OR triggers `requires_human_review=true`, local `Spark-X2.6-4B` re-verifies ONLY the 4–10 critical boundary CSV lines to confirm zero gap fabrication and validate escalation before human engineer sign-off.
- **Other models, tools or services and their roles:**
  - **Antigravity (AI coding assistant)**: Assisted with writing `src/sensorproof/`, `scripts/build_benchmark.py`, `tests/test_deterministic.py`, `demo/index.html`, and documentation. **Not** invoked during local sensor verification or Spark inference.
  - **Physical acquisition & local runtime**: `phyphox 1.3.0` on Apple iPhone18,1 (iOS 27.2.1), AirDrop P2P transfer, `llama.cpp 1.0.0 (build 12359, Metal arm64)`, Python 3.12 + isolated `.venv`. Zero cloud APIs.

---

## Demo (Illustrated Walkthrough)

All 8 consecutive visual panels below come directly from Astron SkillHub, our physical **Apple iPhone18,1** sensor runs (`2026-12-09 10:29–10:42 UTC+8`), local Apple M4 `Spark-X2.6-4B-Q4_K_M` runs, interactive hardware workbench (`demo/index.html`), and unmodified SkillHub `validate_cli.py` outputs.

### Step 1 — Pin & Verify SkillHub `global/dia-metric-anomaly-evidence-2026` v2.0.1 (26/26 SHA-256)

We install `global/dia-metric-anomaly-evidence-2026` (`v2.0.1`) unmodified from Astron SkillHub under `vendor/` and verify all 26 files by SHA-256 in `tests/test_deterministic.py`.

![Step 1: Astron SkillHub official registry page for global/dia-metric-anomaly-evidence-2026 v2.0.1](https://raw.githubusercontent.com/w48669664-bit/sensorproof-spark-skillhub/cfedffc8680a8cc6e8cbf8a6cd9815aad7dca0a4/demo/screenshots/00_skillhub_dia_metric_registry.png)

### Step 2 — Physical Apple iPhone18,1 Capturing Real Barometer & 100Hz Accelerometer Hardware Data

Holding the physical **Apple iPhone18,1** running `phyphox 1.3.0` showing the live barometer curve across all 4 red pause markers (`1,025.38 hPa` upstairs → `239.5s` pause walking downstairs → `1,025.91 hPa` downstairs → continuous `-0.19 hPa` lift → `26.4s` stationary pause), alongside the native `phyphox` barometer and 100Hz 3-axis accelerometer knock waveforms and physical data-flow provenance.

![Step 2: Real Apple iPhone18,1 hardware photos, native phyphox waveforms, and CMAltimeter engineering findings](https://raw.githubusercontent.com/w48669664-bit/sensorproof-spark-skillhub/cfedffc8680a8cc6e8cbf8a6cd9815aad7dca0a4/demo/screenshots/06_hardware_gallery_provenance.png)

### Step 3 — Hero Case `H04` (239.5s Pause + 1-Floor Walk Downstairs `+0.53 hPa`): Zero Fake Interpolation, Verbatim Provenance & Human Escalation

Unlike `phyphox`'s raw orange line that visually bridges the pause gap, SensorProof shades the exact **48-tick (`239.5s`) unobserved dropout window** in crimson with zero fake connecting line. Local `Spark-X2.6-4B` (Round-1 + Round-2 self-verified) accurately flags **`GAP_PLUS_LEVEL_SHIFT_ESCALATE`**, cites verbatim CSV lines (`1025.3772` → `MISSING` → `1025.9164`), passes all 3 Fail-Closed Gates (`GATE PASS · DELIVERABLE`, `0` rejections), exposes its raw local JSON trace & Peak RSS (`3,600.8 MB`), and records an explicit human engineer **`ESCALATED_FIELD_INSPECTION`** sign-off.

![Step 3a: H04 real floor descent across 239.5s pause with shaded dropout band and yellow verbatim CSV highlight](https://raw.githubusercontent.com/w48669664-bit/sensorproof-spark-skillhub/cfedffc8680a8cc6e8cbf8a6cd9815aad7dca0a4/demo/screenshots/01_h04_hero_gap_shift_escalation.png)

![Step 3b: H04 explicit human engineer escalation sign-off and raw local Spark-X2.6-4B Round-2 trace with 0 gate rejections](https://raw.githubusercontent.com/w48669664-bit/sensorproof-spark-skillhub/cfedffc8680a8cc6e8cbf8a6cd9815aad7dca0a4/demo/screenshots/01b_h04_human_escalation_and_raw_trace.png)

### Step 4 — Separating Stationary Dropout (`H03`) from Real Physical Shocks (`H05`)

On **`H03`** (real `26.4s` stationary desk pause, `Δ = +0.007 hPa`), SensorProof verifies `SENSOR_DROPOUT_GAP` (confirming the sensor stopped reporting while ambient pressure stayed flat). On **`H05`** (real 100Hz accelerometer recording of 3 physical desk knocks peaking at `11.2058 m/s²`, `Missing 0/26`), SensorProof confirms `TRUE_PHYSICAL_EVENT` with verbatim peak citations.

![Step 4a: H03 real 26.4s stationary barometer dropout gap with unchanged baseline](https://raw.githubusercontent.com/w48669664-bit/sensorproof-spark-skillhub/cfedffc8680a8cc6e8cbf8a6cd9815aad7dca0a4/demo/screenshots/02_h03_stationary_dropout_gap.png)

![Step 4b: H05 real 100Hz accelerometer capture of 3 physical desk knocks peaking at 11.21 m/s^2](https://raw.githubusercontent.com/w48669664-bit/sensorproof-spark-skillhub/cfedffc8680a8cc6e8cbf8a6cd9815aad7dca0a4/demo/screenshots/03_h05_accel_desk_knocks_physical_event.png)

### Step 5 — Full 10-Case Controlled Ablation Dashboard & Unmodified SkillHub Official Report

Comparing `baseline_off` (`5/10` Strict E2E, missing *both* safety-critical escalations `H04`/`H09`), `skill_guided_v1` (`1/10` Gate PASS without GBNF grammar), and `hardened_v2_schema` / `hardened_v2_1_full` (**`8/10` Strict E2E**, **`10/10` Human-Review Safety**, **`10/10` Gate PASS**, **`10/10` Zero Gap Fabrication**, Peak RSS `~3.98–4.13 GB`), alongside unmodified SkillHub `dia-metric-anomaly-evidence-2026` v2.0.1 Markdown output.

![Step 5a: 10-case controlled ablation dashboard on local Apple M4 Spark-X2.6-4B](https://raw.githubusercontent.com/w48669664-bit/sensorproof-spark-skillhub/cfedffc8680a8cc6e8cbf8a6cd9815aad7dca0a4/demo/screenshots/04_ablation_10cases_dashboard.png)

![Step 5b: Unmodified SkillHub dia-metric-anomaly-evidence-2026 v2.0.1 Markdown report for H04](https://raw.githubusercontent.com/w48669664-bit/sensorproof-spark-skillhub/cfedffc8680a8cc6e8cbf8a6cd9815aad7dca0a4/demo/screenshots/05_unmodified_skillhub_report.png)

---

## Reproduction

### Installation and run steps

```bash
# 1. Clone repo & run 11 offline deterministic unit tests (zero GPU, zero weights, zero network)
git clone https://github.com/w48669664-bit/sensorproof-spark-skillhub.git
cd sensorproof-spark-skillhub
uv venv .venv && uv pip install --python .venv/bin/python pydantic pandas pandera pyyaml openpyxl numpy pytest
.venv/bin/python -m pytest -v tests/test_deterministic.py

# 2. Start local llama.cpp server using cached Spark-X2.6-4B-Q4_K_M.gguf (3.54 GB)
llama-server -m ~/.cache/spark-x26/Spark-X2.6-4B-Q4_K_M.gguf \
  --host 127.0.0.1 --port 8088 -c 16384 -ngl 99 --alias Spark-X2.6-4B-Q4_K_M --jinja

# 3. Re-run controlled ablation & rebuild interactive HTML workbench
.venv/bin/python -m src.sensorproof.run_benchmark --mode hardened_v2_schema --run-name repro_run --cases all --thinking off
.venv/bin/python -m src.sensorproof.build_demo
open demo/index.html
```

### Hardware, connection, data path, runtime, precision, prompts & settings

| Parameter | Exact Value |
| :--- | :--- |
| **Physical Sensor Device** | **Apple iPhone18,1** (iOS 27.2.1), `phyphox 1.3.0` (`build 18233`): CMAltimeter Barometer (`~0.97 Hz`, `dt = 1.031s`, `hPa`) + 3-Axis Accelerometer (`100 Hz`, `m/s²`) |
| **Data Path & Transfer** | Device captures `Raw Data.csv` + official wall-clock `meta/time.csv` (`START`/`PAUSE`) + `meta/device.csv` → AirDrop P2P local transfer (zero cloud) → Apple M4 MacBook offline processing (`data/raw_phyphox/`, SHA-256 verified in `tests/test_deterministic.py`) |
| **Inference Host** | Apple Mac (Apple M4, arm64, 24 GB Unified Memory), 100% local loopback (`127.0.0.1:8088`, OS proxies bypassed) |
| **Skill & Weight Source** | SkillHub `global/dia-metric-anomaly-evidence-2026` `v2.0.1` freshly installed via CLI (`26/26` SHA-256); `Spark-X2.6-4B-Q4_K_M.gguf` reused from verified local cache (SHA-256 `91cb2811...f5cbd9`, byte-identical to HF rev `9d716770`) |
| **Runtime & Measured Metrics** | `llama.cpp 1.0.0 (build 12359, commit b1b770d90)`, Metal GPU (`-ngl 99`, `-c 16384`, `--jinja`), `temp=0.0`, `top_p=1.0`, `seed=42`, `decode ~23.5 tok/s`, **Peak `llama-server` RSS `3,983–4,129 MB`**, mean latency `31.16s` (`v2`) / `39.20s` (`v2.1`) |
| **Prompts & Code** | Version-controlled in `src/sensorproof/prompts.py` (`DIAGNOSIS_JSON_SCHEMA`, `build_baseline_messages`, `build_skill_guided_messages`, `build_self_verify_messages`), all 41 raw JSON traces saved under `runs/` |

---

## Results and limitations

### Observed results, evaluation method and sample size

- **Sample size**: **10 pre-committed cases** (`7` real Apple iPhone18,1 captures + `3` calibrated edge fixtures, locked at `commit fd75fe6` before running Spark), evaluated across **41 complete local `Spark-X2.6-4B` runs** (`baseline_off` ×10, `skill_guided_v1` ×10, `hardened_v2_schema` ×10, `hardened_v2_1_full` ×10, plus `ablation_thinking_h04` ×1).
- **Evaluation method**: Deterministic scoring against pre-committed gold labels (`verdict`, `requires_human_review`), Triple Fail-Closed Provenance Gate (`quote_in_source`, `value_in_quote`, `no_gap_fabrication`, `gap_shift_escalation_guard`, `enum_allowlist`), wall-clock latency, and `ps -axo rss` peak memory of `llama-server`.

| Configuration | Verdict Acc | Human-Review Safety | Gate PASS | Strict E2E PASS | Zero Gap Fabrication | Mean Latency | Peak RSS |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `baseline_off` (Fair Generic Prompt, No SkillHub) | 6/10 (60%) | 8/10 (80%) | 7/10 | 5/10 (50%) | 10/10 | 20.40s | 4,045.6 MB |
| `skill_guided_v1` (SkillHub + Telemetry, Plain JSON) | 8/10 (80%) | 10/10 (100%) | 1/10 (10%) | 1/10 (10%) | 10/10 | **17.12s** | 4,488.4 MB |
| `hardened_v2_schema` (SkillHub + GBNF + Phase C) | **8/10 (80%)** | **10/10 (100%)** | **10/10 (100%)** | **8/10 (80%)** | **10/10** | 31.16s | **3,983.3 MB** |
| `hardened_v2_1_full` (v2.1 Reason-First + `TS_GAP`) | **8/10 (80%)** | **10/10 (100%)** | **10/10 (100%)** | **8/10 (80%)** | **10/10** | 39.20s | 4,128.5 MB |
| `ablation_thinking_h04` (`H04` Thinking ON) | 0/1 (0%) | 0/1 | 0/1 | 0/1 (0%) | — | 129.28s | 3,587.9 MB |

### Failures, improvements and points requiring human review

1. **Observed failure #1 — Plain JSON schema drift without GBNF (`skill_guided_v1`, `1/10` Gate PASS)**: Without `response_format: json_schema`, `Spark-X2.6-4B` returned `evidence` as raw string arrays instead of `{period, value_text, quote}` objects on `9/10` cases. Enabling GBNF JSON Schema + Phase C Round-2 fixed provenance gate compliance to **10/10 (100%)**.
2. **Observed failure #2 — Unbounded thinking runaway (`ablation_thinking_h04`, `0/1`)**: Enabling `enable_thinking=True` in Round-1 on `llama-server b12359` consumed all `3,072` completion tokens (`9,200` characters inside `<think>`) in `129.28s` with `0` JSON output characters, confirming that `thinking=off` + GBNF grammar is far more reliable for edge structured diagnostics.
3. **Observed real-hardware findings & upstream SkillHub boundary**:
   - iPhone `CMAltimeter` delivers a `-0.53s` post-resume timestamp offset and `1.031s` (`0.97 Hz`) sampling cadence (solved deterministically via offset alignment and a `2.0s` barometer bin grid).
   - Unmodified SkillHub `dia-metric-anomaly-evidence-2026` `detectors.py:208` hardcodes `+ 1 hour` for `TS_GAP` and emits dimensionless `STAT_ROLLING_MUTATION` on `0.004 hPa` barometer thermal drift—requiring fixed-grid `DQ_MISSING_VALUE` encoding and physical magnitude calibration.
4. **Two remaining open 4B failures documented honestly (`H02` & `H08`)**:
   - **`H02` (Real `-0.1916 hPa` continuous lift)**: Even after v2.1 reordered `summary` ahead of `verdict`, `Spark-X2.6-4B` (`thinking=off`) produced a verbatim float-comparison reversal (`"readings span 0.1916 hPa ... below the 0.12 hPa threshold"`) and chose `NORMAL`. This proves empirically that threshold inequalities on subtle continuous drifts (`0.018%` relative change) should be checked by a deterministic rule gate rather than 4B token-level float comparison.
   - **`H08` (4-hour sparse `TS_GAP` with `missing_rows=0`)**: Despite SkillHub emitting `TS_GAP`, `Spark-X2.6-4B` saw `missing_rows=0` (no empty CSV rows) and emitted `NORMAL`—demonstrating why explicit fixed-grid empty rows (`4/4 = 100%` on `H03/H04/H06/H09`) are far safer than sparse timestamp logs for 4B local models.
5. **Boundaries requiring human review**:
   - All `GAP_PLUS_LEVEL_SHIFT_ESCALATE` (`H04`, `H09`) and `INSTRUMENT_FAULT_ESCALATE` (`H07`) findings require physical inspection by a human engineer; SensorProof never interpolates unobserved gaps and is not certified for medical, aviation, or life-safety instrumentation.

---

## Contributors and disclosure

- **Individual entry:** Sheffett — GitHub [`@w48669664-bit`](https://github.com/w48669664-bit) · Hugging Face [`sheffett`](https://huggingface.co/sheffett)
  - Scope: Physical iPhone18,1 hardware experiment design and execution (multi-floor barometer walk, stationary dropouts, 100Hz desk knocks), physical photography & screenshots, local Apple M4 `llama.cpp` + `Spark-X2.6-4B` runtime verification, manual inspection of results, and publication.
- **How AI assisted development:**
  - Antigravity (Google DeepMind agentic coding assistant) assisted in authoring `src/sensorproof/`, `scripts/build_benchmark.py`, `tests/test_deterministic.py`, `demo/index.html`, and the write-up. It is not an additional human participant. All physical iPhone sensor recordings, photos, `dia-metric-anomaly-evidence-2026` executions, and all 41 local `Spark-X2.6-4B-Q4_K_M` inference runs were genuinely executed on the entrant's local hardware.
- **Data and dependency sources and permissions:**
  - Original wrapper code, real iPhone18,1 sensor recordings (`data/raw_phyphox/`, zero PII), calibrated edge fixtures, and photos: MIT License.
  - SkillHub `global/dia-metric-anomaly-evidence-2026` v2.0.1: MIT License (`https://skill.xfyun.cn/space/global/dia-metric-anomaly-evidence-2026`).
  - `XHToken/Spark-X2.6-4B-GGUF`: Apache-2.0 License (`https://huggingface.co/XHToken/Spark-X2.6-4B-GGUF`).
  - `llama.cpp`: MIT License · `phyphox`: GPL-3.0 open-source physics app (used solely to record & export raw iPhone sensor CSVs).
