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

"""Withdrawal deadlines are instants the business states (PROPOSED).

`withdrawal_deadline` is the #1165 0.3 field, carried here on the
`me.aappoint.attendance` commitment terms as proposed in #1198. The business
computes it under the law of its contract; a platform only displays it. Each
file in `fixtures/withdrawal/` is one jurisdiction case with the expected
instant, the primary source, and the wrong answers it rules out.
"""

from datetime import datetime, timedelta
import json
from absl.testing import absltest, parameterized
from framework.decorators import outside_catalog, requires_capability
from local_services import capabilities as caps
from local_services.base import FIXTURES_DIR, LocalServicesIntegrationTestBase

CASES = [
  json.loads(p.read_text(encoding="utf-8"))
  for p in sorted((FIXTURES_DIR / "withdrawal").glob("*.json"))
]
EXECUTABLE = [c for c in CASES if c.get("status") != "open-question"]
OPEN = [c for c in CASES if c.get("status") == "open-question"]


def same_instant_and_offset(a: str, b: str) -> bool:
  """Return whether two RFC 3339 strings name one instant with one offset."""
  x, y = datetime.fromisoformat(a), datetime.fromisoformat(b)
  return x == y and x.utcoffset() == y.utcoffset()


@requires_capability(caps.ATTENDANCE)
class WithdrawalDeadlineTest(
  LocalServicesIntegrationTestBase, parameterized.TestCase
):
  """The stated deadline matches the fixture to the second and the offset."""

  def concluded_booking(self, case: dict) -> dict:
    """Conclude a booking at the fixture's instant; return its terms."""
    self.at(case["concluded_at"])
    start = (
      datetime.fromisoformat(case["concluded_at"]) + timedelta(days=30)
    ).isoformat()
    s = self.scenario(
      kind="appointment", starts=[start], policy={}, **case["scenario"]
    )
    booking = self.assert_success(
      self.book(s["service_id"], s["slot_ids"][0]), "booking"
    )
    return booking["attendance"]["commitment_terms"]

  @parameterized.named_parameters(*[(c["id"], c) for c in EXECUTABLE])
  @outside_catalog(
    "Proposed (#1165 0.3, #1198): withdrawal_deadline is the instant the "
    "right ends, computed by the business under its law, in the buyer's "
    "local offset, as an exclusive bound; null when no right applies"
  )
  def test_deadline_matches_fixture(self, case: dict) -> None:
    """One jurisdiction fixture, end to end."""
    terms = self.concluded_booking(case)
    self.assertIn(
      "withdrawal_deadline",
      terms,
      msg="withdrawal_deadline is absent; when no right applies it MUST be "
      "null, because absent means 'not stated'",
    )
    got, want = terms["withdrawal_deadline"], case["expect_withdrawal_deadline"]
    if want is None:
      self.assertIsNone(got, msg=f"{case['id']}: {case['why']}")
      return
    self.assertIsNotNone(got, msg=f"{case['id']}: expected {want}")
    wrong = {w["answer"]: w["behaviour"] for w in case["wrong_answers"]}
    self.assertTrue(
      same_instant_and_offset(got, want),
      msg=f"{case['id']}: got {got}, want {want}"
      + (f" ({wrong[got]})" if got in wrong else "")
      + f". {case['why']}",
    )
    self.assertEqual(
      terms.get("concluded_at") is not None,
      True,
      msg="concluded_at, the input to the deadline, is absent",
    )

  @parameterized.named_parameters(*[(c["id"], c) for c in OPEN])
  @outside_catalog(
    "Open question for #1165: 16 CFR 429.0(a)(5) gives different answers "
    "for two lines sold on one buyer-requested repair visit"
  )
  def test_per_line_deadline(self, case: dict) -> None:
    """Documents the case a single deadline per conversion cannot state."""
    self.skip_not_exercised(
      f"{case['id']}: no draft carries a per-line withdrawal_deadline yet; "
      f"{case['consequence_for_the_draft']}"
    )


if __name__ == "__main__":
  absltest.main()
