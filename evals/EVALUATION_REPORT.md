# Tool-Wise Evaluation Report

Generated at (IST): `2026-12-28T19:07:12.276424+05:30`

| Tool | Total Tests | Passed | Failed | Accuracy |
|---|---:|---:|---:|---:|
| Check Balance | 11 | 11 | 0 | 100.0% |
| Make Payment | 10 | 10 | 0 | 100.0% |
| Payment History | 7 | 7 | 0 | 100.0% |
| Add Payment Method | 8 | 8 | 0 | 100.0% |
| Update Payment Method | 7 | 7 | 0 | 100.0% |
| Enroll AutoPay | 8 | 8 | 0 | 100.0% |
| Intent Detection | 10 | 10 | 0 | 100.0% |
| Verification Flow | 10 | 10 | 0 | 100.0% |
| Wrap-up Menu | 6 | 6 | 0 | 100.0% |

**Total Executed:** 77 | **Passed:** 77 | **Failed:** 0

## Scope Notes
- `Update AutoPay / Manage AutoPay` is not implemented in `app/tools/billing_tools.py` or `requirement.md` and was intentionally not created.
- All tool-wise evaluations run deterministically offline on isolated temporary SQLite databases (`eval_db`).
- Separate live-LLM intent & trajectory evaluation is available via `python -m scripts.run_eval`.
