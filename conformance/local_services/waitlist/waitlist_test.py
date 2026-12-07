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

"""Waitlist offers on a cancelled appointment (USP 11.1)."""

from absl.testing import absltest
from framework.decorators import outside_catalog, requires_capability
from local_services import capabilities as caps
from local_services.base import LocalServicesIntegrationTestBase, codes

T0 = "2027-01-04T09:00:00+00:00"


@requires_capability(caps.WAITLIST)
class WaitlistTest(LocalServicesIntegrationTestBase):
  """Join, offer on cancellation, accept, and offer expiry."""

  def setUp(self) -> None:
    """Start every test at the same instant."""
    super().setUp()
    self.at(T0)

  def full_slot(self) -> tuple[str, str, str]:
    """Book an appointment slot; return (service_id, slot_id, booking_id)."""
    s = self.scenario(kind="appointment")
    svc, slot = s["service_id"], s["slot_ids"][0]
    booking = self.assert_success(self.book(svc, slot), "booking")
    return svc, slot, booking["id"]

  def join(self, svc: str, slot: str, email: str) -> dict:
    """Join Waitlist; return the entry."""
    return self.assert_success(
      self.usp(
        "POST",
        "/waitlist",
        {"service_id": svc, "slot_id": slot, "buyer": {"email": email}},
      ),
      "entry",
    )

  @outside_catalog(
    "USP 11.1.3: accepting an offer MUST atomically create a booking for "
    "the offered slot, and the response carries both the accepted entry and "
    "the booking; positions are 1-based"
  )
  def test_accept_creates_the_booking_atomically(self) -> None:
    """A cancellation opens the slot to position 1, who books it."""
    svc, slot, booking_id = self.full_slot()
    first = self.join(svc, slot, "first@example.com")
    second = self.join(svc, slot, "second@example.com")
    self.assertEqual((first["position"], second["position"]), (1, 2))
    self.usp("POST", f"/bookings/{booking_id}/cancel", {})
    offered = self.usp("GET", f"/waitlist/{first['id']}").json()["entry"]
    self.assertEqual(offered["status"], "offered")
    self.assertIn("offer_expires_at", offered)
    accepted = self.usp("POST", f"/waitlist/{first['id']}/accept").json()
    self.assertEqual(codes(accepted), [])
    self.assertEqual(accepted["entry"]["status"], "accepted")
    self.assertEqual(accepted["booking"]["slot_id"], slot)
    self.assertEqual(accepted["booking"]["status"], "confirmed")

  @outside_catalog(
    "USP 11.1.2 and 11.1.6: an offer that lapses cannot be accepted "
    "(offer_expired) and the slot moves on to the next entry"
  )
  def test_lapsed_offer_moves_to_the_next_entry(self) -> None:
    """Position 1 lets the offer lapse; position 2 is offered."""
    svc, slot, booking_id = self.full_slot()
    first = self.join(svc, slot, "first@example.com")
    second = self.join(svc, slot, "second@example.com")
    self.usp("POST", f"/bookings/{booking_id}/cancel", {})
    self.advance("P1DT1H")
    late = self.usp("POST", f"/waitlist/{first['id']}/accept")
    self.assert_outcome(late, "offer_expired")
    nxt = self.usp("GET", f"/waitlist/{second['id']}").json()["entry"]
    self.assertEqual(nxt["status"], "offered")
    self.assertEqual(nxt["position"], 1)


if __name__ == "__main__":
  absltest.main()
