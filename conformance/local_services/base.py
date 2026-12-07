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

"""Base class for the Local Services booking tests.

The tests drive the business through its USP REST endpoint, found in the
discovery profile under `dev.usp-protocol.services`, and its UCP checkout
endpoint under `dev.ucp.shopping`. Time and the world outside the protocol
(who arrived, when a quotation was reconfirmed) are moved through test-only
hooks guarded by `Simulation-Secret`, as `/testing/simulate-shipping` is for
the shopping tests. `local_services/fixtures/README.md` lists the hooks.
"""

import json
import logging
from pathlib import Path
from typing import Any

from framework.base_test import FLAGS, BaseIntegrationTest, flag_value
from framework.decorators import requires_capability
from local_services import capabilities as caps

FIXTURES_DIR = Path(__file__).parent / "fixtures"
DEFAULT_CONFORMANCE_INPUT = str(
  FIXTURES_DIR / "stub_business" / "conformance_input.json"
)
DEFAULT_FIXTURE_CONFIG = str(
  FIXTURES_DIR / "stub_business" / "test_fixtures.json"
)


def rest_endpoint(profile: dict[str, Any], service: str) -> str | None:
  """Return the REST endpoint a discovery profile lists for a service."""
  ucp = profile.get("ucp", profile)
  for entry in ucp.get("services", {}).get(service, []) or []:
    if entry.get("transport", "rest") == "rest" and entry.get("endpoint"):
      return str(entry["endpoint"]).rstrip("/")
  return None


def codes(body: Any, type_: str = "error") -> list[str]:
  """Return the codes of a response's messages of one type, in order."""
  if not isinstance(body, dict):
    return []
  return [
    m.get("code")
    for m in body.get("messages") or []
    if isinstance(m, dict) and m.get("type") == type_
  ]


@requires_capability(caps.BOOKINGS)
class LocalServicesIntegrationTestBase(BaseIntegrationTest):
  """Base integration test class for the Local Services booking tests."""

  default_conformance_input = DEFAULT_CONFORMANCE_INPUT

  BUYER = {
    "first_name": "Conformance",
    "last_name": "Test Buyer",
    "email": "conformance-test-buyer@example.com",
  }

  def setUp(self) -> None:
    """Load the fixtures and resolve the two endpoints."""
    super().setUp()
    path = Path(flag_value("fixture_config") or DEFAULT_FIXTURE_CONFIG)
    self.fixtures: dict[str, Any] = {}
    if path.exists():
      self.fixtures = json.loads(path.read_text(encoding="utf-8")).get(
        "test_fixtures", {}
      )
    else:
      logging.warning("Fixture config not found at %s", path)
    response = self.client.get(self.discovery_url)
    self.assert_response_status(response, 200)
    self.profile = response.json()
    self.usp_base = rest_endpoint(self.profile, caps.USP_SERVICE)
    self.ucp_base = rest_endpoint(self.profile, "dev.ucp.shopping")
    if not self.usp_base:
      self.fail(
        "the profile advertises bookings but no REST endpoint under "
        f"{caps.USP_SERVICE}"
      )

  # ----------------------------------------------------------- fixtures

  def require_trigger(self, name: str) -> Any:
    """Return what the fixtures declare for a trigger, or skip the test."""
    value = self.fixtures.get(name)
    if value in (None, False):
      self.skip_no_trigger(name)
    return value

  def capability_config(self, name: str) -> dict[str, Any]:
    """Return the first profile entry for a capability (its feature flags)."""
    ucp = self.profile.get("ucp", self.profile)
    entries = ucp.get("capabilities", {}).get(name) or [{}]
    return entries[0] if isinstance(entries, list) else entries

  # ---------------------------------------------------------- transport

  def usp(
    self, method: str, path: str, body: dict | None = None, **headers: str
  ):
    """Send a request to the USP endpoint and return the response."""
    sent = self.get_headers()
    sent.update(headers)
    return self.client.request(
      method, f"{self.usp_base}/{path.lstrip('/')}", json=body, headers=sent
    )

  def ucp(
    self, method: str, path: str, body: dict | None = None, **headers: str
  ):
    """Send a request to the UCP shopping endpoint and return the response."""
    if not self.ucp_base:
      self.skip_not_exercised("the profile lists no dev.ucp.shopping endpoint")
    sent = self.get_headers()
    sent.update(headers)
    return self.client.request(
      method, f"{self.ucp_base}/{path.lstrip('/')}", json=body, headers=sent
    )

  def sim(self, path: str, body: dict | None = None) -> dict[str, Any]:
    """Call a test-only hook, or skip if the server offers none."""
    self.require_trigger("simulation_hooks")
    headers = self.get_headers()
    headers["Simulation-Secret"] = (
      FLAGS.simulation_secret
      if (FLAGS.is_parsed())
      else flag_value("simulation_secret")
    )
    response = self.client.post(
      f"{self.base_url}/testing/{path.lstrip('/')}",
      json=body or {},
      headers=headers,
    )
    if response.status_code in (401, 403, 404):
      self.skip_environment(
        f"/testing/{path} answered {response.status_code}: configure "
        "--simulation_secret to match the server under test"
      )
    self.assert_response_status(response, 200)
    return response.json()

  # ------------------------------------------------------------ helpers

  def at(self, instant: str) -> None:
    """Set the business's clock."""
    self.sim("clock", {"set": instant})

  def advance(self, duration: str) -> None:
    """Move the business's clock forward by an ISO 8601 duration."""
    self.sim("clock", {"advance": duration})

  def scenario(self, **spec: Any) -> dict[str, Any]:
    """Provision a fresh service and slots for this test only."""
    return self.sim("scenario", spec)

  def hold(self, service_id: str, slot_id: str, spots: int = 1, **extra: Any):
    """Hold Slot (USP 4.3.2); returns the response."""
    body = {"slot_id": slot_id, "service_id": service_id, "spots": spots}
    body.update(extra)
    return self.usp("POST", "/availability/holds", body)

  def book(
    self,
    service_id: str,
    slot_id: str,
    hold_id: str | None = None,
    party_size: int = 1,
    buyer: dict | None = None,
    **headers: str,
  ):
    """Create Booking (USP 5.3.1); returns the response."""
    body: dict[str, Any] = {
      "service_id": service_id,
      "slot_id": slot_id,
      "buyer": buyer or self.BUYER,
      "party_size": party_size,
    }
    if hold_id:
      body["hold_id"] = hold_id
    return self.usp("POST", "/bookings", body, **headers)

  def booking(self, booking_id: str) -> dict[str, Any]:
    """Get Booking (USP 5.3.2); returns the booking object."""
    response = self.usp("GET", f"/bookings/{booking_id}")
    self.assert_response_status(response, 200)
    return response.json()["booking"]

  def assert_outcome(self, response, code: str) -> None:
    """Assert a business outcome: HTTP 200 with the code in messages[]."""
    self.assert_response_status(response, 200)
    self.assertIn(
      code,
      codes(response.json()),
      msg=f"expected business outcome {code!r}, got {response.text}",
    )

  def assert_success(self, response, key: str) -> dict[str, Any]:
    """Assert a response carries `key` and no error message; return it."""
    self.assert_response_status(response, [200, 201])
    body = response.json()
    self.assertEqual(codes(body), [], msg=f"unexpected errors: {response.text}")
    self.assertIn(key, body, msg=f"no {key!r} in {response.text}")
    return body[key]
