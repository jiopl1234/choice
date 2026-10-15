"""Explicit offline replay or real judge with scripted experience construction."""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

from choice.evaluation_cases import run_evaluation
from choice.pricing import load_prices


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(
        description="中文案例：默认离线回放，--live 才启用真实裁判/核验。"
    )
    parser.add_argument(
        "--corpus", type=Path, default=root / "fixtures/evaluation/chinese_daily_cases.json"
    )
    parser.add_argument("--case", action="append", dest="case_ids", help="例如 ZH04；可重复指定。")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--order", choices=("declared", "reverse", "both"), default="declared")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--prices", type=Path, default=root / "config/pricing.json")
    parser.add_argument(
        "--goodwill-profile", choices=("grounded_text", "source_bound", "source_reviewed")
    )
    parser.add_argument(
        "--live", action="store_true", help="真实裁判、脚本构造经历；需要完整显式配置。"
    )
    arguments = parser.parse_args()
    output = arguments.output or root / "artifacts/runtime/judge-quality" / (
        datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
    )
    orders: tuple[Literal["declared", "reverse"], ...] = (
        ("declared", "reverse")
        if arguments.order == "both"
        else ("reverse",)
        if arguments.order == "reverse"
        else ("declared",)
    )
    try:
        report = run_evaluation(
            arguments.corpus,
            output,
            case_ids=arguments.case_ids,
            repeat=arguments.repeat,
            orders=orders,
            live=arguments.live,
            goodwill_profile=arguments.goodwill_profile,
            prices=load_prices(arguments.prices),
        )
    except (ValueError, OSError):
        # Never echo raw configuration, credentials, URLs or remote diagnostics.
        report = {
            "status": "not_run",
            "quality_status": "not_run",
            "runs": [],
            "reason": "语料、参数或输出目录无效；未完成评估。",
            "cost_status": "unknown",
        }
        output.mkdir(parents=True, exist_ok=True)
        if not (output / "report.json").exists():
            (output / "report.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        else:
            report["existing_report_preserved"] = True
    print(
        json.dumps(
            {
                "status": report["status"],
                "quality_status": report["quality_status"],
                "runs": len(report["runs"]),
                "report": str(output / "report.json"),
                "existing_report_preserved": report.get("existing_report_preserved", False),
            },
            ensure_ascii=False,
        )
    )
    return 0 if report["status"] == "replayed" else 2 if report["status"] == "not_run" else 1


if __name__ == "__main__":
    raise SystemExit(main())
