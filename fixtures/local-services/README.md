# Venue and events fixtures (UCP Local Services)

Fake bookings for a vineyard in Melbourne, a venue in Lisbon, a concert hall in Osaka and a workshop room in Hamburg, run through this repository's checks (`ucp_commitment/finality.py`, `restatement.py`, `deadline.py`, `settle.py`) by `tests/test_local_services.py`. Each case carries one result that the test proves, in its `result` field. All data is invented: `.example` domains, no real people or venues.

| Fixture | Case | The result a test proves |
| :--- | :--- | :--- |
| `long-lead-hold.json` | `melbourne_vineyard_hold_120_days` | A hold that runs 120 days, taken with a 30-day card authorization, has nothing behind it for the last 90. Converting on the last day does not help: F is more than 185 days after the longest authorization window lapses, so at conversion the terms need a captured deposit (nothing to lapse), an agreed-fee fallback or a renewal clause. |
| | `lisbon_hold_until_four_days_before_the_event` | F is not a property of the hold. The withdrawal period starts when the buyer converts, so one hold gives an F anywhere from Tue 28 Sep 17:00 to Thu 7 Oct 00:00. Converting one day later moves F by two days when the 14th day is 5 October, a Portuguese public holiday. To leave F alone, the hold has to expire 12 days before the event. |
| `deposit-schedule.json` | `fixed_dates_the_event_moves_earlier` | Four instalments with fixed dates; the event moves up four months. F is restated, and 40% of the price (720,000 yen) is now due after F, when nothing covers it any more. |
| | `instalments_that_follow_the_event` | Tying the instalments to the event removes those, but one is then due nearly 24 days before the move was made. An earlier move needs a rule for what is already due: a fixed-date schedule can't move earlier than 16 Aug, an anchored one not earlier than 90 days from now. |
| `group-booking.json` | `withdrawal_of_the_add_on_alone` | Four seats added five days before the event have their own 14 days, which end on Whit Monday and so run to the end of Tue 18 May. With one withdrawal deadline for the whole booking, that makes everything releasable, and a withdrawal on 6 May turns a 390.00 euro forfeit into nothing. With a deadline per line only the add-on is released. UCP's common policy type already scopes a policy to line items with `applies_to` (`vendor/policy.json`, `cross-checks/FINDINGS.md` #9), so a per-line deadline needs no new mechanism. |
| | `partial_cancel_that_moves_final_not_before` | A partial cancel moves F only if it removes the line that sets F. Cancel the 8 seats or the projector and F stays put, past the card authorization. Cancel the late 4 seats and F drops from Wed 19 May to Mon 10 May, the authorization covers it, and the booking's withdrawal deadline goes back to 16 March. |

`cross-checks/booked_services_kit.py` runs the same records through [booked-services-kit](https://github.com/saschawitaseck/booked-services-kit), a separate implementation of the same rules: the two agree on all 14 F and withdrawal-deadline values (`cross-checks/booked_services_kit.out`).

## Field names

UCP has no published Local Services schema yet (charter [#922](https://github.com/Universal-Commerce-Protocol/ucp/issues/922)), so the booking record is not a UCP object. Two things overlap with what exists:

- **Instalments are UCP's own.** Each entry in `payment.schedules` validates as a `payment_schedule` from `dev.ucp.common.payment.terms` (`id`, `type`, `description`, `due_at`, `amount`; vendored from UCP `72d6977`, checked in `test_every_instalment_is_a_ucp_payment_schedule`). `kind`, `paid_at` and `due_rule` are extra members, which that schema allows. Amounts are in the currency's minor unit, so the Osaka amounts are whole yen. UCP says `due_at` is supplementary to the buyer-facing `description`; `due_rule` is the machine-readable form of a description such as "30 days before the event", which is what lets `due_at` be re-derived when the event moves.
- **The rest follows booked-services-kit's** [booking record](https://github.com/saschawitaseck/booked-services-kit/blob/main/docs/booking-record.md): `concluded_at`, `price`, `timing` (with `tz`), `withdrawal` (`rule`, `jurisdiction`, `tz`, `deadline`), `payment.instrument`, `payment.on_instrument_lapse`, `final_not_before`, `restated_at`. Those in turn come from #1198 and #1165.

Three members are new and just as provisional: `hold` (a date held before the booking exists), `due_rule`, and `lines` (a rental item or a block of seats, each with its own `concluded_at` and `withdrawal`). Instrument type names are this repository's (`finality.AUTH_VALIDITY_DAYS`); booked-services-kit names card authorizations differently.

[venue-booking-mcp](https://github.com/saschawitaseck/venue-booking-mcp) is a small MCP server with fake venues that returns records of this shape.

## What they assume

- Each fixture states the rule it assumes. The Lisbon and Hamburg cases assume the 14-day right of Directive 2011/83/EU Art. 9 applies to the service. Whether a given venue date, rental or seat block falls under the exemption in Art. 16(l) is a legal question these fixtures do not answer, and nothing here is legal advice.
- The Hamburg add-on is modelled as its own contract, concluded when it is added. Whether a late addition to a booking is a new contract or an amendment is a legal question too; the fixture shows what follows if it is the first.
- The records are not validated against a JSON schema: there is none for these shapes yet. The checks read them directly, and the tests pin every value.
- Authorization windows are the table in `finality.py`, which cites the card network rules it was taken from.
