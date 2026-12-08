"""Rule 3 of #1198, run at conversion and again at every restatement.

A business states `commitment.final_not_before` (F) inside the accepted terms
(rule 1). Anyone who can derive part of it uses the later of the stated value
and their own (rule 2). Rule 3 asks whether the instrument behind the
commitment can still be captured at that F, and when it can't, the terms
must say what happens:

    covered    the instrument is still capturable at F
    renew      it lapses first, and the terms say how it is renewed: renew by its
               expiry. Only possible if the version is made before the expiry.
    fallback   it lapses first, and the terms fall back to an agreed fee paid
               after the visit, which has nothing to lapse
    reject     it lapses first and the terms say neither: reject the conversion
               or the restatement

The check is the same at conversion and at every restatement, because a
restatement can move F past an instrument that passed at conversion (the
slipped-closing case). When the restatement is made matters too: renewal has
to happen before the old hold lapses, so a slip announced after that leaves
only the fallback or a rejection. A restatement that moves the arrival window but leaves
F unchanged is also rejected (`stale_final_not_before`): nothing moves F
silently, and the stated date would be too early, the one error that can hurt
the customer.

`instrument` and `on_instrument_lapse` are placeholder names for this check,
not proposed UCP field names. Where they live is for the TCs to decide.
"""
from datetime import datetime, timedelta

from .finality import AUTH_VALIDITY_DAYS, earliest_finality


def stated_f(doc: dict) -> datetime | None:
    s = doc["terms"].get("commitment", {}).get("final_not_before")
    return datetime.fromisoformat(s) if s else None


def effective_f(doc: dict) -> datetime:
    """Rule 2: the stated F is a floor; use the later of it and the derived F."""
    derived, stated = earliest_finality(doc), stated_f(doc)
    return max(derived, stated) if stated else derived


def instrument_expiry(instrument: dict) -> datetime:
    return (datetime.fromisoformat(instrument["authorized_at"])
            + timedelta(days=AUTH_VALIDITY_DAYS[instrument["type"]]))


def _window(doc: dict) -> tuple:
    t = doc["timing"]
    return (datetime.fromisoformat(t["starts_at"]), t["arrival_window"]["closes_after"], t["contest_window"])


def check(doc: dict, instrument: dict | None, previous: dict | None = None,
          at: datetime | None = None) -> dict:
    """One version of the terms: the conversion (previous=None) or a restatement made at `at`."""
    f = effective_f(doc)
    out = {"final_not_before": f.isoformat(), "stated_too_early": False}
    stated = stated_f(doc)
    if stated and stated < earliest_finality(doc):
        out["stated_too_early"] = True
    if (previous is not None and stated_f(previous) is not None
            and _window(doc) != _window(previous) and stated_f(doc) == stated_f(previous)):
        return {**out, "outcome": "reject", "reason": "stale_final_not_before"}
    if doc["terms"]["form"] != "authorization_hold" or instrument is None:
        return {**out, "outcome": "covered", "reason": "nothing_to_lapse"}
    expiry = instrument_expiry(instrument)
    out["instrument_expires_at"] = expiry.isoformat()
    if expiry >= f:
        return {**out, "outcome": "covered"}
    lapse = doc["terms"].get("on_instrument_lapse") or {}
    if "renew" in lapse and (at is None or at < expiry):
        return {**out, "outcome": "renew", "renew_by": expiry.isoformat(), "how": lapse["renew"]}
    if lapse.get("fallback") == "agreed_fee":
        return {**out, "outcome": "fallback"}
    if "renew" in lapse:
        return {**out, "outcome": "reject", "reason": "instrument_already_lapsed"}
    return {**out, "outcome": "reject", "reason": "instrument_lapses_before_final_not_before"}


def check_history(versions: list[dict], instrument: dict | None, made_at: list[str | None] | None = None) -> list[dict]:
    """Run the check at conversion and at every restatement, in order.
    `made_at[i]` is when version i was made (optional)."""
    made_at = made_at or [None] * len(versions)
    return [check(v, instrument, versions[i - 1] if i else None,
                  datetime.fromisoformat(made_at[i]) if made_at[i] else None)
            for i, v in enumerate(versions)]
