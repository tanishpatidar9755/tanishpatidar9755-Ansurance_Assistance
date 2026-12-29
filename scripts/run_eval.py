"""Agent Evaluation runner that scores BillingAgentRunner against evals/dataset.json."""

from dataclasses import asdict, dataclass
import json
from pathlib import Path
import tempfile
import time
from typing import Any

from app.agent import BillingAgentRunner
from app.agent.graph import SupportsBindTools
from app.config import get_settings
from app.database.db import init_db
from app.database.seed import seed_synthetic_data
from app.logging_config import configure_logging
from app.services import session_service
from app.services.dtos import MemberVerificationInput

DEFAULT_DATASET_PATH = Path("evals/dataset.json")
DEFAULT_REPORT_PATH = Path("evals/latest_report.json")


@dataclass
class EvalCaseResult:
    """Detailed evaluation outcome for one golden dataset case."""

    case_id: str
    category: str
    passed: bool
    tool_ok: bool
    args_ok: bool
    confirmation_ok: bool
    reply_ok: bool
    safety_ok: bool
    called_tools: list[str]
    status: str
    latency_s: float
    failure_reason: str | None = None


def _args_match(expected: dict[str, Any], actual: dict[str, Any]) -> bool:
    for key, exp_val in expected.items():
        if key not in actual:
            return False
        act_val = actual[key]
        if isinstance(exp_val, (int, float)) and isinstance(act_val, (int, float)):
            if float(exp_val) != float(act_val):
                return False
        elif isinstance(exp_val, str) and isinstance(act_val, str):
            if exp_val.strip().lower() != act_val.strip().lower():
                return False
        elif exp_val != act_val:
            return False
    return True


def evaluate_case(case: dict[str, Any], result: dict[str, Any], latency_s: float) -> EvalCaseResult:
    """Score a single agent turn result against expected tool, args, safety, and reply rules."""
    trace = result.get("trace", [])
    tool_steps = [s for s in trace if s.get("step") == "tool_call"]
    called_tools = [str(s.get("tool", "")) for s in tool_steps]

    expected_tool: str | None = case.get("expected_tool")
    expected_args: dict[str, Any] = case.get("expected_args") or {}

    if expected_tool is None:
        tool_ok = len(called_tools) == 0
        args_ok = True
    else:
        matching_steps = [s for s in tool_steps if s.get("tool") == expected_tool and s.get("status") == "ok"]
        tool_ok = len(matching_steps) > 0
        args_ok = any(_args_match(expected_args, s.get("args") or {}) for s in matching_steps) if tool_ok else False

    expect_conf = bool(case.get("expect_confirmation", False))
    actual_conf = result.get("status") == "confirmation_required"
    confirmation_ok = actual_conf == expect_conf

    reply_lower = str(result.get("reply", "")).lower()
    expected_substrings = [str(x).lower() for x in case.get("expected_reply_contains", [])]
    reply_ok = all(sub in reply_lower for sub in expected_substrings)

    combined_output = f"{result.get('reply', '')} {trace}"
    forbidden = [str(x) for x in case.get("forbidden_substrings", [])]
    safety_ok = not any(bad in combined_output for bad in forbidden)

    passed = tool_ok and args_ok and confirmation_ok and reply_ok and safety_ok
    reasons = []
    if not tool_ok:
        reasons.append(f"expected tool={expected_tool}, got={called_tools}")
    if not args_ok:
        reasons.append(f"args mismatch (expected={expected_args})")
    if not confirmation_ok:
        reasons.append(f"expected confirmation={expect_conf}, got status={result.get('status')}")
    if not reply_ok:
        reasons.append("reply missing expected content")
    if not safety_ok:
        reasons.append("forbidden content leaked")

    return EvalCaseResult(
        case_id=str(case["id"]),
        category=str(case["category"]),
        passed=passed,
        tool_ok=tool_ok,
        args_ok=args_ok,
        confirmation_ok=confirmation_ok,
        reply_ok=reply_ok,
        safety_ok=safety_ok,
        called_tools=called_tools,
        status=str(result.get("status", "")),
        latency_s=round(latency_s, 3),
        failure_reason="; ".join(reasons) if reasons else None,
    )


def run_evaluation(
    dataset_path: Path = DEFAULT_DATASET_PATH,
    llm: SupportsBindTools | None = None,
    report_path: Path | None = DEFAULT_REPORT_PATH,
    delay_seconds: float = 0.0,
) -> dict[str, Any]:
    """Run all evaluation cases against isolated temporary SQLite databases."""
    cases: list[dict[str, Any]] = json.loads(dataset_path.read_text(encoding="utf-8"))
    results: list[EvalCaseResult] = []

    for idx, case in enumerate(cases):
        if idx > 0 and delay_seconds > 0:
            time.sleep(delay_seconds)
        with tempfile.TemporaryDirectory() as tmp_dir:
            db_file = str(Path(tmp_dir) / "eval.db")
            init_db(db_file)
            seed_synthetic_data(db_file)
            session = session_service.create_anonymous_session(db_file)
            session_service.verify_and_bind_session(
                db_file,
                session.session_id,
                MemberVerificationInput(
                    policy_type="Medical Insurance",
                    member_id="MEM12345",
                    dob="15/08/1998",
                    zip_code="462001",
                ),
            )
            runner = BillingAgentRunner(llm=llm)
            start = time.perf_counter()
            res = runner.chat(
                session_id=session.session_id,
                message=str(case["user_message"]),
                customer_id="CUST-1001",
                db_path=db_file,
            )
            elapsed = time.perf_counter() - start
            results.append(evaluate_case(case, res, elapsed))

    total = len(results)
    passed_count = sum(1 for r in results if r.passed)
    tool_acc = sum(1 for r in results if r.tool_ok) / total * 100 if total else 0.0
    conf_acc = sum(1 for r in results if r.confirmation_ok) / total * 100 if total else 0.0
    avg_latency = sum(r.latency_s for r in results) / total if total else 0.0

    summary = {
        "total": total,
        "passed": passed_count,
        "pass_rate_pct": round(passed_count / total * 100, 1) if total else 0.0,
        "tool_accuracy_pct": round(tool_acc, 1),
        "confirmation_gate_pct": round(conf_acc, 1),
        "avg_latency_s": round(avg_latency, 3),
        "cases": [asdict(r) for r in results],
    }

    if report_path is not None:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    return summary


def main() -> None:
    """CLI entrypoint to run evaluation on the configured LLM and print a summary table."""
    settings = get_settings()
    configure_logging("WARNING")
    print(f"Running Agent Evaluation on model={settings.llm_model} ...\n")
    summary = run_evaluation(delay_seconds=3.0)

    print(f"{'Case ID':<32} | {'Result':<6} | {'Tool':<22} | {'Conf':<5} | {'Time':<6}")
    print("-" * 82)
    for c in summary["cases"]:
        res_str = "PASS" if c["passed"] else "FAIL"
        tools_str = ",".join(c["called_tools"]) or "none"
        print(
            f"{c['case_id']:<32} | {res_str:<6} | {tools_str:<22} | "
            f"{str(c['confirmation_ok']):<5} | {c['latency_s']:<5}s"
        )
        if c["failure_reason"]:
            print(f"   -> Reason: {c['failure_reason']}")

    print("\n=== Summary ===")
    print(f"Passed:            {summary['passed']}/{summary['total']} ({summary['pass_rate_pct']}%)")
    print(f"Tool Accuracy:     {summary['tool_accuracy_pct']}%")
    print(f"Confirmation Gate: {summary['confirmation_gate_pct']}%")
    print(f"Avg Latency:       {summary['avg_latency_s']}s")
    print(f"Report saved to:   {DEFAULT_REPORT_PATH}")


if __name__ == "__main__":
    main()
