"""Run Wix's own USP member-name rule (tools/usp_check.py, §1.1) and the USP
hold state set against Neighborhood Registry's published booking-hold schema.
Static: reads NR's public schema file only; no request is sent to NR's hold
endpoint (it records intents against real providers)."""
import json, sys
sys.path.insert(0, "tools")
import usp_check as u
nr = json.load(open("../nr-live/ucp_local-services_schemas_booking-hold.json"))
defined = u.defined_member_names()
def names(node, out):
  if isinstance(node, dict):
    for k, v in node.get("properties", {}).items():
      out[k] = None; names(v, out)
  return out
inst = names(nr, {})
print("NR hold members:", sorted(inst))
print("restyle a USP-defined snake_case name:", u.restyled_member_names(inst, defined))
usp_hold = json.load(open("schemas/availability.json"))
def find(node, key):
  if isinstance(node, dict):
    if key in node: return node[key]
    for v in node.values():
      r = find(v, key)
      if r is not None: return r
  if isinstance(node, list):
    for v in node:
      r = find(v, key)
      if r is not None: return r
print("USP hold status enum:", next(n["enum"] for _p, n in u.walk(usp_hold) if isinstance(n, dict) and n.get("enum") == ["active", "expired", "released", "converted"]))
print("NR hold status enum: ", nr["properties"]["response"]["properties"]["hold"]["properties"]["status"]["enum"])
print("NR result enum:      ", nr["properties"]["response"]["properties"]["result"]["enum"])
