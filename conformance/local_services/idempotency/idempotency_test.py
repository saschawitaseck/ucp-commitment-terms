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

"""Idempotency of state-changing booking requests (USP 9.1.1, 5.3.1)."""

import uuid
from absl.testing import absltest
from framework.decorators import outside_catalog
from local_services.base import LocalServicesIntegrationTestBase

T0 = "2027-01-04T09:00:00+00:00"


class BookingIdempotencyTest(LocalServicesIntegrationTestBase):
  """Retries after a lost response must not double-book."""

  def setUp(self) -> None:
    """Start every test at the same instant."""
    super().setUp()
    self.at(T0)

  @outside_catalog(
    "USP 9.1.1 and 5.3.1 (without a hold): a second POST /bookings with the "
    "same Idempotency-Key and parameters MUST return the same booking; the "
    "same key with different parameters MUST return 409 Conflict"
  )
  def test_create_booking_retry_returns_the_same_booking(self) -> None:
    """A lost response, retried, is the same booking, not slot_unavailable."""
    s = self.scenario(
      kind="appointment",
      starts=["2027-02-01T10:00:00+00:00", "2027-02-01T12:00:00+00:00"],
    )
    svc, slot, other = s["service_id"], s["slot_ids"][0], s["slot_ids"][1]
    key = str(uuid.uuid4())
    first = self.book(svc, slot, **{"idempotency-key": key})
    booking = self.assert_success(first, "booking")
    retry = self.book(svc, slot, **{"idempotency-key": key})
    self.assertEqual(retry.status_code, first.status_code)
    self.assertEqual(retry.json()["booking"]["id"], booking["id"])
    conflict = self.book(svc, other, **{"idempotency-key": key})
    self.assert_response_status(conflict, 409)

  @outside_catalog(
    "USP 9.1.1: hold creation is state-modifying, so a retried Hold Slot "
    "with the same Idempotency-Key returns the stored hold instead of "
    "colliding with itself as slot_unavailable"
  )
  def test_hold_retry_returns_the_same_hold(self) -> None:
    """Without idempotency, a retried hold locks the buyer out of the slot."""
    s = self.scenario(kind="appointment")
    svc, slot = s["service_id"], s["slot_ids"][0]
    key = str(uuid.uuid4())
    first = self.assert_success(
      self.usp(
        "POST",
        "/availability/holds",
        {"slot_id": slot, "service_id": svc, "spots": 1},
        **{"idempotency-key": key},
      ),
      "hold",
    )
    retry = self.usp(
      "POST",
      "/availability/holds",
      {"slot_id": slot, "service_id": svc, "spots": 1},
      **{"idempotency-key": key},
    )
    self.assertEqual(
      retry.json().get("hold", {}).get("id"),
      first["id"],
      msg=f"retry answered {retry.text}",
    )

  @outside_catalog(
    "Proposed (USP 9.1.1 and UCP leave key scope to the resource; "
    "draft-ietf-httpapi-idempotency-key-header-09 section 5 recommends a "
    "composite key; UCP's reference Business scopes by platform profile and "
    "operation): the same Idempotency-Key from another platform never "
    "replays the first platform's booking"
  )
  def test_key_from_another_platform_is_a_new_request(self) -> None:
    """Platform B reusing platform A's key must not receive A's booking."""
    s = self.scenario(kind="appointment")
    svc, slot = s["service_id"], s["slot_ids"][0]
    key = str(uuid.uuid4())
    mine = self.assert_success(
      self.book(svc, slot, **{"idempotency-key": key}), "booking"
    )
    other = self.book(
      svc,
      slot,
      **{
        "idempotency-key": key,
        "UCP-Agent": 'profile="https://other-platform.example/profile.json"',
      },
    )
    self.assertNotEqual(
      other.json().get("booking", {}).get("id"),
      mine["id"],
      msg="another platform's request with the same key was answered with "
      f"the first platform's booking: {other.text[:300]}",
    )


if __name__ == "__main__":
  absltest.main()
