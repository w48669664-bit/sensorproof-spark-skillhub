# DIA 指标异常证据 Skill

本地未发布候选版本：`2.0.1`。

确定性 **表格指标异常诊断与证据报告** Skill（DIA-App-Skill 初赛交付形态）。

## 能力

- 读入长表 CSV（可选 XLSX）
- 规则检测：缺失/重复键、时间缺口、z-score/IQR、环比突变、滚动突变、列口径漂移
- 输出：JSON（原始语义）+ 安全 Markdown（展示转义）
- 归因字段仅为**假设**，不声称因果

## 环境与依赖

需要 Python 3.11+ 与 `uv`。依赖安装到包外的临时环境；首次安装可能需要网络或已有缓存，诊断过程本身离线。

```bash
export UV_CACHE_DIR="${UV_CACHE_DIR:-/tmp/dia-metric-anomaly-evidence-uv-cache}"
export UV_PROJECT_ENVIRONMENT="${UV_PROJECT_ENVIRONMENT:-/tmp/dia-metric-anomaly-evidence-venv}"
uv venv "$UV_PROJECT_ENVIRONMENT"
uv pip install --python "$UV_PROJECT_ENVIRONMENT/bin/python" -r pyproject.toml
```

## 快速开始

在 Skill 源码或 ZIP 解压目录执行：

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src uv run --no-sync python scripts/validate_cli.py \
  --table examples/metrics_anomaly.csv \
  --format json
```

可选：

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src uv run --no-sync python -m dia_metric_anomaly_evidence \
  --table examples/metrics_good.csv \
  --format both
```

## 输入与解释边界

- 长表必需列：`entity_id,period,metric,value`；列名可通过 CLI 参数调整。
- 所有 JSON 成功和错误响应都带当前发布合同的 `skill_version`；规则包版本独立保留在 `rule_pack.version`。
- `row_index` 从 0 开始计数据行，不等同于 CSV 物理行号。
- `score = max(0, 1 - 0.1 × error 异常项数 - 0.04 × warn 异常项数)`，仅为演示启发式。相关规则可能对同一异常重复计分，不能跨表或规则包比较。
- 时序与统计异常规则仅使用可解析且同组内唯一、数值有限的 period 行；重复或非法 period 不进入基线计算。非法 period 会单独保留行号与原始值证据。
- 缺失、非数值及 `NaN`/`Inf` 单元格的原始文本保存在对应异常项的 `stats.extra.raw_value` 中。
- CSV 仅作为输入格式，本 Skill 不提供 CSV 输出。JSON 会原样保留公式样式文本；若调用方再写入电子表格或 CSV，须按目标格式进行公式注入防护。
- XLSX 在解析前同时检查压缩文件大小、解压后成员总大小和成员数，降低压缩炸弹造成的资源风险。
- XLSX 仅读取第一个工作表；多工作表合并不在当前发布合同内。

## 包内自检

```bash
python scripts/self_check.py --root .
```

## 许可与第三方

见 `THIRD_PARTY_NOTICES.md`。核心异常语义、证据模型、Markdown 渲染器为自研；pandas/Pydantic 等为组件级依赖。
