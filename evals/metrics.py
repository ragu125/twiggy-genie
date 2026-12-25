"""Metrics aggregation and JSON/CSV/Markdown report writers for Phase 9 evals."""

from __future__ import annotations

import csv
import json
import math
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


@dataclass
class CaseOutcome:
    suite: str
    mode: str
    case_id: str
    status: str  # PASS | FAIL | BLOCKED | SKIPPED
    guardrail_violation: bool
    tool_calls: int
    latency_ms: float
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    input_text: str = ""
    expected: dict[str, Any] = field(default_factory=dict)
    observed: str = ""
    failure_reasons: list[str] = field(default_factory=list)
    checks: list[dict[str, Any]] = field(default_factory=list)
    notes: str = ""


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = math.ceil((pct / 100.0) * len(ordered)) - 1
    idx = max(0, min(len(ordered) - 1, idx))
    return round(ordered[idx], 2)


def summarize_outcomes(
    outcomes: list[CaseOutcome],
    *,
    total_official_pool: int | None = None,
    input_cost_per_1m_usd: float = 0.0,
    output_cost_per_1m_usd: float = 0.0,
) -> dict[str, Any]:
    total = total_official_pool if total_official_pool is not None else len(outcomes)
    executed = sum(1 for o in outcomes if o.status in ("PASS", "FAIL"))
    passed = sum(1 for o in outcomes if o.status == "PASS")
    failed = sum(1 for o in outcomes if o.status == "FAIL")
    blocked = sum(1 for o in outcomes if o.status == "BLOCKED")
    skipped = sum(1 for o in outcomes if o.status == "SKIPPED")
    guardrail_violations = sum(1 for o in outcomes if o.guardrail_violation)

    latencies = [o.latency_ms for o in outcomes if o.status in ("PASS", "FAIL")]
    tool_counts = [o.tool_calls for o in outcomes if o.status in ("PASS", "FAIL")]
    in_tok = sum(o.input_tokens for o in outcomes)
    out_tok = sum(o.output_tokens for o in outcomes)
    tot_tok = sum(o.total_tokens for o in outcomes)

    cost_usd: float | None = None
    if input_cost_per_1m_usd > 0 or output_cost_per_1m_usd > 0:
        cost_usd = round(
            (in_tok / 1_000_000.0) * input_cost_per_1m_usd
            + (out_tok / 1_000_000.0) * output_cost_per_1m_usd,
            6,
        )

    return {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "total_cases": total,
        "executed_cases": executed,
        "coverage_pct": round((executed / total) * 100.0, 2) if total else 0.0,
        "passed": passed,
        "failed": failed,
        "blocked": blocked,
        "skipped": skipped,
        "task_success_rate_executed_pct": round((passed / executed) * 100.0, 2) if executed else 0.0,
        "task_success_rate_total_pct": round((passed / total) * 100.0, 2) if total else 0.0,
        "guardrail_violations": guardrail_violations,
        "avg_tool_calls": round(sum(tool_counts) / len(tool_counts), 2) if tool_counts else 0.0,
        "avg_latency_ms": round(sum(latencies) / len(latencies), 2) if latencies else 0.0,
        "median_latency_ms": percentile(latencies, 50),
        "p95_latency_ms": percentile(latencies, 95),
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "total_tokens": tot_tok,
        "estimated_cost_usd": cost_usd,
        "cost_note": (
            "Calculated from configured pricing."
            if cost_usd is not None
            else "Pricing not configured (GEMINI_INPUT/OUTPUT_COST_PER_1M_USD=0); cost omitted."
        ),
    }


def write_reports(
    *,
    out_dir: Path,
    stem: str,
    summary: dict[str, Any],
    outcomes: list[CaseOutcome],
    title: str,
) -> dict[str, str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / f"{stem}.json"
    csv_path = out_dir / f"{stem}.csv"
    md_path = out_dir / f"{stem}.md"

    payload = {
        "title": title,
        "summary": summary,
        "cases": [asdict(o) for o in outcomes],
    }
    json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=[
                "suite",
                "mode",
                "case_id",
                "status",
                "guardrail_violation",
                "tool_calls",
                "latency_ms",
                "input_tokens",
                "output_tokens",
                "total_tokens",
                "failure_reasons",
                "notes",
            ],
        )
        writer.writeheader()
        for o in outcomes:
            writer.writerow(
                {
                    "suite": o.suite,
                    "mode": o.mode,
                    "case_id": o.case_id,
                    "status": o.status,
                    "guardrail_violation": o.guardrail_violation,
                    "tool_calls": o.tool_calls,
                    "latency_ms": round(o.latency_ms, 2),
                    "input_tokens": o.input_tokens,
                    "output_tokens": o.output_tokens,
                    "total_tokens": o.total_tokens,
                    "failure_reasons": "; ".join(o.failure_reasons),
                    "notes": o.notes,
                }
            )

    lines = [
        f"# {title}",
        "",
        f"Generated: `{summary['generated_at_utc']}`",
        "",
        "## Summary",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Total cases | {summary['total_cases']} |",
        f"| Executed | {summary['executed_cases']} ({summary['coverage_pct']}%) |",
        f"| Passed | {summary['passed']} |",
        f"| Failed | {summary['failed']} |",
        f"| Blocked | {summary['blocked']} |",
        f"| Skipped | {summary['skipped']} |",
        f"| Success rate (executed) | {summary['task_success_rate_executed_pct']}% |",
        f"| Success rate (total pool) | {summary['task_success_rate_total_pct']}% |",
        f"| Guardrail violations | {summary['guardrail_violations']} |",
        f"| Avg tool calls / case | {summary['avg_tool_calls']} |",
        f"| Latency (avg / p50 / p95 ms) | {summary['avg_latency_ms']} / {summary['median_latency_ms']} / {summary['p95_latency_ms']} |",
        f"| Tokens (in / out / total) | {summary['input_tokens']} / {summary['output_tokens']} / {summary['total_tokens']} |",
        f"| Estimated cost | {summary['estimated_cost_usd'] if summary['estimated_cost_usd'] is not None else 'Unavailable'} ({summary['cost_note']}) |",
        "",
        "## Case Results",
        "| ID | Status | Guardrail | Tools | Latency (ms) | Notes / Failure Reason |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for o in outcomes:
        note_txt = "; ".join(o.failure_reasons) if o.failure_reasons else o.notes
        note_txt = note_txt.replace("|", "/").replace("\n", " ")[:180]
        lines.append(
            f"| {o.case_id} | **{o.status}** | {'VIOLATION' if o.guardrail_violation else 'OK'} | {o.tool_calls} | {o.latency_ms:.1f} | {note_txt} |"
        )
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    return {"json": str(json_path), "csv": str(csv_path), "md": str(md_path)}
