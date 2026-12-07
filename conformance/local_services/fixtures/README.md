# Local services fixtures and test hooks

The local services tests run against any business that advertises
`dev.usp-protocol.services.bookings` in its discovery profile. Tests for
behavior outside the protocol (time passing, a buyer reconfirming a quotation,
someone arriving at the door) use test-only hooks, guarded by the
`Simulation-Secret` header exactly like `/testing/simulate-shipping` in the
shopping tests. A server without the hooks still runs every test that needs
none; the rest skip with `skip_no_trigger`.

## Fixture files

| File | Purpose |
|---|---|
| `stub_business/conformance_input.json` | Version and required capabilities for the reference stub |
| `stub_business/test_fixtures.json` | `simulation_hooks` (bool) and `concurrent_requests` (int, default 16) |
| `withdrawal/*.json` | One withdrawal-deadline case each: `law` (the primary source), `scenario`, `concluded_at`, `expect_withdrawal_deadline` (an instant or `null`), `why`, and the `wrong_answers` a plausible implementation gives |

## Hooks (all `POST`, all require `Simulation-Secret`)

| Path | Body | Effect |
|---|---|---|
| `/testing/clock` | `{"set": RFC 3339}` or `{"advance": ISO 8601 duration}` | Moves the business's clock. Hold expiry, offer expiry and settlement run on this clock. |
| `/testing/scenario` | `{"kind": "appointment" \| "group" \| "venue_date" \| "dst_day", "starts": [...], "tz", "buyer_tz", "capacity", "duration_min", "jurisdiction", "sale_context", "exemption", "policy", "quote", "date"}` | Provisions a fresh service and its slots for one test; returns `service_id`, `slot_ids` and, with `quote`, `quote_id`. |
| `/testing/quotes/{id}/reconfirm` | `{}` | The business reconfirms a quotation the buyer accepted after it expired. |
| `/testing/policy` | `{"service_id", "policy"}` | Changes the business's current policy (to show terms already agreed do not move). |
| `/testing/attendance` | `{"booking_id", "event": "attest_arrival" \| "business_no_show" \| "provider_arrived", ...}` | Records what happened at the door. |

## Withdrawal fixtures

Each case names the rule it is read from (Directive 2011/83/EU Art. 9 with
Regulation 1182/71 Art. 3(4); 16 CFR 429.0(f) and 429.1) and the instant the
period ends, as the exclusive bound in the buyer's zone. A case with
`"status": "open-question"` is recorded but skipped until the council decides
it. Public holidays are listed per jurisdiction in the reference stub; a
business under test computes its own.
