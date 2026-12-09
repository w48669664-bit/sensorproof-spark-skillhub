---
name: dia-metric-anomaly-evidence-2026
description: 用于 CSV/XLSX 指标表需要离线检查缺失、重复键、时间缺口、异常波动或口径漂移，并输出可追溯证据与非因果归因假设的场景。
license: MIT
compatibility: 需要 Python 3.11+ 及 pyproject.toml 声明的依赖；完成环境准备后，诊断过程离线运行。
version: 2.0.1
---

# 表格指标异常诊断与证据报告

## 触发条件

- 业务指标异常检测与归因
- CSV/Excel 指标表诊断、GMV/订单突变
- 需要带可追溯证据的结构化异常报告

## 操作步骤

1. 首次运行先按 `README.md` 的“环境与依赖”准备外部临时环境。
2. 准备长表 CSV：列 `entity_id,period,metric,value`（可用参数改名）。
3. 在包根目录执行（**不依赖**可编辑安装）：
   - `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src uv run --no-sync python scripts/validate_cli.py --table <file.csv> --format json`
   - 或 `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src uv run --no-sync python -m dia_metric_anomaly_evidence --table <file.csv>`
4. 解析 JSON：`ok`、`findings[]`（`rule_id`/`severity`/`evidence_text`/`attribution_hypothesis`/`stats`）、`disclaimer`。
5. 展示免责声明（见 `references/disclaimer.md`）。归因仅为假设，不是因果结论。

## 输入 / 输出

- 输入：`--table` 路径；可选 `--format json|markdown|both`、`--rule-pack`、`--sandbox-root`、`--expected-columns`。
- 成功：`ok=true`、`skill_version`、`score`、`findings[]`、`summary`、`report_markdown`、`disclaimer`。
- 失败（包括命令行参数错误）：`ok=false`、`skill_version`、`error_code`、`message`、`disclaimer`；进程 **退出码 2**；不泄漏调用栈。
- `row_index` 是从 0 开始的数据行索引，不是 CSV 物理行号。
- `score` 是按异常项数量扣分的演示启发式，不是概率或质量评级；相关规则可能重复计入，不能跨表或规则包比较。

## 支撑文件

- `rules/example_default.yaml`
- `templates/findings_report.md`
- `examples/metrics_*.csv`
- `references/disclaimer.md`
- `scripts/validate_cli.py`

## 已知限制

- 示例规则非生产 DQ 策略；不构成审计/鉴证结论。
- 主路径离线确定性；无 LLM、无外网。
- 时序与统计异常规则只使用可解析且同组内唯一、数值有限的 period 行；重复或非法 period 不参与基线计算。
- CSV 仅作为输入格式；本 Skill 不提供 CSV 输出。JSON 中保留的公式样式文本交给电子表格前，调用方仍须按目标格式进行转义。
- XLSX 解析前检查压缩文件大小、解压后成员总大小和成员数；仍建议对不可信文件使用进程级资源隔离。
- XLSX 仅读取第一个工作表，不自动合并多工作表。
- 宽表透视与复杂日历对齐暂不支持。
