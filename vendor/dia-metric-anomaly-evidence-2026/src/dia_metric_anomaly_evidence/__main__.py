"""CLI entry for python -m dia_metric_anomaly_evidence."""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from typing import NoReturn, assert_never

from dia_metric_anomaly_evidence.constants import DISCLAIMER, SKILL_VERSION
from dia_metric_anomaly_evidence.exceptions import SkillError
from dia_metric_anomaly_evidence.pipeline import dispatch
from dia_metric_anomaly_evidence.schemas import (
    Action,
    DiagnoseRequest,
    DiagnoseResponse,
    ErrorResponse,
    ListRulesResponse,
)


@dataclass(frozen=True, slots=True)
class CliConfig:
    """Typed CLI configuration."""

    table_path: str | None
    action: Action
    rule_pack: str
    output_format: str
    entity_col: str
    period_col: str
    metric_col: str
    value_col: str
    sandbox_root: str | None
    expected_columns: list[str] | None


def _localize_argument_error(message: str) -> str:
    invalid_choice = re.fullmatch(
        r"argument ([^:]+): invalid choice: (.+?) \(choose from (.+)\)",
        message,
    )
    if invalid_choice is not None:
        option, value, choices = invalid_choice.groups()
        return f"参数 {option} 的值 {value} 无效；可选值：{choices}"

    missing_value = re.fullmatch(
        r"argument ([^:]+): expected (?:one|at least one|at most one) argument",
        message,
    )
    if missing_value is not None:
        return f"参数 {missing_value.group(1)} 缺少值"

    unrecognized = re.fullmatch(r"unrecognized arguments?: (.+)", message)
    if unrecognized is not None:
        return f"无法识别的参数：{unrecognized.group(1)}"

    required = re.fullmatch(r"the following arguments are required: (.+)", message)
    if required is not None:
        return f"缺少必需参数：{required.group(1)}"

    return "命令行参数无效"


class ChineseArgumentParser(argparse.ArgumentParser):
    """Return parse failures through the CLI's structured JSON boundary."""

    def error(self, message: str) -> NoReturn:
        raise SkillError(
            message=_localize_argument_error(message),
            error_code="cli_argument_error",
        )


def parse_args(argv: list[str] | None = None) -> CliConfig:
    """Parse CLI arguments."""
    parser = ChineseArgumentParser(prog="dia-metric-anomaly-evidence")
    parser.add_argument("--version", action="version", version=f"%(prog)s {SKILL_VERSION}")
    parser.add_argument(
        "--table",
        type=str,
        default=None,
        help="指标表 CSV（或 XLSX）路径",
    )
    parser.add_argument(
        "--action",
        type=str,
        default=Action.diagnose.value,
        choices=[a.value for a in Action],
    )
    parser.add_argument("--rule-pack", type=str, default="example_default")
    parser.add_argument(
        "--format",
        type=str,
        default="json",
        choices=["json", "markdown", "both"],
    )
    parser.add_argument("--entity-col", type=str, default="entity_id")
    parser.add_argument("--period-col", type=str, default="period")
    parser.add_argument("--metric-col", type=str, default="metric")
    parser.add_argument("--value-col", type=str, default="value")
    parser.add_argument(
        "--sandbox-root",
        type=str,
        default=None,
        help="路径沙箱根目录（默认：当前目录）",
    )
    parser.add_argument(
        "--expected-columns",
        type=str,
        default=None,
        help="用于漂移检查的预期列名，以英文逗号分隔",
    )
    ns = parser.parse_args(argv)
    expected: list[str] | None = None
    if ns.expected_columns:
        expected = [c.strip() for c in str(ns.expected_columns).split(",") if c.strip()]
    return CliConfig(
        table_path=str(ns.table) if ns.table is not None else None,
        action=Action(str(ns.action)),
        rule_pack=str(ns.rule_pack),
        output_format=str(ns.format),
        entity_col=str(ns.entity_col),
        period_col=str(ns.period_col),
        metric_col=str(ns.metric_col),
        value_col=str(ns.value_col),
        sandbox_root=str(ns.sandbox_root) if ns.sandbox_root is not None else None,
        expected_columns=expected,
    )


def request_from_config(cfg: CliConfig) -> DiagnoseRequest:
    """Build request from CLI config."""
    return DiagnoseRequest(
        action=cfg.action,
        table_path=cfg.table_path,
        entity_col=cfg.entity_col,
        period_col=cfg.period_col,
        metric_col=cfg.metric_col,
        value_col=cfg.value_col,
        rule_pack_id=cfg.rule_pack,
        sandbox_root=cfg.sandbox_root,
        expected_columns=cfg.expected_columns,
    )


def _write_success(result: DiagnoseResponse | ListRulesResponse, fmt: str) -> None:
    if isinstance(result, ListRulesResponse):
        sys.stdout.write(result.model_dump_json())
        sys.stdout.write("\n")
        return
    if fmt == "markdown":
        sys.stdout.write(result.report_markdown)
        if not result.report_markdown.endswith("\n"):
            sys.stdout.write("\n")
        return
    if fmt == "both":
        payload = result.model_dump(mode="json")
        # Keep markdown field in JSON for both mode as well.
        sys.stdout.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
        sys.stdout.write("\n")
        sys.stdout.write("---MARKDOWN---\n")
        sys.stdout.write(result.report_markdown)
        if not result.report_markdown.endswith("\n"):
            sys.stdout.write("\n")
        return
    # json
    sys.stdout.write(result.model_dump_json())
    sys.stdout.write("\n")


def main(argv: list[str] | None = None) -> int:
    """CLI main; structured errors only, never traceback as sole output."""
    try:
        cfg = parse_args(argv)
        req = request_from_config(cfg)
        result = dispatch(req)
        match result:
            case ErrorResponse() as err:
                sys.stdout.write(err.model_dump_json())
                sys.stdout.write("\n")
                return 2
            case DiagnoseResponse() as ok:
                _write_success(ok, cfg.output_format)
                return 0
            case ListRulesResponse() as listed:
                _write_success(listed, cfg.output_format)
                return 0
            case unreachable:
                assert_never(unreachable)
    except SkillError as exc:
        err = ErrorResponse(
            error_code=exc.error_code,
            message=str(exc),
            disclaimer=DISCLAIMER,
        )
        sys.stdout.write(err.model_dump_json())
        sys.stdout.write("\n")
        return 2
    except Exception as exc:
        err = ErrorResponse(
            error_code="unexpected_error",
            message=str(exc),
            disclaimer=DISCLAIMER,
        )
        sys.stdout.write(err.model_dump_json())
        sys.stdout.write("\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
