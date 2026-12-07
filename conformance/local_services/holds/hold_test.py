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

"""Holds: concurrency, expiry and conversion (USP 4.2, 4.2.1).

Executes USP flow vectors 101 (hold expiry during checkout) and 102
(concurrent holds on one slot) against a running server. The vectors are
Wix's; this module only drives them over HTTP.
"""

from absl.testing import absltest
from framework.decorators import outside_catalog, requires_capability
from local_services import capabilities as caps
from local_services.base import LocalServicesIntegrationTestBase, codes

T0 = "2027-01-04T09:00:00+00:00"


@requires_capability(caps.AVAILABILITY)
class HoldTest(LocalServicesIntegrationTestBase):
  """Hold Slot, Release Slot and hold conversion on Create Booking."""

  def setUp(self) -> None:
    """Skip unless the business advertises holds (USP 4: `holds: true`)."""
    super().setUp()
    if not self.capability_config(caps.AVAILABILITY).get("holds"):
      self.skip_not_exercised("the availability capability has holds: false")
    self.at(T0)

  @outside_catalog(
    "USP 4.2 Concurrent Holds: for an appointment slot the business MUST "
    "NOT accept more than one active hold; a second hold MUST be rejected "
    "with slot_unavailable (vector 102, appointment variant)"
  )
  def test_second_hold_on_appointment_slot_is_slot_unavailable(self) -> None:
    """Given an active hold on an appointment slot, a second hold fails."""
    s = self.scenario(kind="appointment")
    svc, slot = s["service_id"], s["slot_ids"][0]
    self.assert_success(self.hold(svc, slot), "hold")
    second = self.hold(svc, slot)
    self.assert_outcome(second, "slot_unavailable")
    self.assertNotIn("hold", second.json())

  @outside_catalog(
    "USP 4.2 Concurrent Holds and vector 102-concurrent-holds-one-slot: "
    "capacity.remaining decrements when the hold is created, so a second "
    "hold for the last unit is slot_unavailable, not capacity_exceeded"
  )
  def test_group_capacity_is_consumed_at_hold(self) -> None:
    """Vector 102: two platforms race for the last unit of a group slot."""
    s = self.scenario(kind="group", capacity=1)
    svc, slot = s["service_id"], s["slot_ids"][0]
    first = self.assert_success(self.hold(svc, slot), "hold")
    second = self.hold(svc, slot)
    self.assert_outcome(second, "slot_unavailable")
    query = self.usp("POST", "/availability/query", {"service_id": svc})
    view = next(v for v in query.json()["slots"] if v["id"] == slot)
    self.assertEqual(view["capacity"]["remaining"], 0)
    self.assertEqual(view["capacity"]["held"], 1)
    # Expiry restores the unit (vector 102, third variant).
    self.advance("PT11M")
    self.assertEqual(first["status"], "active")
    self.assert_success(self.hold(svc, slot), "hold")

  @outside_catalog(
    "USP 4.2.1 failure matrix and vector 101-hold-expiry-during-checkout: "
    "converting an expired hold whose slot is still bookable returns "
    "hold_expired and creates no booking"
  )
  def test_expired_hold_does_not_convert(self) -> None:
    """Vector 101: the hold lapses mid-checkout while the slot stays free."""
    s = self.scenario(kind="appointment")
    svc, slot = s["service_id"], s["slot_ids"][0]
    hold = self.assert_success(self.hold(svc, slot), "hold")
    self.advance("PT11M")
    late = self.book(svc, slot, hold["id"])
    self.assert_outcome(late, "hold_expired")
    self.assertNotIn("booking", late.json())
    # Still bookable: a fresh booking without the hold succeeds.
    self.assert_success(self.book(svc, slot), "booking")
    # Now the slot is gone, so the same lapsed hold reads slot_unavailable.
    self.assert_outcome(self.book(svc, slot, hold["id"]), "slot_unavailable")

  @outside_catalog(
    "USP 4.2.1: a released hold converts to hold_expired while the slot is "
    "bookable, and an unknown hold_id MUST be validation_error, not "
    "hold_expired"
  )
  def test_released_and_unknown_holds(self) -> None:
    """A released hold and a made-up hold id fail with different codes."""
    s = self.scenario(kind="appointment")
    svc, slot = s["service_id"], s["slot_ids"][0]
    hold = self.assert_success(self.hold(svc, slot), "hold")
    released = self.usp("DELETE", f"/availability/holds/{hold['id']}")
    self.assertEqual(released.json()["hold"]["status"], "released")
    self.assert_outcome(self.book(svc, slot, hold["id"]), "hold_expired")
    self.assert_outcome(
      self.book(svc, slot, "hold_does_not_exist"), "validation_error"
    )

  @outside_catalog(
    "USP 4.2.1 and 5.3.1: a converted hold replayed with the same request "
    "returns the existing booking; a second POST /bookings with the same "
    "hold_id MUST NOT create a duplicate"
  )
  def test_converted_hold_replay_returns_the_same_booking(self) -> None:
    """The hold id is a natural idempotency key."""
    s = self.scenario(kind="appointment")
    svc, slot = s["service_id"], s["slot_ids"][0]
    hold = self.assert_success(self.hold(svc, slot), "hold")
    first = self.assert_success(self.book(svc, slot, hold["id"]), "booking")
    again = self.assert_success(self.book(svc, slot, hold["id"]), "booking")
    self.assertEqual(
      again["id"],
      first["id"],
      msg="replaying the hold_id created a second booking",
    )

  @outside_catalog(
    "USP 4.2.1: party_size above the hold's spots is capacity_exceeded and "
    "leaves the hold active, so a retry that fits still converts"
  )
  def test_capacity_exceeded_keeps_the_hold_active(self) -> None:
    """A too-large party is refused without losing the reservation."""
    s = self.scenario(kind="group", capacity=5)
    svc, slot = s["service_id"], s["slot_ids"][0]
    hold = self.assert_success(self.hold(svc, slot, spots=2), "hold")
    self.assert_outcome(
      self.book(svc, slot, hold["id"], party_size=3), "capacity_exceeded"
    )
    ok = self.book(svc, slot, hold["id"], party_size=2)
    self.assertEqual(codes(ok.json()), [])
    self.assertEqual(ok.json()["booking"]["party_size"], 2)


if __name__ == "__main__":
  absltest.main()
