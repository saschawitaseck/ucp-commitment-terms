# Third-party files

These files are copied from other projects so the tests run offline. They are not covered by this repository's license (Apache-2.0, see `/LICENSE`) beyond what their own licenses allow.

| File | Source | License |
| :--- | :--- | :--- |
| `vendor/aappoint-attendance-2026-11-27.json` | https://aappoint.me/ucp/2026-11-27/schemas/attendance.json (AAppoint, Ratapon Narkvichian) | CC BY 4.0 |
| `cross-checks/aappoint-attendance-live-2026-12-07.json` | The same schema, fetched live on 7 Dec 2026 (identical to the vendored copy apart from the fetch) | CC BY 4.0 |
| `defects/aappoint-attendance-final-state-and-arriving-party.diff` | A diff against that schema, so it contains the schema's text | CC BY 4.0 |
| `vendor/policy.json`, `vendor/description.json`, `vendor/reverse_domain_name.json`, `vendor/payment_schedule.json`, `vendor/amount.json` | https://github.com/Universal-Commerce-Protocol/ucp, `source/schemas/common/types/` (the last two from commit `72d6977`) | Apache-2.0 |
| `defects/usp-9.1.1-idempotency-scope.diff`, `defects/usp-withdrawal-waiver-label.diff` | Proposed diffs against https://github.com/wix/universal-scheduling-protocol (`specification.md` and one test vector), so they contain a few lines of those files as context | Apache-2.0 |

`cross-checks/*.out` and `cross-checks/*.result*.json` are outputs of our own scripts run over other people's public data (Neighborhood Registry's dataset is CC BY 4.0); they quote counts and a few values, not the data.
