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

"""Visit -> quote -> job on a UCP checkout (PR #930 draft, #1165 0.3).

The quotation is the business's, issued after a site visit. The buyer accepts
it by id on a checkout that carries the USP booking object (USP 7.4);
completing the checkout creates the job booking. PR #930 and #1165 0.3 differ
on a late acceptance: #930 reports the quotation `expired` with a
`quote_changed` warning, #1165 0.3 reports `accepted_pending_reconfirmation`.
These tests accept either and pin only what both agree on: a late click is not
an acceptance, and no contract (so no withdrawal clock) exists until the
business reconfirms.
"""

from datetime import datetime
from absl.testing import absltest
from framework.decorators import outside_catalog, requires_capability
from local_services import capabilities as caps
from local_services.base import LocalServicesIntegrationTestBase, codes

LISTED = 10000


@requires_capability(caps.QUOTE)
@requires_capability(caps.PAID_BOOKINGS)
@requires_capability(caps.ATTENDANCE)
class QuoteToJobTest(LocalServicesIntegrationTestBase):
  """Accepting a site-visit quotation and converting it into a job."""

  def trade_job(
    self, *, now: str, valid_until: str, starts: str, **law
  ) -> dict:
    """Provision a job with a quotation issued to the test buyer."""
    self.at(now)
    spec = {
      "jurisdiction": "AT",
      "sale_context": "off_premises",
      "tz": "Europe/Vienna",
      "buyer_tz": "Europe/Vienna",
    }
    spec.update(law)
    return self.scenario(
      kind="appointment",
      starts=[starts],
      price=LISTED,
      policy={},
      quote={
        "subtotal": 42000,
        "expires_at": valid_until,
        "buyer_email": self.BUYER["email"],
      },
      **spec,
    )

  def checkout(self, s: dict, immediate: bool = False):
    """Create Checkout accepting the quotation for the job."""
    return self.ucp(
      "POST",
      "/checkout-sessions",
      {
        "currency": "EUR",
        "buyer": self.BUYER,
        "line_items": [{"item": {"id": s["service_id"]}, "quantity": 1}],
        "quote": {"accepted_id": s["quote_id"]},
        "booking": {
          "service_id": s["service_id"],
          "slot": {"id": s["slot_ids"][0]},
          "immediate_start_requested": immediate,
        },
      },
    )

  @outside_catalog(
    "PR #930 (Working Draft), Reflecting an accepted quotation: when status "
    "is accepted, totals carry exactly one entry of type quote whose amount "
    "is the quotation subtotal minus the line item subtotals"
  )
  def test_in_time_acceptance_adds_one_quote_total(self) -> None:
    """Accept in time; totals state the agreed price exactly once."""
    s = self.trade_job(
      now="2027-01-04T10:00:00+01:00",
      valid_until="2027-01-08T00:00:00+01:00",
      starts="2027-02-15T08:00:00+01:00",
    )
    c = self.checkout(s).json()
    self.assertEqual(c["quote"]["status"], "accepted")
    quote_lines = [t for t in c["totals"] if t["type"] == "quote"]
    self.assertEqual(len(quote_lines), 1)
    self.assertEqual(quote_lines[0]["amount"], 42000 - LISTED)
    total = next(t for t in c["totals"] if t["type"] == "total")
    self.assertEqual(total["amount"], 42000)

  @outside_catalog(
    "PR #930 Scope and expiry plus #1165 0.3: a quotation accepted after "
    "expires_at does not resolve: no quote total, a quote_changed warning, "
    "and completing the checkout creates no job"
  )
  def test_late_click_is_not_an_acceptance(self) -> None:
    """Accept two days after expiry; nothing binding happens."""
    s = self.trade_job(
      now="2027-01-04T10:00:00+01:00",
      valid_until="2027-01-04T00:00:00+01:00",
      starts="2027-02-15T08:00:00+01:00",
    )
    c = self.checkout(s).json()
    self.assertIn(
      c["quote"]["status"], ("expired", "accepted_pending_reconfirmation")
    )
    self.assertIn("quote_changed", codes(c, "warning"))
    self.assertFalse([t for t in c["totals"] if t["type"] == "quote"])
    done = self.ucp("POST", f"/checkout-sessions/{c['id']}/complete", {})
    self.assertNotIn("order", done.json())
    self.assertNotEqual(done.json()["status"], "completed")

  @outside_catalog(
    "#1165 0.3 accepted_pending_reconfirmation, with the timing point "
    "proposed in #1165: after a late acceptance the contract is concluded "
    "when the business reconfirms, so the withdrawal clock starts there "
    "(Vienna worked case: valid_until 4 Jan, click 6 Jan, reconfirmed 11 Jan)"
  )
  def test_withdrawal_clock_starts_at_reconfirmation(self) -> None:
    """Counting from the click would end the right five days early."""
    s = self.trade_job(
      now="2027-01-06T19:12:00+01:00",
      valid_until="2027-01-04T00:00:00+01:00",
      starts="2027-02-15T08:00:00+01:00",
    )
    c = self.checkout(s).json()
    self.assertNotEqual(c["status"], "ready_for_complete")
    self.at("2027-01-11T08:30:00+01:00")
    self.sim(f"quotes/{s['quote_id']}/reconfirm")
    c = self.ucp("GET", f"/checkout-sessions/{c['id']}").json()
    self.assertEqual(c["status"], "ready_for_complete", msg=str(c))
    done = self.ucp("POST", f"/checkout-sessions/{c['id']}/complete", {})
    terms = done.json()["booking"]["attendance"]["commitment_terms"]
    self.assertEqual(
      datetime.fromisoformat(terms["concluded_at"]),
      datetime.fromisoformat("2027-01-11T08:30:00+01:00"),
    )
    self.assertEqual(
      datetime.fromisoformat(terms["withdrawal_deadline"]),
      datetime.fromisoformat("2027-01-26T00:00:00+01:00"),
      msg="14 days from 11 Jan end with Mon 25 Jan; from the 6 Jan click "
      "they would end with Wed 20 Jan",
    )

  @outside_catalog(
    "#1165 0.3 immediate_start_requested: a job whose start is before the "
    "withdrawal deadline needs the buyer's express request "
    "(Directive 2011/83/EU Art. 7(3), 8(8))"
  )
  def test_job_before_the_deadline_needs_an_express_request(self) -> None:
    """Without the request the checkout asks the buyer; with it, it books."""
    s = self.trade_job(
      now="2027-01-04T10:00:00+01:00",
      valid_until="2027-01-08T00:00:00+01:00",
      starts="2027-01-07T08:00:00+01:00",
    )
    c = self.checkout(s).json()
    self.assertEqual(
      c["status"],
      "incomplete",
      msg="the job starts before the withdrawal deadline but "
      "the checkout is ready without an express request",
    )
    self.assertTrue(codes(c), msg="no message tells the buyer why")
    c = self.ucp(
      "PUT",
      f"/checkout-sessions/{c['id']}",
      {"booking": {"immediate_start_requested": True}},
    ).json()
    self.assertEqual(c["status"], "ready_for_complete")
    done = self.ucp("POST", f"/checkout-sessions/{c['id']}/complete", {})
    terms = done.json()["booking"]["attendance"]["commitment_terms"]
    self.assertTrue(terms["immediate_start_requested"])


if __name__ == "__main__":
  absltest.main()
