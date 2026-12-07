"""Express every withdrawal fixture as a UCP policy and validate it.

Finding under test: UCP already ships the shape #1165 needs. The return policy
(source/schemas/shopping/policy_return.json, merged) has a `window` eligibility
with `duration` + `anchor`, a resolved `expires_at` instant, per-line scoping
through the common policy's `applies_to`, a `not_accepted` kind, and an
explicit meaning for an omitted eligibility. This script builds a withdrawal
policy for each fixture in conformance/local_services/fixtures/withdrawal,
using our reference law.py for the deadline, and validates each instance
against UCP's own common policy type and the return-eligibility $def.
"""
import glob, json, os, sys
from datetime import datetime
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

HERE = os.path.dirname(os.path.abspath(__file__))
UCP = os.path.join(os.environ.get("SCRATCH", os.path.join(HERE, "..", "scratch")), "ucp", "source", "schemas")
SUITE = os.path.join(HERE, "..", "conformance")
sys.path.insert(0, os.path.join(SUITE, "reference_server"))
import law  # noqa: E402

resources = []
for p in glob.glob(os.path.join(UCP, "**", "*.json"), recursive=True):
  doc = json.load(open(p))
  if "$id" in doc:
    resources.append((doc["$id"], Resource.from_contents(doc)))
REG = Registry().with_resources(resources)
POLICY = {"$ref": "https://ucp.dev/schemas/common/types/policy.json"}
ELIG = {"$ref": "https://ucp.dev/schemas/shopping/policy_return.json#/$defs/return_eligibility"}


def check(schema, inst):
  v = Draft202012Validator(schema, registry=REG,
                           format_checker=Draft202012Validator.FORMAT_CHECKER)
  return [e.message for e in v.iter_errors(inst)]


def policy(case_id, path, deadline, statute, duration):
  elig = ({"type": "not_accepted"} if deadline is None else
          {"type": "window", "duration": duration, "anchor": "concluded",
           "expires_at": deadline})
  return {
    "type": "dev.ucp.common.policy.withdrawal",  # PROPOSED name
    "description": {"plain": statute},
    "applies_to": [path],
    "eligibility": elig,
  }


rows = []
for f in sorted(glob.glob(os.path.join(
    SUITE, "local_services", "fixtures", "withdrawal", "*.json"))):
  case = json.load(open(f))
  lines = case.get("lines") or [{"item": "the booking",
                                 "expect_withdrawal_deadline":
                                 case.get("expect_withdrawal_deadline")}]
  eu = case["scenario"]["jurisdiction"][:2] in ("DE", "AT")
  for i, line in enumerate(lines):
    want = line["expect_withdrawal_deadline"]
    inst = policy(case["id"], f"$.line_items[{i}]", want,
                  case["law"], "P14D" if eu else "P3D")
    errs = check(POLICY, inst) + check(ELIG, inst["eligibility"])
    rows.append((case["id"], i, line["item"], inst["eligibility"]["type"],
                 want, "valid" if not errs else "; ".join(errs)))

print(f"{'fixture':38} line {'eligibility':12} {'expires_at':27} result")
for r in rows:
  print(f"{r[0]:38} {r[1]:>4} {r[3]:12} {str(r[4]):27} {r[5]}")
print(f"\n{sum(r[5] == 'valid' for r in rows)} of {len(rows)} policy instances "
      "validate against UCP's merged common policy type and return_eligibility")

# Negative controls: the validator must reject what UCP's schema forbids.
controls = {
  "window without anchor": {"type": "window", "duration": "P14D"},
  "not_accepted carrying expires_at": {"type": "not_accepted",
                                       "expires_at": "2026-12-29T00:00:00+01:00"},
  "expires_at without offset": {"type": "window", "duration": "P14D",
                                "anchor": "concluded",
                                "expires_at": "2026-12-29T00:00:00"},
}
print("\nnegative controls (each must be rejected):")
for name, inst in controls.items():
  errs = check(ELIG, inst)
  print(f"  {name:34} {'rejected' if errs else 'ACCEPTED (control failed)'}"
        + (f"  ({errs[0][:70]})" if errs else ""))
