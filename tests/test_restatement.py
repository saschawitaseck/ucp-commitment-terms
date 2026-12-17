"""Rule 3 at conversion and at every restatement (#1198). Run: python -m pytest -q"""
import json
from datetime import datetime
from pathlib import Path

import pytest

from ucp_commitment.finality import earliest_finality
from ucp_commitment.restatement import check_history

VECTORS = json.loads((Path(__file__).resolve().parents[1] / "fixtures/restatement/softener-slipped-closing.json").read_text())


@pytest.mark.parametrize("case", VECTORS["cases"], ids=lambda c: c["name"])
def test_vector(case):
    got = check_history(case["versions"], case["instrument"], case.get("made_at"))
    assert len(got) == len(case["expect"])
    for g, e in zip(got, case["expect"]):
        assert {k: g.get(k) for k in e} == e


def test_same_hold_passes_at_booking_and_fails_after_the_slip():
    case = next(c for c in VECTORS["cases"] if c["name"] == "slipped_closing_no_clause")
    first, second = check_history(case["versions"], case["instrument"])
    lapse = datetime.fromisoformat(first["instrument_expires_at"])
    f2 = datetime.fromisoformat(second["final_not_before"])
    assert (first["outcome"], second["outcome"]) == ("covered", "reject")
    assert f2 - lapse == datetime.fromisoformat("2027-03-18T16:00:00+00:00") - datetime.fromisoformat("2027-03-13T20:00:00+00:00")
    assert str(f2 - lapse) == "4 days, 20:00:00"   # "almost five days" in the thread


def test_stated_dates_equal_the_derived_ones():
    """The stated F in every vector is what the terms derive, so the cases test rule 3, not a typo."""
    for case in VECTORS["cases"]:
        for doc in case["versions"]:
            stated = doc["terms"]["commitment"].get("final_not_before")
            if stated and case["name"] not in ("slipped_closing_final_not_before_not_restated", "stated_final_not_before_too_early"):
                assert datetime.fromisoformat(stated) == earliest_finality(doc), case["name"]


def test_renewal_depends_on_when_the_slip_is_announced():
    """Same terms, same hold: renewable if the slip is known before Sat 13 Mar 15:00, not after."""
    by = {c["name"]: c for c in VECTORS["cases"]}
    early = check_history(by["slipped_closing_renew"]["versions"], by["slipped_closing_renew"]["instrument"],
                          by["slipped_closing_renew"]["made_at"])[1]
    late = check_history(by["slipped_closing_announced_after_the_hold_lapsed"]["versions"],
                         by["slipped_closing_announced_after_the_hold_lapsed"]["instrument"],
                         by["slipped_closing_announced_after_the_hold_lapsed"]["made_at"])[1]
    assert by["slipped_closing_renew"]["versions"] == by["slipped_closing_announced_after_the_hold_lapsed"]["versions"]
    assert (early["outcome"], late["outcome"]) == ("renew", "reject")


def test_compare_instants_not_wall_clock_times():
    """Carry F and the expiry as RFC 3339 instants and compare them as instants.
    Python compares two datetimes that share a ZoneInfo by wall clock, so on the
    night the clocks go back, a hold that lapses 40 minutes before F looks covered."""
    from zoneinfo import ZoneInfo
    ny, utc = ZoneInfo("America/New_York"), ZoneInfo("UTC")
    expiry = datetime(2027, 11, 7, 1, 30, tzinfo=ny)            # first 01:30, EDT
    f = datetime(2027, 11, 7, 1, 10, tzinfo=ny, fold=1)          # second 01:10, EST
    assert expiry >= f                                            # wall clock: looks covered
    assert not expiry.astimezone(utc) >= f.astimezone(utc)        # instants: lapses first
    assert not datetime.fromisoformat(expiry.isoformat()) >= datetime.fromisoformat(f.isoformat())
