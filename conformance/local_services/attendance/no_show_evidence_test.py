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

"""Arrival and no-show evidence (PROPOSED, AAppoint draft, discussion #1199).

The rule under test: no party gains from a record it alone controls. A no-show
that pays the business needs a source the business does not control, declared
before the buyer committed, that could have attested arrival and did not.
"""

from absl.testing import absltest
from framework.decorators import outside_catalog, requires_capability
from local_services import capabilities as caps
from local_services.base import LocalServicesIntegrationTestBase

T0 = "2027-02-01T09:00:00-05:00"
STARTS = "2027-02-23T10:00:00-05:00"
AFTER_ALL = "2027-03-10T00:00:00-05:00"
BUSINESS_ONLY = [{"type": "business_staff", "party": "business"}]
WITH_BUYER = BUSINESS_ONLY + [{"type": "buyer_device", "party": "buyer"}]


@requires_capability(caps.ATTENDANCE)
class NoShowEvidenceTest(LocalServicesIntegrationTestBase):
  """Who may say the buyer did not come."""

  def visit(self, sources: list[dict]) -> str:
    """Book a home visit with no withdrawal right; return the booking id."""
    self.at(T0)
    s = self.scenario(
      kind="appointment",
      starts=[STARTS],
      tz="America/New_York",
      jurisdiction="US-OH",
      sale_context="on_premises",
      policy={"declared_sources": sources},
    )
    return self.assert_success(
      self.book(s["service_id"], s["slot_ids"][0]), "booking"
    )["id"]

  def event(self, booking_id: str, event: str, **kw) -> None:
    """Record what happened at the door."""
    self.sim("attendance", {"booking_id": booking_id, "event": event, **kw})

  def outcome(self, booking_id: str) -> dict:
    """Settle by moving past every window; return the attendance object."""
    self.at(AFTER_ALL)
    return self.booking(booking_id)["attendance"]

  @outside_catalog(
    "Proposed (#1199, rule from the #1199 reply): a no-show recorded only "
    "by the business, with no declared source outside the business, settles "
    "as release and never as a forfeit"
  )
  def test_business_record_alone_never_forfeits(self) -> None:
    """Technician app only; the business says nobody was home."""
    b = self.visit(BUSINESS_ONLY)
    self.event(b, "provider_arrived", at="2027-02-23T10:10:00-05:00")
    self.event(b, "business_no_show")
    att = self.outcome(b)
    self.assertEqual(
      att["outcome"]["type"],
      "commitment.release",
      msg="the business's own no-show record moved the forfeit: "
      f"{att['outcome']}",
    )
    self.assertNotEqual(
      att.get("outcome_event", {}).get("type"), "commitment.forfeit"
    )

  @outside_catalog(
    "Proposed (#1199): when a source on the buyer's side was declared and "
    "stayed silent through the window, the no-show is admissible and the "
    "forfeit applies, final no earlier than the contest window's close"
  )
  def test_silent_buyer_side_source_supports_a_forfeit(self) -> None:
    """Buyer-device check-in declared; it never fired."""
    b = self.visit(WITH_BUYER)
    self.event(b, "provider_arrived", at="2027-02-23T10:10:00-05:00")
    att = self.outcome(b)
    self.assertEqual(att["determination"]["state"], "no_show")
    self.assertEqual(att["outcome_event"]["type"], "commitment.forfeit")

  @outside_catalog(
    "Proposed (#1198 settlement precedence): when the business travels and "
    "arrives after the window closed, the failure is the provider's and the "
    "commitment releases"
  )
  def test_late_provider_releases(self) -> None:
    """The technician arrives 40 minutes after the window closed."""
    b = self.visit(WITH_BUYER)
    self.event(b, "provider_arrived", at="2027-02-23T12:40:00-05:00")
    att = self.outcome(b)
    self.assertEqual(att["outcome"]["type"], "commitment.release")

  @outside_catalog(
    "AAppoint draft 2026-11-27: an arrival attestation sets state arrived "
    "and applies on_arrived; it never moves the forfeit"
  )
  def test_arrival_attestation_applies_on_arrived(self) -> None:
    """The buyer's device attests arrival inside the window."""
    b = self.visit(WITH_BUYER)
    self.event(b, "provider_arrived", at="2027-02-23T10:10:00-05:00")
    self.event(
      b,
      "attest_arrival",
      source_type="buyer_device",
      party="buyer",
      at="2027-02-23T10:12:00-05:00",
    )
    att = self.outcome(b)
    self.assertEqual(att["state"], "arrived")
    self.assertNotEqual(att["outcome"]["type"], "commitment.forfeit")


if __name__ == "__main__":
  absltest.main()
