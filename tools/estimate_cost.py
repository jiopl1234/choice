"""Price one preserved report without modifying its original records or calling an API."""

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from choice.pricing import estimate_cost, load_prices  # noqa: E402


def report_calls(report: dict[str, Any]) -> tuple[list[dict[str, Any]], bool, int]:
    if "calls" in report and "mode" in report:
        return report["calls"], report["mode"] == "live", 0
    if "runs" in report:
        calls = [call for run in report["runs"] for call in run.get("calls", [])]
        # Legacy live-complete exports rely on each call's explicit provenance.
        real = report.get("mode") == "live" or (
            "mode" not in report
            and any(c.get("usage_origin") == "reported_provider" for c in calls)
        )
        return calls, real, sum("calls" not in run for run in report["runs"])
    if isinstance(report.get("jobs"), dict) and "mode" in report:
        return (
            [call["result"] for job in report["jobs"].values() for call in job.get("calls", [])],
            report["mode"] == "live",
            sum("calls" not in job for job in report["jobs"].values()),
        )
    raise ValueError("Unsupported report shape; select an original run, not a summary bundle.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--prices", type=Path, default=ROOT / "config/pricing.json")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    content = args.report.read_bytes()
    calls, real, missing = report_calls(json.loads(content))
    result = {
        "source_report_sha256": hashlib.sha256(content).hexdigest(),
        "pricing_sha256": hashlib.sha256(args.prices.read_bytes()).hexdigest(),
        "network_requests": 0,
        "cost": estimate_cost(
            calls, load_prices(args.prices), real_usage=real, missing_ledgers=missing
        ),
    }
    encoded = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(encoded)
    else:
        print(encoded)


if __name__ == "__main__":
    main()
