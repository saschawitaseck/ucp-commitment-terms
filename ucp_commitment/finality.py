"""When can a no-show forfeit become final, and can the payment instrument wait that long?

Commitment terms frozen at conversion imply an earliest-finality instant:

    F = max(starts_at + arrival_window.closes_after + contest_window, withdrawal_deadline)

Invariant 1 (monotone settlement): no forfeit is final before F. Otherwise a
withdrawal received in time, which settles as a release, would have to reverse
money that already moved.

Invariant 2 (enforceability): whatever backs the commitment must still be
capturable at F. A card authorization placed at conversion lapses after a
network-defined window, so `form: authorization_hold` is only sound when
authorized_at + validity >= F.
"""
import re
from datetime import datetime, timedelta

_DUR = re.compile(r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$")

# Calendar days from authorization to the latest clearing, per network rules.
# Visa Core Rules (24 Oct 2026) s.5.7.3.5 Table 5-11; Mastercard Transaction
# Processing Rules (9 Jun 2026) ss.2.5-2.8. Country overrides exist.
AUTH_VALIDITY_DAYS = {
    "visa_card_absent_cardholder_initiated": 10,
    "visa_card_absent_extended_authorization": 30,
    "visa_card_present_other": 5,
    "mastercard_final_authorization": 7,
    "mastercard_preauthorization": 30,
}


def duration(s: str) -> timedelta:
    m = _DUR.match(s)
    if not m:
        raise ValueError(f"unsupported duration {s!r}")
    d, h, mi, se = (int(x or 0) for x in m.groups())
    return timedelta(days=d, hours=h, minutes=mi, seconds=se)


def earliest_finality(doc: dict) -> datetime:
    t = doc["timing"]
    f = (datetime.fromisoformat(t["starts_at"])
         + duration(t["arrival_window"]["closes_after"])
         + duration(t["contest_window"]))
    wd = doc["terms"].get("withdrawal_deadline")
    return max(f, datetime.fromisoformat(wd)) if wd else f


def authorization_covers(doc: dict, authorized_at: datetime, auth_type: str) -> bool:
    """Invariant 2. The commitment amount must still be capturable at F."""
    return authorized_at + timedelta(days=AUTH_VALIDITY_DAYS[auth_type]) >= earliest_finality(doc)


def may_finalize_forfeit(doc: dict, now: datetime) -> bool:
    """Invariant 1."""
    return now >= earliest_finality(doc)
