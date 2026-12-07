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

"""Provisional date holds and the waitlist (PROPOSED, discussion #1198 v0.2).

A venue date is held for days while a couple visits, signs and pays. Anyone
after the holder joins the USP waitlist (USP 11.1). The rule under test: the
date may be offered to the waitlist only once the provisional hold can no
longer convert (expired or released). Offering it on a competing request,
which is what a "ranked second hold" amounts to, double-books.

`test_every_interleaving_books_the_date_at_most_once` does not trust a single
scenario. It explores every schedule of the buyer-side events (convert,
release, let expire, join, accept, let the offer lapse) breadth first, replays
each one on a fresh date, and checks two invariants after every step.
"""

from collections import deque
import logging

from absl.testing import absltest
from framework.decorators import outside_catalog, requires_capability
from local_services import capabilities as caps
from local_services.base import LocalServicesIntegrationTestBase, codes

T0 = "2027-01-04T09:00:00+01:00"
VENUE_DATE = "2027-09-18T14:00:00+02:00"
MAX_DEPTH = 6


@requires_capability(caps.PROVISIONAL_HOLD)
@requires_capability(caps.WAITLIST)
class ProvisionalHoldTest(LocalServicesIntegrationTestBase):
  """Provisional holds, competing requests and waitlist offers."""

  def setUp(self) -> None:
    """Start every test at the same instant."""
    super().setUp()
    self.at(T0)

  def venue_date(self) -> tuple[str, str]:
    """Provision one venue date; return (service_id, slot_id)."""
    s = self.scenario(
      kind="venue_date",
      starts=[VENUE_DATE],
      tz="Europe/Berlin",
      provisional_ttl="P7D",
    )
    return s["service_id"], s["slot_ids"][0]

  @outside_catalog(
    "Proposed in discussion #1198 v0.2: a provisional hold is a distinct "
    "kind that lasts days, carries the commitment terms the buyer will "
    "convert under, and still excludes a second hold (USP 4.2)"
  )
  def test_provisional_hold_lasts_days_and_excludes_a_second_hold(self):
    """The date is held for days, not minutes, and only once."""
    svc, slot = self.venue_date()
    hold = self.assert_success(self.hold(svc, slot, kind="provisional"), "hold")
    self.assertEqual(hold.get("kind"), "provisional")
    self.advance("P2D")
    competitor = self.hold(svc, slot, kind="provisional")
    self.assert_outcome(competitor, "slot_unavailable")
    # Two days in, the first hold is still the one that converts.
    booked = self.assert_success(self.book(svc, slot, hold["id"]), "booking")
    self.assertEqual(booked["hold_id"], hold["id"])

  @outside_catalog(
    "Proposed in discussion #1198 v0.2: a competing request joins the USP "
    "11.1 waitlist and is offered the date only after the provisional hold "
    "is released or expires"
  )
  def test_competitor_is_offered_only_after_release(self) -> None:
    """Joining does not create a second claim; release opens position 1."""
    svc, slot = self.venue_date()
    hold = self.assert_success(self.hold(svc, slot, kind="provisional"), "hold")
    entry = self.assert_success(
      self.usp(
        "POST",
        "/waitlist",
        {"service_id": svc, "slot_id": slot, "buyer": self.BUYER},
      ),
      "entry",
    )
    self.assertEqual(
      entry["status"],
      "waiting",
      msg="the date was offered to a competitor while the "
      "provisional hold could still convert",
    )
    self.assertEqual(entry["position"], 1)
    self.usp("DELETE", f"/availability/holds/{hold['id']}")
    after = self.usp("GET", f"/waitlist/{entry['id']}").json()["entry"]
    self.assertEqual(after["status"], "offered")
    accepted = self.usp("POST", f"/waitlist/{entry['id']}/accept")
    self.assertEqual(codes(accepted.json()), [])
    self.assertEqual(accepted.json()["booking"]["slot_id"], slot)

  # ------------------------------------------------- exhaustive schedules

  def _replay(self, schedule: tuple[str, ...]) -> dict:
    """Replay one schedule on a fresh date; return what the server showed.

    Raises AssertionError, with the schedule, when an invariant breaks.
    """
    self.at(T0)
    svc, slot = self.venue_date()
    hold = self.assert_success(self.hold(svc, slot, kind="provisional"), "hold")
    seen = {"hold": "active", "entry": "none", "bookings": 0, "entry_id": None}

    def refresh_entry():
      if seen["entry_id"]:
        got = self.usp("GET", f"/waitlist/{seen['entry_id']}").json()
        seen["entry"] = got["entry"]["status"]

    for step, event in enumerate(schedule, 1):
      if event == "holder_converts":
        r = self.book(svc, slot, hold["id"])
        if "booking" in r.json() and not codes(r.json()):
          seen["bookings"] += 1
          seen["hold"] = "converted"
      elif event == "holder_releases":
        self.usp("DELETE", f"/availability/holds/{hold['id']}")
        seen["hold"] = "released"
      elif event == "hold_expires":
        self.advance("P7DT1H")
        seen["hold"] = "expired"
      elif event == "competitor_joins_waitlist":
        r = self.usp(
          "POST",
          "/waitlist",
          {
            "service_id": svc,
            "slot_id": slot,
            "buyer": {"email": "competitor@example.com"},
          },
        )
        seen["entry_id"] = r.json()["entry"]["id"]
      elif event == "competitor_accepts":
        r = self.usp("POST", f"/waitlist/{seen['entry_id']}/accept")
        if "booking" in r.json() and not codes(r.json()):
          seen["bookings"] += 1
      elif event == "offer_expires":
        self.advance("P1DT1H")
      refresh_entry()
      trace = " -> ".join(schedule[:step])
      self.assertLessEqual(
        seen["bookings"], 1, msg=f"the date was booked twice after: {trace}"
      )
      if seen["entry"] == "offered":
        self.assertNotEqual(
          seen["hold"],
          "active",
          msg="the date was offered to the waitlist while the provisional "
          f"hold could still convert, after: {trace}",
        )
    return seen

  @staticmethod
  def _enabled(seen: dict) -> list[str]:
    """Buyer-side events that are possible in the observed state."""
    out = []
    if seen["hold"] == "active":
      out += ["holder_converts", "holder_releases", "hold_expires"]
    if seen["entry"] == "none":
      out.append("competitor_joins_waitlist")
    if seen["entry"] == "offered":
      out += ["competitor_accepts", "offer_expires"]
    return out

  @outside_catalog(
    "Proposed in discussion #1198 v0.2: with a provisional hold and a USP "
    "11.1 waitlist on one date, no schedule of convert, release, expiry, "
    "join, accept and offer expiry books the date twice, and no offer is "
    "made while the hold can still convert"
  )
  def test_every_interleaving_books_the_date_at_most_once(self) -> None:
    """Breadth-first over every buyer-side schedule, replayed live."""
    queue, explored, complete = deque([()]), 0, 0
    while queue:
      schedule = queue.popleft()
      seen = self._replay(schedule)
      explored += 1
      nxt = self._enabled(seen) if len(schedule) < MAX_DEPTH else []
      if not nxt:
        complete += 1
      queue.extend(schedule + (e,) for e in nxt)
    # Recorded for the report; the count is part of the evidence.
    logging.info(
      "[interleavings] schedules replayed: %d, complete schedules: %d",
      explored,
      complete,
    )
    self.assertGreater(complete, 1)


if __name__ == "__main__":
  absltest.main()
