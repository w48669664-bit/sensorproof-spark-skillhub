#!/usr/bin/env python3
"""CLI wrapper that injects package src onto sys.path (no editable install)."""

from __future__ import annotations

import sys
from pathlib import Path


def main() -> int:
    """Forward argv to package CLI after path bootstrap."""
    skill_root = Path(__file__).resolve().parents[1]
    src = skill_root / "src"
    sys.path.insert(0, str(src))
    from dia_metric_anomaly_evidence.__main__ import main as cli_main

    return int(cli_main(sys.argv[1:]))


if __name__ == "__main__":
    raise SystemExit(main())
