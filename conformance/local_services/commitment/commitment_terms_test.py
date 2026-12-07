#   Copyright 2026 UCP Authors
#
#   Licensed under the Apache License, Version 2.0 (the "License");
#   you may not use this file except in compliance with the License.
#   You may obtain a copy of the License at
#
#       http://www.apache.org/licenses/LICENSE-2.0
#
#   Unless required by applicable law or agreed to in writing, software
#   distributed under the License is distributed on an "AS IS" BASIS,
#   WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#   See the License for the specific language governing permissions and
#   limitations under the License.

"""Commitment terms: frozen at conversion, and final no earlier than F.

PROPOSED (#1198 reply, #1199): terms frozen at conversion imply an
earliest-finality instant

    F = max(starts_at + arrival_window.closes_after + contest_window,
            withdrawal_deadline)

No forfeit is final before F, and whatever backs the commitment must still be
capturable at F. A card authorization lapses on a network clock (Mastercard
final authorization: 7 days; Visa card-absent: 10), so a venue deposit for a
date months away cannot rest on one.
"""

from datetime import datetime, timedelta
import re
from absl.testing import absltest
from framework.decorators import outside_catalog, requires_capability
from local_services import capabilities as caps
from local_services.base import LocalServicesIntegrationTestBase

_DUR = re.compile(r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$")


def duration(s: str) -> timedelta:
  """Parse the ISO 8601 durations the terms use (days, hours, minutes)."""
  d, h, m, sec = (int(x or 0) for x in _DUR.match(s).groups())
  return timedelta(days=d, hours=h, minutes=m, seconds=sec)


def finality(attendance: dict) -> datetime:
  """F, computed by the platform from the frozen terms alone."""
  t = attendance["timing"]
  f = (
    datetime.fromisoformat(t["starts_at"])
    + duration(t["arrival_window"]["closes_after"])
    + duration(t["contest_window"])
  )
  wd = attendance["commitment_terms"].get("withdrawal_deadline")
  return max(f, datetime.fromisoformat(wd)) if wd else f


def forfeits(attendance: dict) -> list[dict]:
  """Outcome events that moved money to the payee."""
  return [
    e for e in attendance.get("events", []) if e["type"] == "commitment.forfeit"
  ]


VENUE_POLICY = {
  "commitment": {"amount": 250000, "currency": "EUR"},
  "forfeit": {"amount": 250000, "currency": "EUR"},
  "on_arrived": "apply_to_bill",
  "arriving_party": "buyer",
  "arrival_window": {"opens_before": "PT1H", "closes_after": "PT3H"},
  "contest_window": "P2D",
  "declared_sources": [
    {"type": "business_staff", "party": "business"},
    {"type": "buyer_device", "party": "buyer"},
  ],
}


@requires_capability(caps.ATTENDANCE)
class CommitmentTermsTest(LocalServicesIntegrationTestBase):
  """Frozen terms, the finality instant, and what backs the commitment."""

  def venue_booking(self) -> tuple[dict, dict]:
    """Book a German venue date in September 2027 through a hold."""
    self.at("2027-01-04T10:00:00+01:00")
    s = self.scenario(
      kind="venue_date",
      starts=["2027-09-18T14:00:00+02:00"],
      tz="Europe/Berlin",
      jurisdiction="DE",
      sale_context="distance",
      exemption="art16l",
      policy=VENUE_POLICY,
    )
    hold = self.assert_success(
      self.hold(s["service_id"], s["slot_ids"][0], kind="provisional"), "hold"
    )
    booking = self.assert_success(
      self.book(s["service_id"], s["slot_ids"][0], hold["id"]), "booking"
    )
    return s, booking

  @outside_catalog(
    "Proposed (#1198 v0.2 section 3): conversion freezes the commitment "
    "terms the buyer saw; a later policy change does not reach a confirmed "
    "booking"
  )
  def test_terms_are_frozen_at_conversion(self) -> None:
    """Raise the forfeit after booking; the booking keeps the old one."""
    s, booking = self.venue_booking()
    before = booking["attendance"]["commitment_terms"]["on_no_show"]
    self.sim(
      "policy",
      {
        "service_id": s["service_id"],
        "policy": {"forfeit": {"amount": 500000, "currency": "EUR"}},
      },
    )
    after = self.booking(booking["id"])["attendance"]["commitment_terms"]
    self.assertEqual(after["on_no_show"], before)

  @outside_catalog(
    "Proposed (#1198 reply, invariant 2): when the commitment rests on a "
    "card authorization (form: authorization_hold), capturable_until MUST "
    "be at or after F"
  )
  def test_authorization_outlives_finality(self) -> None:
    """A deposit for a date nine months out cannot rest on a 7-day auth."""
    _, booking = self.venue_booking()
    att = booking["attendance"]
    terms, f = att["commitment_terms"], finality(att)
    if terms.get("form") == "authorization_hold":
      self.assertIn("capturable_until", terms)
      lapses = datetime.fromisoformat(terms["capturable_until"])
      self.assertGreaterEqual(
        lapses,
        f,
        msg=f"the authorization lapses {lapses.isoformat()}, "
        f"{(f - lapses).days} days before the forfeit could be final "
        f"({f.isoformat()})",
      )

  @outside_catalog(
    "Proposed (#1198 reply, invariant 1): no forfeit is final before F; a "
    "forfeit becomes final, once, at or after F"
  )
  def test_forfeit_is_final_at_f_and_not_before(self) -> None:
    """Nobody arrives; the forfeit waits for F, then settles once."""
    _, booking = self.venue_booking()
    f = finality(booking["attendance"])
    self.at((f - timedelta(minutes=1)).isoformat())
    early = self.booking(booking["id"])["attendance"]
    self.assertEqual(early["state"], "no_show")
    self.assertEqual(forfeits(early), [])
    self.at((f + timedelta(minutes=1)).isoformat())
    late = self.booking(booking["id"])["attendance"]
    self.assertEqual(len(forfeits(late)), 1)
    self.assertGreaterEqual(
      datetime.fromisoformat(late["outcome_event"]["emitted_at"]), f
    )

  @outside_catalog(
    "Proposed (#1198 reply, invariant 1, with #1165 0.3 "
    "immediate_start_requested): when the job starts inside the withdrawal "
    "period, F is the withdrawal deadline, so an in-time withdrawal after a "
    "no-show still releases and no forfeit was ever emitted"
  )
  def test_withdrawal_after_no_show_still_releases(self) -> None:
    """Ohio softener job, sold Thu 11 Feb, nobody home Fri 12 Feb."""
    self.at("2027-02-11T18:00:00-05:00")
    s = self.scenario(
      kind="appointment",
      starts=["2027-02-12T10:00:00-05:00"],
      tz="America/New_York",
      jurisdiction="US-OH",
      sale_context="off_premises",
      policy={
        "declared_sources": [
          {"type": "business_staff", "party": "business"},
          {"type": "buyer_device", "party": "buyer"},
        ]
      },
    )
    booking = self.assert_success(
      self.usp(
        "POST",
        "/bookings",
        {
          "service_id": s["service_id"],
          "slot_id": s["slot_ids"][0],
          "buyer": self.BUYER,
          "party_size": 1,
          "immediate_start_requested": True,
        },
      ),
      "booking",
    )
    self.sim(
      "attendance",
      {
        "booking_id": booking["id"],
        "event": "provider_arrived",
        "at": "2027-02-12T10:05:00-05:00",
      },
    )
    # Contest window closed Sun 14 Feb 12:00; the right runs to 17 Feb 00:00.
    self.at("2027-02-16T20:00:00-05:00")
    mid = self.booking(booking["id"])["attendance"]
    self.assertEqual(
      forfeits(mid),
      [],
      msg="a forfeit was final before F, while the buyer could still withdraw",
    )
    self.usp(
      "POST", f"/bookings/{booking['id']}/cancel", {"reason": "withdrawal"}
    )
    end = self.booking(booking["id"])["attendance"]
    self.assertEqual(end["outcome"]["type"], "commitment.release")
    self.assertEqual(forfeits(end), [])


if __name__ == "__main__":
  absltest.main()
