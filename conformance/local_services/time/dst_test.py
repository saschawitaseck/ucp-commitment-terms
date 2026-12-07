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

"""Time zones and daylight-saving transitions (USP 4.1, vector 103).

Executes USP flow vector 103-dst-spanning-slot over HTTP, plus the EU
spring-forward night of 28 March 2027, on a 30-minute grid of starts across
the local night.
"""

from datetime import datetime
import re
from zoneinfo import ZoneInfo
from absl.testing import absltest, parameterized
from framework.decorators import outside_catalog
from local_services.base import LocalServicesIntegrationTestBase

OFFSET = re.compile(r"(Z|[+-]\d{2}:\d{2})$")

# (case, zone, local date, service minutes, a slot vector 103 pins exactly)
NIGHTS = (
  (
    "us_fall_back_103",
    "America/New_York",
    "2026-11-01",
    90,
    ("2026-11-01T01:00:00-04:00", "2026-11-01T01:30:00-05:00"),
  ),
  (
    "us_spring_forward_103",
    "America/New_York",
    "2026-03-08",
    60,
    ("2026-03-08T01:30:00-05:00", "2026-03-08T03:30:00-04:00"),
  ),
  (
    "eu_spring_forward",
    "Europe/Berlin",
    "2027-03-28",
    90,
    ("2027-03-28T01:30:00+01:00", "2027-03-28T04:00:00+02:00"),
  ),
)


class DaylightSavingTest(
  LocalServicesIntegrationTestBase, parameterized.TestCase
):
  """Slots across a DST change are instants, never wall-clock labels."""

  def slots(self, zone: str, day: str, minutes: int):
    """Provision the night; return (service_id, slots)."""
    self.at("2026-01-04T09:00:00+00:00")
    s = self.scenario(kind="dst_day", tz=zone, date=day, duration_min=minutes)
    r = self.usp("POST", "/availability/query", {"service_id": s["service_id"]})
    self.assert_response_status(r, 200)
    return s["service_id"], r.json()["slots"]

  @parameterized.named_parameters(*NIGHTS)
  @outside_catalog(
    "USP 4.1 Time arithmetic and vector 103: every slot timestamp carries "
    "an offset, duration is end minus start as instants, and no slot starts "
    "at a local time the zone skips"
  )
  def test_slots_are_instants(self, zone, day, minutes, pinned) -> None:
    """Offsets present, durations exact, no non-existent local starts."""
    _, slots = self.slots(zone, day, minutes)
    self.assertTrue(slots, msg="no slots returned for the night")
    tz = ZoneInfo(zone)
    for v in slots:
      for key in ("start", "end"):
        self.assertRegex(v[key], OFFSET, msg=f"{key} lacks an offset: {v}")
        label = datetime.fromisoformat(v[key])
        local = label.astimezone(tz)
        self.assertEqual(
          (local.replace(tzinfo=None), local.utcoffset()),
          (label.replace(tzinfo=None), label.utcoffset()),
          msg=f"{v[key]} is not a real local time in {zone}",
        )
      length = datetime.fromisoformat(v["end"]) - datetime.fromisoformat(
        v["start"]
      )
      self.assertEqual(
        length.total_seconds(),
        minutes * 60,
        msg=f"slot {v['start']}..{v['end']} is {length}",
      )
    starts = {(v["start"], v["end"]) for v in slots}
    self.assertIn(pinned, starts, msg="the slot the vector pins is missing")

  @parameterized.named_parameters(*NIGHTS)
  @outside_catalog(
    "USP vector 103 then.overlap_rule: two slots overlap if and only if "
    "their instant ranges intersect; booking one slot takes exactly the "
    "slots that overlap it"
  )
  def test_overlap_is_decided_on_instants(self, zone, day, minutes, pinned):
    """Book the pinned slot; exactly the overlapping slots go away."""
    svc, slots = self.slots(zone, day, minutes)
    matches = [v for v in slots if (v["start"], v["end"]) == pinned]
    self.assertTrue(
      matches,
      msg=f"no slot {pinned[0]}..{pinned[1]} (vector "
      "103) among: " + ", ".join(v["start"] for v in slots),
    )
    target = matches[0]
    self.assert_success(self.book(svc, target["id"]), "booking")
    after = {
      v["id"]: v
      for v in self.usp(
        "POST", "/availability/query", {"service_id": svc}
      ).json()["slots"]
    }
    t0, t1 = (datetime.fromisoformat(target[k]) for k in ("start", "end"))
    for v in slots:
      s0, s1 = (datetime.fromisoformat(v[k]) for k in ("start", "end"))
      taken = after[v["id"]]["state"] != "available"
      self.assertEqual(
        taken,
        s0 < t1 and t0 < s1,
        msg=f"slot {v['start']}..{v['end']} is "
        f"{'taken' if taken else 'free'} after booking "
        f"{target['start']}..{target['end']}",
      )


if __name__ == "__main__":
  absltest.main()
