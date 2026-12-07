"""Run: python -m pytest -q"""
import copy, json
from datetime import date, datetime
from pathlib import Path

import holidays
import pytest
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

from ucp_commitment.deadline import concluded_at, eu_14_day_deadline, us_429_deadline
from ucp_commitment.evidence import no_show_admissible
from ucp_commitment.finality import authorization_covers, earliest_finality, may_finalize_forfeit

ROOT = Path(__file__).resolve().parents[1]
FX, V = ROOT / "fixtures", ROOT / "vendor"
load = lambda p: json.loads(Path(p).read_text())
FC = FormatChecker()

PUBLISHED = load(V / "aappoint-attendance-2026-11-27.json")
ADDITIONS = {
    "arriving_party": {"type": "string", "enum": ["business", "buyer"]},
    "withdrawal_deadline": {"type": ["string", "null"], "format": "date-time"},
    "immediate_start_requested": {"type": "boolean"},
}
PATCHED = copy.deepcopy(PUBLISHED)
PATCHED["$id"] = "https://example.invalid/attendance-plus-withdrawal.json"
PATCHED["$defs"]["commitment_terms"]["properties"].update(ADDITIONS)
TERMS = sorted((FX / "terms").glob("*.json"))


def errors(schema, doc):
    return list(Draft202012Validator(schema, format_checker=FC).iter_errors(doc))


# --- schema ---------------------------------------------------------------
@pytest.mark.parametrize("path", TERMS, ids=lambda p: p.stem)
def test_terms_fail_published_schema_only_on_proposed_keys(path):
    doc = load(path)
    bad = {e.message.split("'")[1] for e in errors(PUBLISHED, doc)}
    assert bad and bad <= set(ADDITIONS)
    stripped = copy.deepcopy(doc)
    for k in ADDITIONS:
        stripped["terms"].pop(k, None)
    assert errors(PUBLISHED, stripped) == []
    assert errors(PATCHED, doc) == []


@pytest.mark.parametrize("path", sorted((FX / "determinations").glob("*.json")), ids=lambda p: p.stem)
def test_determinations_validate_against_published_schema(path):
    det = load(path)["determination"]
    schema = {"$ref": "#/$defs/determination", "$defs": PUBLISHED["$defs"]}
    assert errors(schema, det) == []


def test_withdrawal_policy_validates_against_ucp_policy():
    reg = Registry().with_resources(
        [(load(V / n)["$id"], Resource.from_contents(load(V / n)))
         for n in ("policy.json", "description.json", "reverse_domain_name.json")])
    v = Draft202012Validator(load(V / "policy.json"), registry=reg, format_checker=FC)
    assert list(v.iter_errors(load(FX / "withdrawal-policy-eu.json"))) == []


# --- semantic -------------------------------------------------------------
@pytest.mark.parametrize("path", TERMS, ids=lambda p: p.stem)
def test_authority_never_receives_forfeit(path):
    t = load(path)["terms"]
    assert t["authority"] != t["on_no_show"]["recipient"]


@pytest.mark.parametrize("path", TERMS, ids=lambda p: p.stem)
def test_no_start_inside_withdrawal_period_without_express_request(path):
    doc = load(path)
    wd = doc["terms"].get("withdrawal_deadline")
    if wd and datetime.fromisoformat(doc["timing"]["starts_at"]) < datetime.fromisoformat(wd):
        assert doc["terms"].get("immediate_start_requested") is True


# --- deadlines --------------------------------------------------------------
US27 = set(holidays.US(years=2027))


def test_us_429_skips_sunday_and_washingtons_birthday():
    d = us_429_deadline(date(2027, 2, 11), US27, "America/New_York")
    assert d.isoformat() == "2027-02-17T00:00:00-05:00"          # end of Tue 16 Feb
    assert d == datetime.fromisoformat(load(FX / "terms/softener-us.json")["terms"]["withdrawal_deadline"])
    assert us_429_deadline(date(2027, 2, 11), set(), "America/New_York").day == 16   # holiday-blind: a day early


def test_eu_14_days_rolls_past_easter_monday_in_thuringia():
    th = set(holidays.Germany(subdiv="TH", years=2027))
    assert eu_14_day_deadline(date(2027, 3, 13), th, "Europe/Berlin").isoformat() == "2027-03-31T00:00:00+02:00"


@pytest.mark.parametrize("path", sorted((FX / "conclusion").glob("*.json")), ids=lambda p: p.stem)
def test_withdrawal_clock_starts_at_conclusion(path):
    c = load(path)
    p = lambda k: c[k] and datetime.fromisoformat(c[k])
    got = concluded_at(p("valid_until"), p("accepted_at"), p("reconfirmed_at"))
    assert (got.date().isoformat() if got else None) == c["expect_concluded_on"]


def test_late_acceptance_shortens_the_right_if_clocked_from_the_click():
    at = set(holidays.Austria(years=2027))
    wrong = eu_14_day_deadline(date(2027, 1, 6), at, "Europe/Vienna")
    right = eu_14_day_deadline(date(2027, 1, 11), at, "Europe/Vienna")
    assert (wrong.isoformat(), right.isoformat()) == ("2027-01-21T00:00:00+01:00", "2027-01-26T00:00:00+01:00")


# --- finality (#1198) -------------------------------------------------------
def test_softener_finality_and_card_authorization_validity():
    doc = load(FX / "terms/softener-us.json")
    authorized = datetime.fromisoformat("2027-02-11T15:00:00-05:00")   # at the kitchen table
    assert earliest_finality(doc).isoformat() == "2027-02-25T12:00:00-05:00"
    assert not authorization_covers(doc, authorized, "visa_card_present_other")                 # 5 d
    assert not authorization_covers(doc, authorized, "visa_card_absent_cardholder_initiated")   # 10 d
    assert not authorization_covers(doc, authorized, "mastercard_final_authorization")          # 7 d
    assert authorization_covers(doc, authorized, "mastercard_preauthorization")                 # 30 d


def test_forfeit_waits_for_withdrawal_deadline_when_start_was_requested_early():
    doc = load(FX / "terms/softener-us.json")
    early = copy.deepcopy(doc)
    early["timing"]["starts_at"] = "2027-02-12T08:00:00-05:00"     # day after the sale
    early["terms"]["immediate_start_requested"] = True
    # windows alone would allow finality on Sun 14 Feb 12:00; the withdrawal right runs to 17 Feb 00:00
    assert earliest_finality(early).isoformat() == "2027-02-17T00:00:00-05:00"
    assert not may_finalize_forfeit(early, datetime.fromisoformat("2027-02-15T09:00:00-05:00"))


# --- evidence (#1199) -------------------------------------------------------
@pytest.mark.parametrize("path", sorted((FX / "determinations").glob("*.json")), ids=lambda p: p.stem)
def test_no_party_gains_from_a_record_it_alone_controls(path):
    c = load(path)
    terms = load(ROOT / c["terms_fixture"])["terms"]
    assert no_show_admissible(c["determination"], terms, c["declared_sources"], c["business_profile"]) is c["expect_admissible"]


# --- scenarios (#1198 revised proposal) --------------------------------------
from ucp_commitment.settle import settle  # noqa: E402


@pytest.mark.parametrize("path", sorted((FX / "scenarios").glob("*.json")), ids=lambda p: p.stem)
def test_settlement_scenarios(path):
    c = load(path)
    doc = load(ROOT / c["terms_fixture"])
    got = settle(doc, business_profile=c["business_profile"], declared_sources=c["declared_sources"],
                 withdrawal_at=c.get("withdrawal_at"), provider_arrived_at=c.get("provider_arrived_at"),
                 determination=c.get("determination"))
    assert got == c["expect"]
    if c.get("determination"):
        schema = {"$ref": "#/$defs/determination", "$defs": PUBLISHED["$defs"]}
        assert errors(schema, c["determination"]) == []


# --- slot model (#1198 revised proposal) -------------------------------------
from ucp_commitment.slot_model import check, naive_guard, sound_guard  # noqa: E402


def test_waitlist_offer_after_hold_ends_is_safe_in_every_interleaving():
    explored, counterexample = check(sound_guard)
    assert counterexample is None and explored > 10


def test_ranked_second_hold_double_books_in_four_steps():
    _, trace = check(naive_guard)
    assert trace == ["competitor_joins_waitlist", "business_offers_date", "holder_converts", "competitor_accepts"]
