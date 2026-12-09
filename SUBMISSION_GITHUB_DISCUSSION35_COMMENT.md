HER Hack-Astron #9 submission — **SensorProof · 物理传感器断流与真异常验真台** (Sensors and instruments + On-device deployment)

- **Complete project, real hardware photos, 5-step (8-panel) illustrated walkthrough & local ablation evidence (HF Discussion):** https://huggingface.co/XHToken/Spark-X2.6-4B-GGUF/discussions/16
- **Public repository (unmodified iPhone18,1 `phyphox` raw recordings, pre-committed 10-case gold labels `fd75fe6`, 26/26 SHA-256 verified SkillHub skill, all 41 raw local Spark JSON traces & interactive workbench):** https://github.com/w48669664-bit/sensorproof-spark-skillhub

**Summary:**
- **Physical Hardware:** Apple iPhone18,1 (CoreMotion CMAltimeter Barometer `0.97 Hz` & `100 Hz` 3-Axis Accelerometer via `phyphox 1.3.0`) → AirDrop P2P local transfer → Apple M4 MacBook running 100% offline.
- **SkillHub Skill:** `global/dia-metric-anomaly-evidence-2026` `v2.0.1` (`26/26` files SHA-256 verified unmodified under `vendor/`).
- **Local Model:** `XHToken/Spark-X2.6-4B-GGUF` (`Spark-X2.6-4B-Q4_K_M.gguf`, rev `9d716770`, SHA-256 `91cb2811…f5cbd9`) on `llama.cpp 1.0.0 (build 12359)` Metal GPU (`23.5 tok/s`, Peak RSS `3,983–4,129 MB`).
- **Pre-Committed 10-Case Ablation (7 real iPhone18,1 captures + 3 calibrated edge cases, locked at `fd75fe6` before Spark inference):**
  - `baseline_off` (no SkillHub): `6/10` Verdict, `8/10` Human-Review Safety (missed both safety-critical gap+shift cases `H04` & `H09`), `5/10` Strict E2E.
  - `skill_guided_v1` (SkillHub, plain JSON without GBNF): `8/10` Verdict, `10/10` Human-Review Safety, `1/10` Fail-Closed Gate PASS.
  - `hardened_v2_schema` / `hardened_v2_1_full` (SkillHub + GBNF JSON Schema + Phase C Round-2): **`8/10 (80%)` Strict E2E (`+30pp`)**, **`10/10 (100%)` Human-Review Safety**, **`10/10 (100%)` Fail-Closed Provenance Gate PASS**, **`10/10 (100%)` Zero Gap Fabrication**.
  - Transparently documents real hardware findings (iOS `CMAltimeter` `-0.53s` post-resume offset, `1.031s` beat-aliasing, SkillHub `TS_GAP > 1h` boundary) and the 2 remaining open 4B misses (`H02` float-comparison reversal `0.1916 < 0.12` and `H08` sparse-row bias).
- **Contributor & Disclosure:** Individual entry — Sheffett (GitHub `@w48669664-bit`, HF `sheffett`). AI coding assistance (Antigravity) is disclosed in the Discussion; all physical iPhone recordings, photos, and 41 local Spark runs were executed genuinely on the entrant's local hardware.
