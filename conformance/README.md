# Local services booking conformance suite

A live-server conformance suite for local services booking, written as a
`local_services/` package for
[Universal-Commerce-Protocol/conformance](https://github.com/Universal-Commerce-Protocol/conformance)
in that repo's own style, plus a tiny reference stub and one deliberately broken
server per rule.

| Path | What it is |
|---|---|
| `local-services-suite.patch` | The PR diff against `conformance@8eae71b` (4 Dec 2026). Applies cleanly; `ruff check` and `ruff format --check` pass with the repo's config. |
| `local_services/` | The package the patch adds, for reading on GitHub (apply the patch to a `conformance` checkout to run it) |
| `reference_server/` | FastAPI in-memory stub (`server.py`), law helpers (`law.py`), and 20 faults selected with `FAULT=` |
| `run_matrix.py` | Runs the suite against the clean stub, then once per fault; writes `results/` |
| `results/RESULTS.md` | Latest matrix (Sat 12 Dec 2026, 18:01 CET): **clean 40 passed / 1 skipped / 0 failed; 20 of 20 faults caught**; a server without the capability: 41 skipped, 0 failed |
| `../cross-checks/` | The same rules run against other people's public work (see `FINDINGS.md`) |

## Run it

```bash
cd conformance        # this folder; the upstream clone goes inside it
uv venv .venv-suite && uv pip install --python .venv-suite/bin/python \
  absl-py httpx fastapi uvicorn pyyaml pydantic pytest
git clone https://github.com/Universal-Commerce-Protocol/conformance && \
  git -C conformance checkout 8eae71b && git -C conformance apply ../local-services-suite.patch
SIMULATION_SECRET=demo-only-not-a-secret ./serve.sh 8301 &          # clean stub
cd conformance && SIMULATION_SECRET=demo-only-not-a-secret \
  ../.venv-suite/bin/python runner.py --suite=local_services \
  --server_url=http://localhost:8301 \
  --conformance_input=local_services/fixtures/stub_business/conformance_input.json \
  --fixture_config=local_services/fixtures/stub_business/test_fixtures.json
cd .. && .venv-suite/bin/python run_matrix.py                    # the fault matrix
```

## Coverage

| Module | Rule (source) | Tests |
|---|---|---|
| `holds/hold_test` | USP §4.2 / §4.2.1, vectors 101, 102 (Wix) | 6 |
| `holds/provisional_hold_test` | #1198 v0.2; BFS replay of every buyer-side schedule (depth 6) | 3 |
| `waitlist/waitlist_test` | USP §11.1 | 2 |
| `idempotency/idempotency_test` | USP §9.1.1; UCP `signatures.md` key scope | 3 |
| `concurrency/double_booking_test` | 16 requests behind a barrier, one slot | 1 |
| `time/dst_test` | vector 103 (both US transitions) + EU 2027-03-28 | 6 |
| `quote/quote_conversion_test` | PR #930 + #1165 0.3 (late acceptance, reconfirmation clock) | 4 |
| `commitment/commitment_terms_test` | frozen terms; card authorization outlives F; finality | 4 |
| `withdrawal/withdrawal_deadline_test` | 6 primary-source fixtures (EU, US 429, `null`), 1 open question skipped | 6 |
| `attendance/no_show_evidence_test` | #1199 + "no party gains from a record it alone controls" | 4 |
| `payment/payment_failure_test` | Charter #922 Phase 1 (payment failure leaves no confirmed booking); UCP `payment_failed` | 2 |

## Prior work and credit

- **Wix USP** (`@yahalomran` and the USP team): vectors 101–107 and `tools/usp_check.py`
  are the charter's (#922) named prior work. They validate documents; this suite
  executes the same rules over HTTP. 101, 102 and 103 run directly and are credited
  in the docstrings.
- **AAppoint** (Ratapon Narkvichian): `me.aappoint.attendance` draft 2026-11-27 (CC BY 4.0).
- **PR #930** (`@isparsh510`): `dev.ucp.common.quote`.
- **#1165 0.3** (Conan Watters) and Patrick Pi's late-acceptance data.
- **Neighborhood Registry** (#1140): V1–V3 vectors (verification, not booking; not duplicated here).
- No booking or lodging tests exist in the conformance repo (GitHub search, 7 Dec 2026).

## Assumptions (each is the first thing to change when the TC decides)

| Assumption | Where | Why |
|---|---|---|
| USP capability names (`dev.usp-protocol.services.*`) | `capabilities.py` | Charter names USP as the starting text |
| `com.meetcarver.provisional_hold` | `capabilities.py` | Placeholder for #1198; marked PROPOSED |
| Withdrawal fields read from attendance `commitment_terms` | `commitment_terms_test` | AAppoint's schema closes that object; the likely home is a per-line UCP policy (see `../cross-checks/FINDINGS.md` #9) |
| Late acceptance: `expired` **or** `accepted_pending_reconfirmation` | `quote_conversion_test` | #930 and #1165 disagree; the test accepts either |
| Idempotency scoped per platform and operation | `idempotency_test` | UCP's rule; USP is silent (D3) |
| Markers are `outside_catalog` | every test | None of this is in the requirements catalog yet |
