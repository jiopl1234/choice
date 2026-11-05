"""Observe a fresh 20+3 public session; default is explicitly offline."""

import argparse
import json
import sys
from pathlib import Path
from typing import Any
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from choice.capacity_probe import FixturePolicy, ProbeOptions, run_probe  # noqa: E402
from choice.pricing import load_prices  # noqa: E402


def render_markdown(report: dict[str, Any]) -> str:
    def display(value: Any) -> str:
        if value is None:
            return "未知"
        return f"{value:.3f}" if isinstance(value, float) else str(value)

    lines = [
        "# 会话容量观测报告",
        "",
        f"模式：**{report['mode']}**；运行状态：**{report['status']}**。",
        "真实模型容量未评定；中文自主质量未运行。离线 fixture 只证明报告流程。",
        "",
        f"请求时长 {display(report['requested_duration_seconds'])} 秒；"
        f"实测观测时长 {display(report.get('measured_wall_seconds'))} 秒；建议基准 3600 秒。",
        f"偏离说明：{report['deviation']}",
        f"原因：{report['reason'] or '观测时段已结束，不代表容量验收通过。'}",
        "",
        f"OS：{report['hardware']['os']}；Python：{report['hardware']['python']}；"
        f"逻辑 CPU：{display(report['hardware']['logical_cpu_count'])}；"
        f"物理内存：{display(report['hardware']['physical_memory_bytes'])} bytes。",
        f"CPU：{display(report['hardware']['processor'])}；"
        f"机器架构：{report['hardware']['machine']}。",
        f"Git：{display(report['code']['commit'])}；dirty={display(report['code']['dirty'])}。",
        f"公共目录 SHA256：{display(report.get('catalog_sha256'))}。",
        "",
        "| 候选 | 模板版本 | NPC | 模式 | 实际模拟 ms | 采样最高 backlog | 采样最高 lag ms |",
        "|---|---|---:|---|---:|---:|---:|",
    ]
    for event in report.get("workload", []):
        lines.append(
            f"| {event['template_id']} | {event['template_version']} | {event['npc_count']} | "
            f"{event.get('actual_mode', event['expected_mode'])} | "
            f"{display(event.get('simulated_ms'))} | "
            f"{display(event.get('sampled_peak_backlog'))} | "
            f"{display(event.get('sampled_peak_lag_ms'))} |"
        )
    attributed = [event for event in report.get("workload", []) if "npc_actions" in event]
    if attributed:
        lines.extend(
            ["", "逐 NPC 行动归属（来自 /v1/usage 中带 npc_id 的 npc_decision 记录）：", ""]
        )
        for event in attributed:
            acting = event["npc_actions"]
            idle = acting["npcs_without_adopted_action"]
            lines.append(
                f"- {event['template_id']}：{acting['npc_count']} 人中至少一次被采用的行动 "
                f"{acting['adopted_action_npc_count']} 人（被采用行动共 "
                f"{acting['adopted_actions']} 次，无 npc_id 的 "
                f"{acting['actions_without_npc_id']} 次）；"
                f"无被采用行动的 NPC：{', '.join(idle) if idle else '无'}。"
            )
        lines.append("观测时段内无被采用行动不等于该 NPC 故障，也不代表它长期不行动。")
    metrics = report.get("metrics")
    if metrics:
        lines.extend(
            [
                "",
                f"采样最高 active={metrics['sampled_active_peak']}、"
                f"queue={metrics['sampled_queue_peak']}；不是未采样瞬间的精确峰值。",
                "",
                "| 角色 | 调用记录 | 实际请求 | 延迟 p50/p95/max ms "
                "| 排队 p50/p95/max ms | 未知延迟记录 |",
                "|---|---:|---:|---|---|---:|",
            ]
        )
        for role, data in metrics["by_role"].items():
            latency = "/".join(display(data["latency_ms"][key]) for key in ("p50", "p95", "max"))
            wait = "/".join(display(data["queue_wait_ms"][key]) for key in ("p50", "p95", "max"))
            lines.append(
                f"| {role} | {data['call_records']} | {data['requests']} | {latency} | {wait} | "
                f"{data['latency_missing_records']} |"
            )
        data = metrics["all_calls"]
        lines.extend(
            [
                "",
                f"采用 {data['adopted']}；未采用 {data['discarded']}；"
                f"仍未确定采用 {data['adoption_pending']}。",
                f"调用失败分类：{json.dumps(data['failures'], ensure_ascii=False)}。",
                "采样任务失败分类："
                f"{json.dumps(metrics['observed_job_failures'], ensure_ascii=False)}。",
                f"未知 usage 请求：{metrics['unknown_usage_requests']}；"
                f"准入 token 估计：{metrics['estimated_tokens']}，不是实耗。",
                "",
                "| Token 字段 | 已报告小计 | 已知记录 | 未知记录 |",
                "|---|---:|---:|---:|",
            ]
        )
        for name, data in metrics["tokens"].items():
            lines.append(
                f"| {name} | {display(data['known_subtotal'])} | {data['known_records']} | "
                f"{data['unknown_records']} |"
            )
        cost = metrics["cost"]
        lines.extend(
            [
                "",
                "费用估算（非账单）：" + json.dumps(cost, ensure_ascii=False),
                "fixture 的 usage 字段为合成 HTTP 响应，不能换算真实账单。",
            ]
        )
    lines.extend(["", "安全配置：", ""])
    for provider, config in report.get("provider_config", {}).items():
        lines.append(f"- {provider}: {json.dumps(config, ensure_ascii=False, sort_keys=True)}")
    lines.extend(["", "覆盖范围：", ""])
    for name, scope in report["coverage"].items():
        lines.append(f"- {name}: {scope}")
    lines.extend(
        [
            "",
            f"停止/保存：{json.dumps(report['cleanup'], ensure_ascii=False)}。",
            "原始 JSON 保留连续采样、已观察任务窗口与最终公共用量；不声称拥有完整未采样队列历史。",
            "本报告不关闭工单 11/23 的真实模型、约一小时容量与整体验收待办。",
            "",
        ]
    )
    return "\n".join(lines)


def write_report(report: dict[str, Any], output: Path) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f"{output.name}.{uuid4().hex}.tmp")
    temporary.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    temporary.replace(output)
    markdown = output.with_suffix(".md")
    markdown.write_text(render_markdown(report), encoding="utf-8")
    return markdown


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--fixture", action="store_true", help="Explicit offline mode (default)")
    modes.add_argument(
        "--live", action="store_true", help="Requires complete live env configuration"
    )
    parser.add_argument(
        "--duration", type=float, default=None, help="Seconds: fixture default10/live3600"
    )
    parser.add_argument("--sample-interval", type=float, default=0.5)
    parser.add_argument("--usage-interval", type=float, default=10.0)
    parser.add_argument("--fixture-delay-ms", type=float, default=40.0)
    parser.add_argument("--fixture-failure-every", type=int, default=0)
    parser.add_argument("--timeout", type=float, default=None)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--prices", type=Path, default=ROOT / "config/pricing.json")
    args = parser.parse_args(argv)
    duration = args.duration if args.duration is not None else (3600.0 if args.live else 10.0)
    try:
        prices = load_prices(args.prices)
        options = ProbeOptions(
            duration_seconds=duration,
            sample_interval_seconds=args.sample_interval,
            usage_interval_seconds=args.usage_interval,
            live=args.live,
            fixture=FixturePolicy(args.fixture_delay_ms / 1000, args.fixture_failure_every),
            timeout_seconds=args.timeout,
        )
    except (ValueError, OSError) as error:
        parser.error(str(error))
    output = args.output or ROOT / "artifacts" / "runtime" / (
        "capacity-live.json" if args.live else "capacity-fixture.json"
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    database = output.parent / f"{output.stem}-{uuid4().hex}.sqlite3"
    report = run_probe(options, database, prices=prices)
    markdown = write_report(report, output)
    print(f"{report['mode']} {report['status']}: {output.resolve()}")
    print(f"报告：{markdown.resolve()}；真实容量未评定，质量/费用未获实测结论。")
    if report["reason"]:
        print(f"停止原因：{report['reason']}")
    return 0 if report["status"] == "completed" else 2


if __name__ == "__main__":
    configure_output = getattr(sys.stdout, "reconfigure", None)
    if configure_output is not None:
        configure_output(encoding="utf-8")
    raise SystemExit(main())
