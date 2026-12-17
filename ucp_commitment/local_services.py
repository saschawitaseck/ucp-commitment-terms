"""Venue and event bookings for UCP Local Services: holds months ahead, instalment
schedules, and one booking with several lines (seats, rental items).

A booking record uses the field names of booked-services-kit's booking record
(docs/booking-record.md) where they overlap: `concluded_at`, `price`, `timing` (with
`tz`), `withdrawal`, `payment.instrument`, `payment.on_instrument_lapse`,
`final_not_before`. Instalments in `payment.schedules` are UCP's own
`payment_schedule` (`id`, `type`, `description`, `due_at`, `amount`) plus `kind`,
`paid_at` and `due_rule`. The record names are placeholders for this repository's
checks, not proposed UCP fields; where they live is for the TCs to decide. `hold`,
`lines` and `due_rule` are new here and equally provisional.

Everything below is a plain check over a record. It does not decide anything.
Durations in `due_rule` are exact (a day is 24 hours); the fixtures use a zone
without daylight saving. `finality.add_contest_window` shows how to count calendar
days in a zone that has it.
"""
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import holidays

from .deadline import eu_14_day_deadline
from .finality import duration, earliest_finality
from .restatement import instrument_expiry


def dt(s: str) -> datetime:
    return datetime.fromisoformat(s)


def as_doc(rec: dict) -> dict:
    """The record in the {terms, timing} shape finality.py and restatement.py read."""
    pay, wd = rec.get("payment") or {}, (rec.get("withdrawal") or {}).get("deadline")
    terms = {"form": "authorization_hold" if pay.get("instrument") else "deposit",
             "withdrawal_deadline": wd, "commitment": {}}
    if rec.get("final_not_before"):
        terms["commitment"]["final_not_before"] = rec["final_not_before"]
    if pay.get("on_instrument_lapse"):
        terms["on_instrument_lapse"] = pay["on_instrument_lapse"]
    return {"terms": terms, "timing": rec["timing"]}


def f_of(rec: dict) -> datetime:
    """F = max(arrival window close + contest window, withdrawal deadline)."""
    return earliest_finality(as_doc(rec))


# --- withdrawal deadlines ----------------------------------------------------
def public_holidays(jurisdiction: str, years) -> set[date]:
    """`jurisdiction` is an ISO 3166 country code (`PT`, `DE`), optionally followed by `-` and a subdivision code."""
    country, _, sub = jurisdiction.partition("-")
    return set(holidays.country_holidays(country, subdiv=sub or None, years=list(years)))


def eu_withdrawal_deadline(concluded_at: str, jurisdiction: str, tz: str) -> datetime:
    """Directive 2011/83/EU Art. 9, counted from the local date of conclusion."""
    day = dt(concluded_at).astimezone(ZoneInfo(tz)).date()
    return eu_14_day_deadline(day, public_holidays(jurisdiction, (day.year, day.year + 1)), tz)


# --- 1. a hold placed months ahead -------------------------------------------
def hold_backing(hold: dict) -> dict:
    """How long the card authorization placed with a hold keeps the hold enforceable,
    against how long the hold runs. A hold can outlive what backs it."""
    end, backed_until = dt(hold["expires_at"]), instrument_expiry(hold["instrument"])
    out = {"hold_runs_days": (end - dt(hold["created_at"])).days,
           "backed_until": backed_until.isoformat(),
           "unbacked_days": max((end - backed_until).days, 0)}
    lapse = hold.get("on_instrument_lapse") or {}
    if backed_until >= end:
        return {**out, "outcome": "covered"}
    if lapse.get("fallback") == "agreed_fee":
        return {**out, "outcome": "fallback"}
    if "renew" in lapse:
        return {**out, "outcome": "renew", "renew_by": backed_until.isoformat()}
    return {**out, "outcome": "reject", "reason": "hold_outlives_its_backing"}


def converted_on(rec: dict, day: date) -> dict:
    """The booking a hold becomes when the buyer converts it on `day`: the withdrawal
    clock starts at conversion, so the deadline, and with it F, depends on `day`."""
    w = rec["withdrawal"]
    at = datetime.combine(day, time(12), ZoneInfo(w["tz"])).isoformat()
    deadline = eu_withdrawal_deadline(at, w["jurisdiction"], w["tz"])
    return {**rec, "concluded_at": at, "withdrawal": {**w, "deadline": deadline.isoformat()}}


def latest_conversion_that_leaves_f_alone(rec: dict) -> date:
    """The last day a buyer can convert and still have F set by the event (arrival
    window close + contest window) rather than by the withdrawal period."""
    event_f, day = f_of({"timing": rec["timing"]}), dt(rec["timing"]["starts_at"]).date()
    while f_of(converted_on(rec, day)) > event_f:
        day -= timedelta(days=1)
    return day


# --- 2. instalment schedules, and what happens when the event moves ----------
def instalments(rec: dict, at: datetime | None = None) -> list[dict]:
    """Each instalment against F. An instalment due at or after F is not covered by
    the commitment: by then it has settled (released, or forfeited and final)."""
    f = f_of(rec)
    out = []
    for s in rec["payment"]["schedules"]:
        due = dt(s["due_at"])
        status = "paid" if s.get("paid_at") else "unpaid"
        if due >= f:
            status = "after_f"
        elif at is not None and not s.get("paid_at") and due < at:
            status = "past_due"
        out.append({"kind": s["kind"], "due_at": s["due_at"], "amount": s["amount"], "status": status})
    return out


def move_event(rec: dict, new_starts_at: str, made_at: str) -> dict:
    """The restated booking when the event moves. F is restated (nothing moves it
    silently). Instalments with a `due_rule` follow the event; the rest keep their dates."""
    timing = {**rec["timing"], "starts_at": new_starts_at}
    schedules = []
    for s in rec["payment"]["schedules"]:
        rule = s.get("due_rule")
        if rule and not s.get("paid_at"):
            due = dt(new_starts_at) - duration(rule["before_starts_at"])
            s = {**s, "due_at": due.isoformat()}
        schedules.append(s)
    new = {**rec, "restated_at": made_at, "timing": timing, "payment": {**rec["payment"], "schedules": schedules}}
    new["final_not_before"] = f_of(new).isoformat()
    return new


def earliest_start_anchored(rec: dict, made_at: str) -> datetime:
    """With `due_rule`s: the earliest date the event can move to without an unpaid
    instalment already being due when the move is made."""
    lead = max((duration(s["due_rule"]["before_starts_at"]) for s in rec["payment"]["schedules"]
                if s.get("due_rule") and not s.get("paid_at")), default=timedelta(0))
    return dt(made_at) + lead


def earliest_start_fixed(rec: dict) -> datetime:
    """With fixed dates: the boundary start, where the last unpaid instalment falls due
    exactly at F. An instalment due at F counts as after F, so this start is refused
    and any later one leaves every unpaid instalment before F (F stays `starts_at`
    plus the same window and contest window)."""
    last = max(dt(s["due_at"]) for s in rec["payment"]["schedules"] if not s.get("paid_at"))
    return last - (f_of(rec) - dt(rec["timing"]["starts_at"]))


# --- 3. one booking, several lines --------------------------------------------
def line_record(rec: dict, line: dict) -> dict:
    """One line (a rental item, a block of attendee seats) read as a booking
    of its own: the booking's timing, the line's own conclusion and withdrawal deadline."""
    return {"booking_id": f'{rec["booking_id"]}/{line["line_id"]}', "concluded_at": line["concluded_at"],
            "business_profile": rec["business_profile"], "timing": rec["timing"],
            "withdrawal": line.get("withdrawal"), "price": line["price"],
            "no_show": {**rec["no_show"], **line["no_show"]}}


def booking_level(rec: dict, cancelled: tuple = ()) -> dict:
    """What a record with ONE withdrawal deadline per booking has to carry: the latest
    deadline of any remaining line, because no line's right may be cut short."""
    left = [ln for ln in rec["lines"] if ln["line_id"] not in cancelled]
    deadlines = [dt(ln["withdrawal"]["deadline"]) for ln in left if (ln.get("withdrawal") or {}).get("deadline")]
    return {**rec, "withdrawal": {**rec["withdrawal"], "deadline": max(deadlines).isoformat() if deadlines else None},
            "price": {**rec["price"], "amount": sum(ln["price"]["amount"] for ln in left)},
            "no_show": {**rec["no_show"], "fee": {"currency": rec["price"]["currency"],
                        "amount": sum(ln["no_show"]["fee"]["amount"] for ln in left)}}}


def settle_doc(rec: dict) -> dict:
    """The {terms, timing} document settle() reads, for a line record or a booking-level record."""
    doc = as_doc(rec)
    doc["terms"].update({"on_arrived": "apply_to_bill", "arriving_party": "buyer",
                         "authority": rec["no_show"]["attendance_recorded_by"],
                         "on_no_show": {"forfeit": rec["no_show"]["fee"], "recipient": rec["business_profile"]}})
    return doc
