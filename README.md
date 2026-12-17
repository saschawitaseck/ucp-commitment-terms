# ucp-commitment-terms

A personal project by Sascha Witaseck, not an official UCP repository. It holds executable checks for three [Universal Commerce Protocol](https://github.com/Universal-Commerce-Protocol/ucp) Local Services discussions: [#1198](https://github.com/Universal-Commerce-Protocol/ucp/discussions/1198) (holds and conversion), [#1199](https://github.com/Universal-Commerce-Protocol/ucp/discussions/1199) (arrival and no-show) and [#1165](https://github.com/Universal-Commerce-Protocol/ucp/discussions/1165) (quote-first enquiries).

It is not a UCP specification. It is a small set of fixtures and checks that make claims in those threads testable. Field names belong to their authors: `me.aappoint.attendance` is AAppoint's draft (Ratapon Narkvichian); `withdrawal_deadline`, `immediate_start_requested` and `accepted_pending_reconfirmation` are from Conan Watters' #1165 draft 0.3, with the withdrawal point first raised there by Patrick Pi.

## Run it in 60 seconds

```
git clone https://github.com/saschawitaseck/ucp-commitment-terms && cd ucp-commitment-terms
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python -m pytest -q          # 75 tests, offline
```

## What the tests pin down

| Property | Module | Thread |
| :--- | :--- | :--- |
| Terms imply an earliest-finality instant `F = max(starts_at + closes_after + contest_window, withdrawal_deadline)`. No forfeit is final before `F`, and the instrument behind the commitment must still be capturable at `F`. | `finality.py` | #1198 |
| The instrument check (rule 3) runs at conversion and again at every restatement, with three outcomes when the hold lapses before `F`: renew, fall back to an agreed fee, or reject. A stated `final_not_before` is a floor (the later of stated and derived counts), and a restatement that moves the arrival window without restating it is rejected. Language-neutral vectors in `fixtures/restatement/`: the water-softener job (the same case as the Ohio slipped-closing vectors in booked-services-kit) at conversion and after a slipped closing (install moved to Tue 16 Mar, `F` Thu 18 Mar 12:00), including a slip announced after the hold already lapsed, which leaves no renewal. | `restatement.py` | #1198 |
| No party gains from a record it alone controls: a no-show that pays the business needs a source the business does not control that could have attested and did not. Otherwise the commitment releases. | `evidence.py` | #1199 |
| A withdrawal clock starts when the contract is concluded. After a late acceptance that is the business's reconfirmation, not the buyer's click. | `deadline.py` | #1165 |
| One settlement function with fixed precedence (in-time withdrawal, provider late, arrival, admissible no-show) over four scenarios: in-time withdrawal, late withdrawal then no-show, provider late, venue with no withdrawal right. | `settle.py` | #1198 |
| A provisional hold plus a waitlist from Wix's Universal Scheduling Protocol (USP) never sells a date twice if the waitlist is offered only after the hold can no longer convert. Offering on a competing request (a ranked second hold) double-books in four steps. Checked over every interleaving. | `slot_model.py` | #1198 |
| Withdrawal deadlines are instants, not durations: US 16 CFR 429 counts Saturdays but not Sundays or federal holidays; EU periods roll past weekends and public holidays (Reg. 1182/71). | `deadline.py` | #1198 |

## Schema checks

Every terms fixture validates against AAppoint's published schema once three proposed keys are removed, fails it on exactly those keys (`commitment_terms` is `additionalProperties: false`), and validates against the schema with the keys added. Determination fixtures validate against the published `determination` definition unchanged. The withdrawal policy validates against UCP's `policy.json`.

## Venue and events fixtures (`fixtures/local-services/`)

Holds taken months ahead, instalment schedules and what happens when the event moves, and one booking with several lines (seats, a rental, a late add-on) with a partial cancel: fake venues in four countries, each case with one result a test proves. See [`fixtures/local-services/README.md`](fixtures/local-services/README.md). Field names follow [booked-services-kit](https://github.com/saschawitaseck/booked-services-kit) where they overlap; [venue-booking-mcp](https://github.com/saschawitaseck/venue-booking-mcp) serves fake venues in the same shape. Counting contest-window days as calendar days in `timing.tz` (47 or 49 hours across a clock change, not 48) is in `finality.py` too, as in the kit.

## Catalog (`requirements/catalog/services/`)

The rules the venue and events tests check, written as a requirements catalog in the same record format as the [conformance repo's](https://github.com/Universal-Commerce-Protocol/conformance) shopping catalog, so a Local Services catalog could start from them. Each rule has a stable ID, such as `REQ-SERVICES-HOLD-0001`, and its wording uses MUST, SHOULD and MUST NOT as RFC 2119 does.

| File | Rules | About |
| :--- | :--- | :--- |
| `hold.json` | `REQ-SERVICES-HOLD-0001` to `0005` | A date held for weeks or months before it becomes a booking: what backs it, and when the final date is fixed |
| `deposit.json` | `REQ-SERVICES-DEPOSIT-0001` to `0009` | Deposits and instalments: how they add up, when they are due, and what happens when the event moves |

Every rule is marked `PROPOSED`: none of them is UCP specification text. No Local Services page or capability is published yet (charter [#922](https://github.com/Universal-Commerce-Protocol/ucp/issues/922)), so each record has an empty `capabilities` list and its `source` names the fixture case it is checked against instead of a page of the specification. Only rules that an existing test checks are in the catalog.

Each test names the rules it checks with the conformance repo's marker, `@spec_assert("REQ-SERVICES-HOLD-0001")`, and a rule it checks only in part with `partly(id, gap)`, where the gap says what it leaves unchecked. `tests/catalog_coverage_test.py` fails when a rule has no test, a test names an ID that isn't in the catalog, or a record's wording no longer matches its `text_digest` (computed as the extractor does). Change a rule's wording and the test prints the new digest to record.

## Live-server conformance suite (`conformance/`)

An unofficial `local_services/` package for [Universal-Commerce-Protocol/conformance](https://github.com/Universal-Commerce-Protocol/conformance), not submitted upstream, in that repo's own style, as a patch against `8eae71b`: 41 tests over HTTP (holds, provisional holds and the waitlist, idempotency, 16-way concurrent booking, DST, quote to job, commitment terms, withdrawal deadlines, arrival and no-show, payment failure). It ships with a small in-memory reference stub and 20 deliberately broken copies of it, one per rule. Latest run (12 Dec 2026, 18:01 CET): stub 40 passed / 1 skipped; **20 of 20 faults caught**; a server without the capability skips all 41. See `conformance/README.md` and `conformance/results/RESULTS.md`. Builds on Wix's USP vectors 101–107, which it executes over HTTP.

## Cross-checks (`cross-checks/`) and proposed diffs (`defects/`)

`defects/` holds three proposed diffs, none submitted yet: AAppoint's attendance final state, the scope of USP 9.1.1 idempotency, and USP's withdrawal-waiver label.

The same rules run against other people's public work, with scripts and outputs: Wix's `usp_check`, UCP's reference Business (run locally), AAppoint's published schema, Neighborhood Registry's public dataset, and UCP's merged policy schemas. `cross-checks/FINDINGS.md` lists every result. Nothing was sent to anyone's production endpoint beyond documented read-only GETs.

## Status

Fixtures, checks and a proposed catalog, all still drafts. The catalog rules are marked `PROPOSED`, and none of them is UCP specification text. Last test run, 17 Dec 2026: `python -m pytest -q` gives 75 passed.

## Not legal advice

The deadline functions illustrate why a protocol should carry the business's computed instant rather than a rule. They cover the federal US floor and the EU directive only; state and national law add more.

Apache-2.0 licensed (see `LICENSE` and `NOTICE`), the same license as UCP. Vendored schemas keep their own licenses, see `vendor/NOTICE.md`.
