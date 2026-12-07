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

"""Double-booking under real concurrency (USP 4.1, 4.2, 5.3.1).

Sends N Create Booking requests for one appointment slot at the same moment,
from N threads, without holds. Exactly one may succeed. The count of
concurrent requests is a fixture key (`concurrent_requests`).
"""

from concurrent.futures import ThreadPoolExecutor
import threading
import logging

from absl.testing import absltest
from framework.decorators import outside_catalog
import httpx
from local_services.base import LocalServicesIntegrationTestBase, codes

T0 = "2027-01-04T09:00:00+00:00"


class DoubleBookingTest(LocalServicesIntegrationTestBase):
  """N simultaneous bookings, one slot."""

  @outside_catalog(
    "USP 4.1 (Non-transactional): businesses MUST validate slot "
    "availability at booking creation; with N concurrent Create Booking "
    "requests for a single-unit slot exactly one succeeds and the rest are "
    "slot_unavailable"
  )
  def test_concurrent_bookings_one_slot(self) -> None:
    """Fire N requests behind a barrier; count the winners."""
    n = int(self.require_trigger("concurrent_requests"))
    self.at(T0)
    s = self.scenario(kind="appointment")
    svc, slot = s["service_id"], s["slot_ids"][0]
    barrier = threading.Barrier(n)
    url = f"{self.usp_base}/bookings"

    def attempt(i: int) -> dict:
      body = {
        "service_id": svc,
        "slot_id": slot,
        "party_size": 1,
        "buyer": {"email": f"racer{i}@example.com"},
      }
      with httpx.Client(timeout=15.0) as client:
        barrier.wait()
        return client.post(url, json=body, headers=self.get_headers()).json()

    with ThreadPoolExecutor(max_workers=n) as pool:
      results = list(pool.map(attempt, range(n)))
    winners = [r for r in results if "booking" in r and not codes(r)]
    losers = [r for r in results if "slot_unavailable" in codes(r)]
    logging.info(
      "[race] %d concurrent requests: %d booked, %d slot_unavailable",
      n,
      len(winners),
      len(losers),
    )
    self.assertEqual(len(winners), 1, msg=f"{len(winners)} of {n} booked")
    self.assertEqual(len(losers), n - 1)


if __name__ == "__main__":
  absltest.main()
