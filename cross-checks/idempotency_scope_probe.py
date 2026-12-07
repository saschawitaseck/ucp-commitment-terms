"""Probe how UCP's reference Business (ucp/reference, #1090, run locally on
loopback) scopes an Idempotency-Key, and what the same three requests would
get from a Business that follows draft-ietf-httpapi-idempotency-key-header-09
§2.2's default ("Unless the resource defines otherwise, two keys are
considered the same only if their values match exactly").

Local only: the reference runs on this machine; nothing is sent anywhere else.
"""
import json, sys, uuid, httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8320"
KEY = "6f1c2a8e-3b44-4d1e-9a51-0c7e2f9b1d10"
CART = {"line_items": [{"item": {"id": "var_poster_pack_digital"}, "quantity": 1}]}
CHECKOUT = {"line_items": [{"item": {"id": "var_workshop_lifetime"}, "quantity": 1}]}


def call(path, body, platform):
  r = httpx.post(BASE + path, json=body, headers={
    "UCP-Agent": f'profile="{BASE}/platform/{platform}.json"',
    "Idempotency-Key": KEY, "Request-Id": str(uuid.uuid4()),
    "Content-Type": "application/json"}, timeout=20)
  b = r.json()
  if r.status_code >= 400:
    return r.status_code, json.dumps(b)[:60]
  rid = b.get("id") or (b.get("error") or {}).get("code") or b.get("ucp", {}).get("status")
  return r.status_code, rid


steps = [
  ("platform core:     POST /carts            (key K, cart body)", "/carts", CART, "core"),
  ("platform core:     POST /checkout-sessions (same key K, other body)", "/checkout-sessions", CHECKOUT, "core"),
  ("platform discount: POST /carts            (same key K, same cart body)", "/carts", CART, "discount"),
]
# What a Business using the draft's default (exact key value, global) returns.
global_default = ["201 new", "409 Conflict (key seen with a different payload)",
                  "201 replay of core's cart (another platform's resource)"]
print(f"{'request':68} {'UCP reference (observed)':28} draft-09 default (global key)")
for (label, path, body, plat), g in zip(steps, global_default):
  st, rid = call(path, body, plat)
  print(f"{label:68} {str(st) + ' ' + str(rid):28} {g}")
