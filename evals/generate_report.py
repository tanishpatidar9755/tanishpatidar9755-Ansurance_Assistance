"""Execute tool-wise Pytest evaluations and generate evals/EVALUATION_REPORT.md."""

from collections import defaultdict
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from typing import Any

import pytest

IST = timezone(timedelta(hours=5, minutes=30))

TOOL_MODULES: list[tuple[str, str]] = [
    ("test_eval_check_balance.py", "Check Balance"),
    ("test_eval_make_payment.py", "Make Payment"),
    ("test_eval_payment_history.py", "Payment History"),
    ("test_eval_add_payment_method.py", "Add Payment Method"),
    ("test_eval_update_payment_method.py", "Update Payment Method"),
    ("test_eval_enroll_autopay.py", "Enroll AutoPay"),
    ("test_eval_intent_detection.py", "Intent Detection"),
    ("test_eval_verification_flow.py", "Verification Flow"),
    ("test_eval_wrapup_menu.py", "Wrap-up Menu"),
]


class _ResultCollector:
    """Pytest plugin that records actual pass/fail outcomes per test file."""

    def __init__(self) -> None:
        self.counts: dict[str, dict[str, int]] = defaultdict(lambda: {"passed": 0, "failed": 0})
        self.failures: list[dict[str, str]] = []

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if report.when != "call":
            return
        file_name = Path(report.fspath).name
        if report.passed:
            self.counts[file_name]["passed"] += 1
        elif report.failed:
            self.counts[file_name]["failed"] += 1
            self.failures.append({"nodeid": report.nodeid, "reason": str(report.longreprtext)[:300]})


def generate_tool_evaluation_report(
    eval_dir: str = "evals/tools",
    report_md_path: Path = Path("evals/EVALUATION_REPORT.md"),
    report_json_path: Path = Path("evals/latest_tool_report.json"),
) -> dict[str, Any]:
    """Run Pytest tool evaluations and write Markdown + JSON reports from actual results."""
    collector = _ResultCollector()
    exit_code = pytest.main([eval_dir, "-q", "--tb=short"], plugins=[collector])

    rows: list[dict[str, Any]] = []
    total_tests = 0
    total_passed = 0
    total_failed = 0

    for filename, display_name in TOOL_MODULES:
        passed = collector.counts[filename]["passed"]
        failed = collector.counts[filename]["failed"]
        total = passed + failed
        accuracy = round((passed / total) * 100, 1) if total > 0 else 0.0
        rows.append(
            {
                "tool": display_name,
                "file": filename,
                "total": total,
                "passed": passed,
                "failed": failed,
                "accuracy": accuracy,
            }
        )
        total_tests += total
        total_passed += passed
        total_failed += failed

    generated_at = datetime.now(IST).isoformat()
    payload = {
        "generated_at": generated_at,
        "pytest_exit_code": int(exit_code),
        "total_tests": total_tests,
        "total_passed": total_passed,
        "total_failed": total_failed,
        "tools": rows,
        "failures": collector.failures,
    }

    report_json_path.parent.mkdir(parents=True, exist_ok=True)
    report_json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    lines = [
        "# Tool-Wise Evaluation Report",
        "",
        f"Generated at (IST): `{generated_at}`",
        "",
        "| Tool | Total Tests | Passed | Failed | Accuracy |",
        "|---|---:|---:|---:|---:|",
    ]
    for r in rows:
        lines.append(
            f"| {r['tool']} | {r['total']} | {r['passed']} | {r['failed']} | {r['accuracy']:.1f}% |"
        )

    lines.extend(
        [
            "",
            f"**Total Executed:** {total_tests} | **Passed:** {total_passed} | **Failed:** {total_failed}",
            "",
            "## Scope Notes",
            "- `Update AutoPay / Manage AutoPay` is not implemented in `app/tools/billing_tools.py` or `requirement.md` and was intentionally not created.",
            "- All tool-wise evaluations run deterministically offline on isolated temporary SQLite databases (`eval_db`).",
            "- Separate live-LLM intent & trajectory evaluation is available via `python -m scripts.run_eval`.",
        ]
    )

    if collector.failures:
        lines.extend(["", "## Failures"])
        for fail in collector.failures:
            lines.append(f"- `{fail['nodeid']}`: {fail['reason']}")

    report_md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return payload


def main() -> None:
    """CLI entrypoint to run tool-wise evaluations and print the report table."""
    result = generate_tool_evaluation_report()
    print("| Tool | Total Tests | Passed | Failed | Accuracy |")
    print("|---|---:|---:|---:|---:|")
    for r in result["tools"]:
        print(f"| {r['tool']} | {r['total']} | {r['passed']} | {r['failed']} | {r['accuracy']:.1f}% |")
    print(f"\nReport saved to evals/EVALUATION_REPORT.md and evals/latest_tool_report.json")


if __name__ == "__main__":
    main()
