"""Venue and event bookings: long-lead holds, instalment schedules, group bookings.
Every expectation is in fixtures/local-services/*.json. Run: python -m pytest -q"""
import json
from datetime import date, timedelta
from pathlib import Path

import holidays
import pytest
from dateutil.easter import easter
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

from ucp_commitment.finality import AUTH_VALIDITY_DAYS
from ucp_commitment.local_services import (as_doc, booking_level, converted_on, dt, earliest_start_anchored,
                                           earliest_start_fixed, eu_withdrawal_deadline, f_of, hold_backing,
                                           instalments, latest_conversion_that_leaves_f_alone, line_record,
                                           move_event, settle_doc)
from ucp_commitment.restatement import check, instrument_expiry
from ucp_commitment.settle import settle

from catalog_markers import partly, spec_assert

FX = Path(__file__).resolve().parents[1] / "fixtures/local-services"
load = lambda n: json.loads((FX / n).read_text())
subset = lambda got, want: {k: got.get(k) for k in want} == want


# --- 1. a hold placed months ahead ---------------------------------------------
HOLDS = {c["name"]: c for c in load("long-lead-hold.json")["cases"]}


@spec_assert("REQ-SERVICES-HOLD-0001")  # reject a hold that outlives its authorization, absent on_instrument_lapse
def test_a_120_day_hold_outlives_its_30_day_authorization_by_90_days():
    c = HOLDS["vineyard_hold_120_days"]
    assert subset(hold_backing(c["hold"]), c["expect"]["hold"])


@spec_assert("REQ-SERVICES-HOLD-0002")  # apply on_instrument_lapse: agreed fee, or renew by the expiry
def test_what_the_terms_can_say_about_a_hold_that_outlives_its_backing():
    hold = HOLDS["vineyard_hold_120_days"]["hold"]
    assert hold_backing({**hold, "on_instrument_lapse": {"fallback": "agreed_fee"}})["outcome"] == "fallback"
    renew = hold_backing({**hold, "on_instrument_lapse": {"renew": "ask the buyer to re-authorize the saved card"}})
    assert (renew["outcome"], renew["renew_by"]) == ("renew", "2027-01-14T11:00:00+11:00")
    short = {**hold, "expires_at": "2027-01-10T11:00:00+11:00"}          # a 26-day hold fits inside the window
    assert (hold_backing(short)["outcome"], hold_backing(short)["unbacked_days"]) == ("covered", 0)


@spec_assert(
    "REQ-SERVICES-HOLD-0003",  # at conversion, no authorization that expires before F
    "REQ-SERVICES-DEPOSIT-0009",  # a captured deposit backs the booking through F
)
def test_converting_on_the_last_day_still_cannot_be_backed_by_any_authorization():
    c = HOLDS["vineyard_hold_120_days"]
    b = c["booking"]
    assert b["concluded_at"] == c["hold"]["expires_at"]
    got = check(as_doc(b), b["payment"]["instrument"])
    assert subset(got, c["expect"]["converted_as_authorization"])
    f = dt(got["final_not_before"])
    # not just the instrument in the fixture: the longest window in the table lapses long before F too
    for kind, days in AUTH_VALIDITY_DAYS.items():
        assert dt(b["concluded_at"]) + timedelta(days=days) < f, kind
    assert f - instrument_expiry(b["payment"]["instrument"]) > timedelta(days=185)
    deposit = {**b, "payment": {"instrument": None}}
    assert subset(check(as_doc(deposit), None), c["expect"]["converted_as_captured_deposit"])
    for clause, outcome in (({"fallback": "agreed_fee"}, "fallback"), ({"renew": "re-authorize the saved card"}, "renew")):
        with_clause = {**b, "payment": {**b["payment"], "on_instrument_lapse": clause}}
        assert check(as_doc(with_clause), b["payment"]["instrument"])["outcome"] == outcome


@spec_assert(
    "REQ-SERVICES-HOLD-0004",  # F from the conversion, not from the hold
    partly("REQ-SERVICES-HOLD-0005",  # expire the hold by the last conversion day that leaves F alone
           "computes that day; no hold's expiry is compared with it"),
)
def test_f_depends_on_the_day_a_hold_is_converted():
    c = HOLDS["venue_hold_until_four_days_before_the_event"]
    b, want = c["booking"], c["expect"]
    assert latest_conversion_that_leaves_f_alone(b) == date.fromisoformat(want["latest_conversion_day_that_leaves_f_alone"])
    got = {d: f_of(converted_on(b, date.fromisoformat(d))) for d in want["final_not_before_by_conversion_day"]}
    assert {d: f.isoformat() for d, f in got.items()} == want["final_not_before_by_conversion_day"]
    lo, hi = min(got.values()), max(got.values())
    assert hi - lo == timedelta(days=8, hours=7)
    # the hold's last day is the worst case, and the event is only 4 days away
    assert dt(c["hold"]["expires_at"]).date() == date(2027, 9, 21)
    assert hi == f_of(converted_on(b, dt(c["hold"]["expires_at"]).date()))


@spec_assert(partly("REQ-SERVICES-HOLD-0004",  # F from the conversion, not from the hold
                    "two adjacent conversion days only, across one public holiday"))
def test_one_day_later_moves_f_by_two_days_because_5_october_is_a_public_holiday_in_the_pt_calendar():
    b = HOLDS["venue_hold_until_four_days_before_the_event"]["booking"]
    assert holidays.Portugal(years=2027).get(date(2027, 10, 5))
    f20, f21 = f_of(converted_on(b, date(2027, 9, 20))), f_of(converted_on(b, date(2027, 9, 21)))
    assert f21 - f20 == timedelta(days=2)


# --- 2. instalment schedules and an event that moves ------------------------------
V = Path(__file__).resolve().parents[1] / "vendor"
UCP_TYPES = Registry().with_resources(
    [(json.loads((V / n).read_text())["$id"], Resource.from_contents(json.loads((V / n).read_text())))
     for n in ("payment_schedule.json", "amount.json", "description.json")])
DEPOSIT = load("deposit-schedule.json")
MOVE = DEPOSIT["move"]
CONCERT_HALL = {c["name"]: c["booking"] for c in DEPOSIT["cases"]}
MADE = dt(MOVE["made_at"])


@spec_assert(
    "REQ-SERVICES-DEPOSIT-0001",  # instalments add up to the price
    "REQ-SERVICES-DEPOSIT-0002",  # the last instalment is due before the start
)
def test_instalments_add_up_and_the_balance_is_before_the_event():
    for b in CONCERT_HALL.values():
        assert sum(s["amount"] for s in b["payment"]["schedules"]) == b["price"]["amount"]
        assert dt(b["payment"]["schedules"][-1]["due_at"]) < dt(b["timing"]["starts_at"])
        assert all(i["status"] in ("paid", "unpaid") for i in instalments(b, dt("2026-12-19T00:00:00+09:00")))


@spec_assert("REQ-SERVICES-DEPOSIT-0003")  # each instalment is a UCP payment_schedule
def test_every_instalment_is_a_ucp_payment_schedule():
    """The instalments are UCP's own `payment_schedule` (dev.ucp.common.payment.terms), plus
    `kind`, `paid_at` and `due_rule`, which UCP's schema allows as extra members."""
    ucp = json.loads((V / "payment_schedule.json").read_text())
    v = Draft202012Validator(ucp, registry=UCP_TYPES, format_checker=FormatChecker())
    for b in CONCERT_HALL.values():
        for s in b["payment"]["schedules"]:
            assert list(v.iter_errors(s)) == [], s["id"]
            assert s["type"] == ("immediate" if s["kind"] == "deposit" else "deferred")
    assert list(v.iter_errors({"id": "x", "type": "deferred", "amount": 5, "description": {"plain": "p"},
                               "due_at": "2027-03-22 17:00"})), "negative control: due_at must be an RFC 3339 date-time"


@spec_assert("REQ-SERVICES-DEPOSIT-0004")  # due_at = starts_at minus the due_rule lead time
def test_due_rules_agree_with_the_stated_due_dates():
    for s in CONCERT_HALL["instalments_that_follow_the_event"]["payment"]["schedules"]:
        if "due_rule" in s:
            lead = timedelta(days=int(s["due_rule"]["before_starts_at"][1:-1]))
            assert dt(s["due_at"]) == dt(CONCERT_HALL["instalments_that_follow_the_event"]["timing"]["starts_at"]) - lead


@spec_assert(
    "REQ-SERVICES-DEPOSIT-0005",  # restate F when the event moves
    "REQ-SERVICES-DEPOSIT-0006",  # unpaid instalments due at or after F are not covered
)
def test_moving_the_event_earlier_strands_fixed_instalments_after_f():
    b = CONCERT_HALL["fixed_dates_the_event_moves_earlier"]
    assert f_of(b).isoformat() == "2027-09-21T22:00:00+09:00"
    new = move_event(b, MOVE["new_starts_at"], MOVE["made_at"])
    assert new["final_not_before"] == "2027-05-18T22:00:00+09:00"
    got = instalments(new, MADE)
    assert [i["status"] for i in got] == ["paid", "paid", "after_f", "after_f"]
    assert sum(i["amount"] for i in got if i["status"] == "after_f") == 720000 == b["price"]["amount"] * 40 // 100


@spec_assert(
    "REQ-SERVICES-DEPOSIT-0005",  # restate F when the event moves
    "REQ-SERVICES-DEPOSIT-0007",  # an instalment tied to the event can fall past due
)
def test_anchoring_instalments_to_the_event_leaves_one_already_due():
    b = CONCERT_HALL["instalments_that_follow_the_event"]
    new = move_event(b, MOVE["new_starts_at"], MOVE["made_at"])
    got = instalments(new, MADE)
    assert [i["status"] for i in got] == ["paid", "paid", "past_due", "unpaid"]
    assert got[2]["due_at"] == "2027-02-14T17:00:00+09:00"
    assert timedelta(days=23) < MADE - dt(got[2]["due_at"]) < timedelta(days=24)
    assert new["final_not_before"] == "2027-05-18T22:00:00+09:00"


@spec_assert(partly("REQ-SERVICES-DEPOSIT-0008",  # the earliest start each kind of schedule allows
                    "finds the boundary start for each kind of schedule and checks instalment status on both sides; refuses no move"))
def test_how_early_each_kind_of_schedule_lets_the_event_move():
    fixed, anchored = CONCERT_HALL["fixed_dates_the_event_moves_earlier"], CONCERT_HALL["instalments_that_follow_the_event"]
    lo_fixed, lo_anchored = earliest_start_fixed(fixed), earliest_start_anchored(anchored, MOVE["made_at"])
    assert lo_fixed.isoformat() == "2027-08-16T12:00:00+09:00"      # about five months after the move is made
    assert lo_anchored.isoformat() == "2027-06-08T10:00:00+09:00"   # made_at + 90 days
    one = timedelta(minutes=1)
    ok = lambda b, start: {i["status"] for i in instalments(move_event(b, start.isoformat(), MOVE["made_at"]), MADE)}
    assert "after_f" in ok(fixed, lo_fixed) and "after_f" not in ok(fixed, lo_fixed + one)
    assert "past_due" in ok(anchored, lo_anchored - one) and "past_due" not in ok(anchored, lo_anchored)
    assert lo_anchored < lo_fixed


# --- 3. one booking, several lines --------------------------------------------------
GROUP = load("group-booking.json")
BOOKING = GROUP["booking"]
LINES = {ln["line_id"]: ln for ln in BOOKING["lines"]}
CASES = {c["name"]: c for c in GROUP["cases"]}


def test_lines_add_up_and_each_deadline_is_what_its_own_conclusion_gives():
    assert sum(ln["price"]["amount"] for ln in BOOKING["lines"]) == BOOKING["price"]["amount"]
    for ln in BOOKING["lines"]:
        w = ln["withdrawal"]
        assert dt(w["deadline"]) == eu_withdrawal_deadline(ln["concluded_at"], w["jurisdiction"], w["tz"]), ln["line_id"]
    whit_monday = easter(2027) + timedelta(days=50)               # the day after Pentecost
    assert whit_monday == date(2027, 5, 17) and whit_monday in holidays.country_holidays("DE", years=2027)


def test_one_deadline_per_booking_makes_a_late_add_on_a_free_cancel_of_everything():
    c = CASES["withdrawal_of_the_add_on_alone"]
    kw = {"business_profile": BOOKING["business_profile"], "declared_sources": c["declared_sources"],
          "withdrawal_at": c["withdrawal_at"], "determination": c["determination"]}
    per_line = {i: settle(settle_doc(line_record(BOOKING, ln)), **kw) for i, ln in LINES.items()}
    assert per_line == c["expect"]["per_line"]
    assert settle(settle_doc(booking_level(BOOKING)), **kw) == c["expect"]["booking_level"]
    forfeited = sum(r["amount"]["amount"] for r in per_line.values() if r["outcome"] == "forfeit")
    assert forfeited == 39000
    # the withdrawal came after the first two lines' own deadlines and before the add-on's
    w = dt(c["withdrawal_at"])
    assert dt(LINES["seats-1"]["withdrawal"]["deadline"]) < w < dt(LINES["seats-2"]["withdrawal"]["deadline"])


@pytest.mark.parametrize("cancelled", ["none", "seats-1", "projector", "seats-2"])
def test_a_partial_cancel_moves_f_only_when_it_removes_the_line_that_sets_it(cancelled):
    want = CASES["partial_cancel_that_moves_final_not_before"]["expect"]["cancelled"][cancelled]
    rec = booking_level(BOOKING, () if cancelled == "none" else (cancelled,))
    got = check(as_doc(rec), BOOKING["payment"]["instrument"])
    assert f_of(rec).isoformat() == want["final_not_before"]
    assert rec["withdrawal"]["deadline"] == want["withdrawal_deadline"]
    assert got["outcome"] == want["outcome"]
    # the booking's F is the latest F of its remaining lines
    left = [ln for ln in BOOKING["lines"] if ln["line_id"] != cancelled]
    assert f_of(rec) == max(f_of(line_record(BOOKING, ln)) for ln in left)


def test_the_card_authorization_lapses_between_the_two_fs():
    exp = instrument_expiry(BOOKING["payment"]["instrument"])
    assert exp.isoformat() == "2027-05-13T09:30:00+02:00"
    assert f_of(booking_level(BOOKING, ("seats-2",))) <= exp < f_of(booking_level(BOOKING))


# --- F counts contest-window days in the event's zone (as booked-services-kit does) ----
@pytest.mark.parametrize("tz, starts_at, f, hours", [
    ("America/Chicago", "2027-03-12T20:00:00-06:00", "2027-03-14T23:00:00-05:00", 47),      # clocks go forward Sun 14 Mar
    ("Australia/Melbourne", "2027-04-02T20:00:00+11:00", "2027-04-04T23:00:00+10:00", 49),  # clocks go back Sun 4 Apr
    (None, "2027-03-12T20:00:00-06:00", "2027-03-14T23:00:00-06:00", 48)])                  # no tz: a day is 24 hours
def test_contest_window_days_are_calendar_days_in_the_event_zone(tz, starts_at, f, hours):
    t = {"starts_at": starts_at, "arrival_window": {"opens_before": "PT0M", "closes_after": "PT3H"},
         "contest_window": "P2D", **({"tz": tz} if tz else {})}
    got = f_of({"timing": t})
    assert got.isoformat() == f
    assert got - (dt(starts_at) + timedelta(hours=3)) == timedelta(hours=hours)
