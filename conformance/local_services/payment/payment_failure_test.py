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

"""A declined payment leaves no confirmed booking (charter #922, Phase 1).

The charter's Phase 1 acceptance names three vector sets: hold expiry during
checkout, double-booking under concurrency, and payment failure leaving no
confirmed booking. This module is the third, on a UCP checkout carrying the
USP booking object (USP 7.4). USP flow vector 104 covers the converse (the
charge succeeds and the booking write fails); it needs a fault hook in the
business and is left to a later revision.

Test credentials: an instrument whose token contains `decline` is declined by
the business's test payment handler, as the shopping tests' simulated
handlers do for their failure paths.
"""

from absl.testing import absltest
from framework.decorators import outside_catalog, requires_capability
from local_services import capabilities as caps
from local_services.base import LocalServicesIntegrationTestBase, codes

T0 = "2027-01-04T09:00:00+00:00"
STARTS = "2027-02-01T10:00:00+00:00"


def payment(token: str) -> dict:
  """Return a Complete Checkout payment with one test instrument."""
  return {
    "payment": {
      "instruments": [
        {
          "id": "pi_1",
          "handler_id": "test_handler",
          "type": "card",
          "selected": True,
          "credential": {"type": "token", "token": token},
        }
      ]
    }
  }


@requires_capability(caps.PAID_BOOKINGS)
@requires_capability(caps.CHECKOUT)
class PaymentFailureTest(LocalServicesIntegrationTestBase):
  """Payment failure leaves no confirmed booking and keeps the slot."""

  def open_checkout(self) -> tuple[dict, dict]:
    """Create a checkout for a fresh one-slot appointment."""
    self.at(T0)
    s = self.scenario(kind="appointment", starts=[STARTS])
    created = self.ucp(
      "POST",
      "/checkout-sessions",
      {
        "currency": "EUR",
        "buyer": self.BUYER,
        "line_items": [{"item": {"id": s["service_id"]}, "quantity": 1}],
        "booking": {
          "service_id": s["service_id"],
          "slot": {"id": s["slot_ids"][0]},
        },
      },
    )
    return s, created.json()

  @outside_catalog(
    "Charter #922 Phase 1 and UCP checkout Standard Errors: a declined "
    "payment returns payment_failed, completes nothing, and leaves no "
    "confirmed booking; the slot stays bookable"
  )
  def test_declined_payment_leaves_no_booking(self) -> None:
    """Decline the card; nothing is booked and the slot is still free."""
    s, c = self.open_checkout()
    done = self.ucp(
      "POST", f"/checkout-sessions/{c['id']}/complete", payment("tok_decline")
    ).json()
    self.assertIn("payment_failed", codes(done))
    self.assertNotEqual(done["status"], "completed")
    self.assertNotIn(
      "id",
      done.get("booking", {}),
      msg=f"a booking exists after a declined payment: {done.get('booking')}",
    )
    other = self.book(s["service_id"], s["slot_ids"][0])
    self.assert_success(other, "booking")

  @outside_catalog(
    "UCP checkout Standard Errors (payment_failed is recoverable) and "
    "Complete Checkout retries: after a decline, completing again with "
    "another instrument and a fresh idempotency key books exactly once"
  )
  def test_retry_with_another_card_books_once(self) -> None:
    """Decline, then pay with a good card: one booking, one order."""
    _, c = self.open_checkout()
    self.ucp(
      "POST", f"/checkout-sessions/{c['id']}/complete", payment("tok_decline")
    )
    done = self.ucp(
      "POST", f"/checkout-sessions/{c['id']}/complete", payment("tok_ok")
    ).json()
    self.assertEqual(done["status"], "completed", msg=str(done)[:300])
    self.assertEqual(done["booking"]["status"], "confirmed")
    again = self.ucp("GET", f"/checkout-sessions/{c['id']}").json()
    self.assertEqual(again["booking"]["id"], done["booking"]["id"])


if __name__ == "__main__":
  absltest.main()
