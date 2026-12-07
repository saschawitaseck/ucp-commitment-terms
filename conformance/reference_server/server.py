"""A tiny in-memory Local Services business for the booking conformance suite.

Not Carver's code and not production code: one process, one lock, a simulated
clock. It implements the USP REST binding (holds, bookings, waitlist), a UCP
checkout with the quote extension (PR #930) and a booking object (USP 7.4), and
the proposed extensions the suite exercises (provisional holds from #1198,
attendance from #1199 with the #1165 withdrawal fields).

Run:  FAULT=<name> uvicorn server:app --port 8182
`FAULT` switches on exactly one deliberate defect (see FAULTS) so the suite can
show which test catches it. Without it the server is meant to pass every test.
"""

from datetime import datetime, timedelta, timezone
import hashlib
import itertools
import json
import os
import re
import threading
import time
from zoneinfo import ZoneInfo

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

import law

FAULTS = {
  "double_hold": "accepts a second active hold on an appointment slot",
  "decrement_on_booking": "group capacity is consumed at booking, not at hold",
  "expired_hold_converts": "converts a hold after its expires_at",
  "hold_replay_duplicates": "a replayed hold_id creates a second booking",
  "idempotency_ignored": "ignores Idempotency-Key",
  "confirm_before_payment": "confirms the booking before the charge, and "
  "keeps it when the charge is declined",
  "idempotency_global_scope": "keys Idempotency-Key by value alone, so one "
  "platform's key replays another platform's booking",
  "race_check_then_write": "checks availability and writes the booking "
  "without holding a lock in between",
  "offer_on_competing_request": "offers a held date to the waitlist as soon "
  "as a competitor joins (a ranked second hold)",
  "accept_expired_quote": "accepts a quotation after expires_at",
  "clock_from_click": "starts the withdrawal clock at the buyer's late click",
  "utc_midnight_deadline": "states withdrawal deadlines at UTC midnight",
  "no_holiday_roll": "does not roll a deadline past weekends and holidays",
  "omit_null_deadline": "omits withdrawal_deadline when no right applies",
  "start_before_deadline": "starts work before the withdrawal deadline "
  "without an express request",
  "terms_not_frozen": "reads commitment terms live from current policy",
  "business_record_forfeits": "forfeits on the business's own no-show record",
  "early_finality": "finalizes a forfeit when the contest window closes, "
  "before the withdrawal deadline",
  "auth_lapses_before_finality": "backs a commitment with a card "
  "authorization that lapses before the forfeit can be final",
  "wallclock_dst": "generates and compares slots on local wall-clock labels",
}
FAULT = os.environ.get("FAULT", "")
if FAULT and FAULT not in FAULTS:
  raise SystemExit(f"unknown FAULT {FAULT!r}; known: {sorted(FAULTS)}")
SECRET = os.environ.get("SIMULATION_SECRET", "demo-only-not-a-secret")
USP_VERSION = "2026-08-20"
UCP_VERSION = "2026-08-25"
BUSINESS = "https://stub-business.example/.well-known/ucp"
AUTHORITY = "https://attendance-authority.example/.well-known/ucp"
PLATFORM = "https://stub-platform.example/.well-known/ucp"
OPERATOR = {"business": BUSINESS, "buyer": PLATFORM, "third_party": AUTHORITY}
# Mastercard final authorization: 7 calendar days (Transaction Processing
# Rules, 9 Jun 2026, s.2.5-2.8). The stub's only card authorization type.
AUTH_VALIDITY = timedelta(days=7)

app = FastAPI()
LOCK = threading.RLock()
_ids = itertools.count(1)
S: dict = {}


def reset() -> None:
  S.clear()
  S.update(
    now=datetime(2027, 1, 4, 9, 0, tzinfo=timezone.utc), services={},
    slots={}, holds={}, bookings={}, waitlist={}, quotes={}, checkouts={},
    idem={},
  )


reset()


def nid(prefix: str) -> str:
  return f"{prefix}_{next(_ids):05d}"


def now() -> datetime:
  return S["now"]


def iso(dt: datetime | None, tz: str | None = None) -> str | None:
  if dt is None:
    return None
  return dt.astimezone(ZoneInfo(tz) if tz else dt.tzinfo).isoformat()


_DUR = re.compile(r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$")


def dur(s: str) -> timedelta:
  m = _DUR.match(s)
  if not m:
    raise ValueError(s)
  d, h, mi, se = (int(x or 0) for x in m.groups())
  return timedelta(days=d, hours=h, minutes=mi, seconds=se)


def msg(code: str, content: str, *, type_: str = "error",
        severity: str = "recoverable") -> dict:
  return {"type": type_, "code": code, "content": content,
          "severity": severity}


def usp(body: dict, status: int = 200) -> JSONResponse:
  env = {"usp": {"version": USP_VERSION, "capabilities": {}}}
  env.update(body)
  return JSONResponse(env, status_code=status)


def problem(status: int, slug: str, title: str) -> JSONResponse:
  return JSONResponse(
    {"type": f"https://usp-protocol.dev/errors/{slug}", "title": title,
     "status": status},
    status_code=status, media_type="application/problem+json")


# ---------------------------------------------------------------- discovery

def profile(base: str) -> dict:
  def cap(version, spec, **extra):
    return [{"version": version, "spec": spec,
             "schema": spec.replace("specification", "schemas"), **extra}]
  return {"ucp": {
    "version": UCP_VERSION,
    "services": {
      "dev.ucp.shopping": [{
        "version": UCP_VERSION, "transport": "rest",
        "spec": "https://ucp.dev/latest/specification/overview/",
        "schema": "https://ucp.dev/latest/services/shopping/rest.openapi.json",
        "endpoint": f"{base}/ucp/v1"}],
      "dev.usp-protocol.services": [{
        "version": USP_VERSION, "transport": "rest",
        "spec": "https://usp-protocol.dev/specification",
        "schema": "https://usp-protocol.dev/schemas/openapi/usp-rest.json",
        "endpoint": f"{base}/usp/v1"}],
    },
    "capabilities": {
      "dev.ucp.shopping.checkout": cap(
        UCP_VERSION, "https://ucp.dev/latest/specification/shopping/checkout/"),
      "dev.ucp.common.quote": cap(
        "draft-930", "https://ucp.dev/draft/specification/common/extensions/"
        "quote", extends=["dev.ucp.shopping.checkout"]),
      "dev.usp-protocol.services.availability": cap(
        USP_VERSION, "https://usp-protocol.dev/specification#4-availability",
        holds=True),
      "dev.usp-protocol.services.bookings": cap(
        USP_VERSION,
        "https://usp-protocol.dev/specification#5-booking-lifecycle"),
      "dev.usp-protocol.services.waitlist": cap(
        USP_VERSION,
        "https://usp-protocol.dev/specification#111-waitlist-extension",
        extends="dev.usp-protocol.services.bookings"),
      "dev.usp-protocol.services.paid_bookings": cap(
        USP_VERSION, "https://usp-protocol.dev/specification#7-ucp-native-mode",
        extends="dev.ucp.shopping.checkout"),
      "com.meetcarver.provisional_hold": cap(
        "draft-1198", "https://github.com/Universal-Commerce-Protocol/ucp/"
        "discussions/1198", extends="dev.usp-protocol.services.availability"),
      "me.aappoint.attendance": cap(
        "draft-2026-11-27", "https://aappoint.me/ucp",
        extends="dev.usp-protocol.services.bookings"),
    },
  }}


@app.get("/.well-known/ucp")
def well_known(request: Request):
  return profile(str(request.base_url).rstrip("/"))


# ------------------------------------------------------------ idempotency

def idempotent(request: Request, body: dict, fn):
  """USP 9.1.1: same key and body -> stored result; other body -> 409."""
  key = request.headers.get("idempotency-key")
  if not key or FAULT == "idempotency_ignored":
    return fn()
  # Scoped to the calling platform and the operation, as UCP's reference
  # Business does (ucp/reference/business/app.py, #1090) and as draft-ietf-
  # httpapi-idempotency-key-header-09 section 5 recommends.
  agent = request.headers.get("usp-agent") or request.headers.get(
    "ucp-agent", "")
  scope = (request.url.path, key) if FAULT == "idempotency_global_scope" \
    else (agent, request.url.path, key)
  # UCP signatures.md, Idempotency Key Requirements: compare the SHA-256 of
  # the raw body bytes, not a re-serialization of the parsed JSON.
  raw = getattr(request.state, "raw", None)
  digest = hashlib.sha256(
    raw if raw is not None else json.dumps(body, sort_keys=True).encode()
  ).hexdigest()
  stored = S["idem"].get(scope)
  if stored:
    if stored[0] != digest:
      return problem(409, "idempotency-conflict", "Conflict")
    return JSONResponse(stored[2], status_code=stored[1])
  resp = fn()
  S["idem"][scope] = (digest, resp.status_code, json.loads(resp.body))
  return resp


async def read_json(request: Request) -> dict:
  raw = await request.body()
  request.state.raw = raw
  return json.loads(raw) if raw else {}


# ---------------------------------------------------------- slot accounting

def slot_range(slot):
  return slot["start"], slot["end"]


def overlaps(a, b) -> bool:
  if FAULT == "wallclock_dst":
    # compares local labels, so a repeated or skipped hour is misread
    a0, a1 = (x.replace(tzinfo=None) for x in slot_range(a))
    b0, b1 = (x.replace(tzinfo=None) for x in slot_range(b))
    return a0 < b1 and b0 < a1
  return a["start"] < b["end"] and b["start"] < a["end"]


def live_holds(slot_id):
  return [h for h in S["holds"].values()
          if h["slot_id"] == slot_id and h["status"] == "active"]


def live_bookings(slot_id):
  return [b for b in S["bookings"].values()
          if b["slot_id"] == slot_id and b["status"] in ("confirmed", "pending")]


def remaining(slot) -> int:
  svc = S["services"][slot["service_id"]]
  if svc["type"] == "group":
    held = 0 if FAULT == "decrement_on_booking" else sum(
      h["spots"] for h in live_holds(slot["id"]))
    booked = sum(b["party_size"] for b in live_bookings(slot["id"]))
    return slot["capacity"] - held - booked
  # single-unit: any hold or booking on an overlapping slot of the resource
  for other in S["slots"].values():
    if other["resource"] != slot["resource"]:
      continue
    if other["id"] != slot["id"] and not overlaps(other, slot):
      continue
    if live_bookings(other["id"]) or live_holds(other["id"]):
      return 0
  return 1


def slot_view(slot) -> dict:
  svc = S["services"][slot["service_id"]]
  rem = remaining(slot)
  view = {
    "id": slot["id"], "service_id": slot["service_id"],
    "start": iso(slot["start"], svc["tz"]),
    "end": iso(slot["end"], svc["tz"]),
    "duration": f"PT{svc['duration_min']}M",
    "state": "available" if rem > 0 else (
      "waitlist" if svc.get("waitlist") else "limited"),
    "resources": [{"id": slot["resource"], "type": "staff", "name": "Staff"}],
  }
  if FAULT == "wallclock_dst" and "label" in slot:
    view["start"], view["end"] = slot["label"]
  if svc["type"] == "group":
    view["capacity"] = {
      "total": slot["capacity"], "remaining": max(rem, 0),
      "held": sum(h["spots"] for h in live_holds(slot["id"]))}
  return view


# ------------------------------------------------------- the clock's effects

def tick() -> None:
  """Apply everything the clock has made true: hold expiry, waitlist offers."""
  t = now()
  for h in S["holds"].values():
    if h["status"] == "active" and t >= h["expires_at"]:
      h["status"] = "expired"
  for e in S["waitlist"].values():
    if e["status"] == "offered" and t >= e["offer_expires_at"]:
      e["status"] = "expired"
  for slot in S["slots"].values():
    entries = sorted(
      (e for e in S["waitlist"].values() if e["slot_id"] == slot["id"]),
      key=lambda e: e["created_seq"])
    if any(e["status"] == "offered" for e in entries):
      continue
    waiting = [e for e in entries if e["status"] == "waiting"]
    if not waiting:
      continue
    if FAULT == "offer_on_competing_request":
      may_offer = not any(
        h["status"] == "converted" for h in S["holds"].values()
        if h["slot_id"] == slot["id"]) and not live_bookings(slot["id"])
    else:
      # Sound guard: only once no hold on the date can still convert.
      may_offer = remaining(slot) > 0
    if may_offer:
      e = waiting[0]
      e["status"] = "offered"
      e["offer_expires_at"] = t + timedelta(hours=24)
  for b in S["bookings"].values():
    settle(b)


# -------------------------------------------------------- commitment terms

def terms_for(svc: dict, *, concluded: datetime | None, starts: datetime,
              immediate: bool) -> dict:
  """Freeze the commitment terms a booking converts under."""
  pol = svc["policy"]
  deadline = None
  if concluded is not None:
    deadline = deadline_for(svc, concluded)
  timing = {
    "starts_at": iso(starts, svc["tz"]),
    "arrival_window": pol["arrival_window"],
    "contest_window": pol["contest_window"],
  }
  terms = {
    "commitment": dict(pol["commitment"]),
    "on_arrived": pol["on_arrived"],
    "on_no_show": {"forfeit": dict(pol["forfeit"]), "recipient": BUSINESS},
    "authority": AUTHORITY,
    "arriving_party": pol["arriving_party"],
    "immediate_start_requested": immediate,
    "concluded_at": iso(concluded, svc["buyer_tz"]),
  }
  if deadline is not None or FAULT != "omit_null_deadline":
    terms["withdrawal_deadline"] = iso(deadline)
  f = finality_instant(timing, deadline)
  auth_until = concluded + AUTH_VALIDITY if concluded else None
  if FAULT == "auth_lapses_before_finality" or (
      auth_until and auth_until >= f):
    terms["form"] = "authorization_hold"
    terms["capturable_until"] = iso(auth_until, svc["buyer_tz"])
  else:
    # An authorization would lapse before F: capture the deposit instead.
    terms["form"] = "prepaid_balance"
  return {"commitment_terms": terms, "timing": timing,
          "declared_sources": [
            {"type": s["type"], "operator": s.get("operator", OPERATOR[s["party"]]),
             "party": s["party"]} for s in pol["declared_sources"]]}


def deadline_for(svc: dict, concluded: datetime) -> datetime | None:
  tz = "UTC" if FAULT == "utc_midnight_deadline" else svc["buyer_tz"]
  if FAULT == "no_holiday_roll" and svc["jurisdiction"][:2] in ("DE", "AT") \
      and not svc.get("exemption") and svc["sale_context"] != "on_premises":
    d = concluded.astimezone(ZoneInfo(tz)).date() + timedelta(days=15)
    return datetime.combine(d, datetime.min.time(), ZoneInfo(tz))
  return law.withdrawal_deadline(
    jurisdiction=svc["jurisdiction"], sale_context=svc["sale_context"],
    exemption=svc.get("exemption"), concluded=concluded, buyer_tz=tz)


def finality_instant(timing: dict, deadline: datetime | None) -> datetime:
  f = (datetime.fromisoformat(timing["starts_at"])
       + dur(timing["arrival_window"]["closes_after"])
       + dur(timing["contest_window"]))
  return max(f, deadline) if deadline else f


def attendance_view(b: dict) -> dict | None:
  if "attendance" not in b:
    return None
  a = b["attendance"]
  if FAULT == "terms_not_frozen":
    svc = S["services"][b["service_id"]]
    a = dict(a)
    ct = dict(a["commitment_terms"])
    ct["on_no_show"] = {"forfeit": dict(svc["policy"]["forfeit"]),
                        "recipient": BUSINESS}
    ct["commitment"] = dict(svc["policy"]["commitment"])
    a["commitment_terms"] = ct
  out = {k: v for k, v in a.items() if not k.startswith("_")}
  return out


def settle(b: dict) -> None:
  """Settlement for one booking, fixed precedence (see #1198 reply).

  1. withdrawal before withdrawal_deadline -> release
  2. business travels and arrived after the window -> release
  3. an arrival attestation -> on_arrived
  4. no attestation: forfeit only if a declared source outside the payee
     could have attested, and never final before F.
  """
  a = b.get("attendance")
  if not a:
    return
  t = now()
  ct, timing = a["commitment_terms"], a["timing"]
  deadline = ct.get("withdrawal_deadline")
  deadline = datetime.fromisoformat(deadline) if deadline else None
  starts = datetime.fromisoformat(timing["starts_at"])
  closes = starts + dur(timing["arrival_window"]["closes_after"])
  if a["_withdrawn_at"] and deadline and a["_withdrawn_at"] < deadline:
    a["state"] = "final"
    a["outcome"] = {"type": "commitment.release",
                    "reason": "withdrawal before withdrawal_deadline"}
    emit(b, "commitment.release", "arrived")
    return
  if a.get("outcome_event"):
    return
  if t < closes:
    return
  late = a["_provider_arrived_at"]
  if ct["arriving_party"] == "business" and (late is None or late > closes):
    a["state"] = "final"
    a["outcome"] = {"type": "commitment.release",
                    "reason": "provider did not arrive within the window"}
    emit(b, "commitment.release", "arrived")
    return
  if a["_attestations"]:
    a["state"] = "arrived"
    a["outcome"] = {"type": "commitment.release" if ct["on_arrived"] ==
                    "release" else "commitment.apply_to_bill"}
    emit(b, "commitment.release", "arrived")
    return
  payee = "business"
  outside = [s for s in a["declared_sources"] if s["party"] != payee]
  if not outside and not (FAULT == "business_record_forfeits"
                          and a["_business_no_show"]):
    a["state"] = "final"
    a["outcome"] = {"type": "commitment.release",
                    "reason": "no declared source outside the payee could "
                    "have attested arrival"}
    emit(b, "commitment.release", "no_show")
    return
  contest_closes = closes + dur(timing["contest_window"])
  f = finality_instant(timing, deadline)
  final_at = contest_closes if FAULT == "early_finality" else max(
    f, contest_closes)
  a["state"] = "no_show"
  a["determination"] = {
    "booking_id": b["id"], "state": "no_show", "basis": "window_closed",
    "determined_at": iso(closes), "authority": AUTHORITY,
    "contest_closes_at": iso(contest_closes), "absence_only": not outside,
    "signature": "stub"}
  a["outcome"] = {"type": "commitment.forfeit",
                  "amount": ct["on_no_show"]["forfeit"],
                  "final_not_before": iso(max(f, contest_closes))}
  if t >= final_at:
    a["state"] = "final"
    emit(b, "commitment.forfeit", "no_show")


def emit(b: dict, type_: str, final_state: str) -> None:
  a = b["attendance"]
  if a.get("outcome_event"):
    return
  a["outcome_event"] = {"booking_id": b["id"], "type": type_,
                        "final_state": final_state, "emitted_at": iso(now()),
                        "authority": AUTHORITY, "signature": "stub"}
  a["events"].append(a["outcome_event"])


# ------------------------------------------------------------- USP: holds

@app.post("/usp/v1/availability/query")
async def query(request: Request):
  body = await read_json(request)
  with LOCK:
    tick()
    slots = [slot_view(s) for s in S["slots"].values()
             if s["service_id"] == body.get("service_id")]
    slots.sort(key=lambda v: v["start"])
    return usp({"slots": slots})


@app.post("/usp/v1/availability/holds")
async def create_hold(request: Request):
  body = await read_json(request)
  with LOCK:
    return idempotent(request, body, lambda: _create_hold(body))


def _create_hold(body):
  tick()
  slot = S["slots"].get(body.get("slot_id"))
  if not slot or slot["service_id"] != body.get("service_id"):
    return usp({"messages": [msg("validation_error", "Unknown slot.")]})
  svc = S["services"][slot["service_id"]]
  spots = int(body.get("spots", 1))
  kind = body.get("kind", "standard")
  if kind == "provisional" and not svc.get("provisional"):
    return usp({"messages": [msg(
      "validation_error", "This service offers no provisional holds.")]})
  rem = remaining(slot)
  if svc["type"] != "group" and FAULT == "double_hold" and not live_bookings(
      slot["id"]):
    rem = 1
  if spots > rem:
    out = [msg("slot_unavailable", "The requested slot is no longer "
               "available.")]
    for h in live_holds(slot["id"]):
      if h["kind"] == "provisional":
        h["competing_requests"] += 1
        out.append(msg("provisional_hold_in_effect", "The date is held "
                       "provisionally; the holder has been notified. Join "
                       "the waitlist to be offered the date if it frees.",
                       type_="info"))
    return usp({"messages": out})
  ttl = dur(svc["provisional_ttl"]) if kind == "provisional" else timedelta(
    minutes=10)
  hold = {"id": nid("hold"), "slot_id": slot["id"],
          "service_id": svc["id"], "spots": spots,
          "expires_at": now() + ttl, "status": "active", "kind": kind,
          "competing_requests": 0}
  if svc.get("policy"):
    hold["terms"] = terms_for(svc, concluded=None, starts=slot["start"],
                              immediate=False)
  S["holds"][hold["id"]] = hold
  return usp({"hold": hold_view(hold)})


def hold_view(h):
  svc = S["services"][h["service_id"]]
  v = {"id": h["id"], "slot_id": h["slot_id"], "service_id": h["service_id"],
       "spots": h["spots"], "expires_at": iso(h["expires_at"], svc["tz"]),
       "status": h["status"]}
  if h["kind"] == "provisional":
    v.update(kind="provisional",
             convert_requires=["commitment", "signed_contract"],
             on_competing_request={"notify_holder": True,
                                   "decide_within": "P2D"})
  if "terms" in h:
    v["terms"] = {"commitment_terms": h["terms"]["commitment_terms"],
                  "timing": h["terms"]["timing"]}
  return v


@app.delete("/usp/v1/availability/holds/{hold_id}")
def release_hold(hold_id: str):
  with LOCK:
    tick()
    h = S["holds"].get(hold_id)
    if not h:
      return problem(404, "hold-not-found", "Not Found")
    if h["status"] == "active":
      h["status"] = "released"
    tick()
    return usp({"hold": hold_view(h)})


# ----------------------------------------------------------- USP: bookings

@app.post("/usp/v1/bookings")
async def create_booking(request: Request):
  body = await read_json(request)
  if FAULT == "race_check_then_write" and not body.get("hold_id"):
    # Handlers run concurrently in the thread pool, with no lock held.
    return await run_in_threadpool(
      idempotent, request, body, lambda: _create_booking(body))
  with LOCK:
    return idempotent(request, body, lambda: _create_booking(body))


def _create_booking(body, *, concluded=None, immediate=False):
  tick()
  slot = S["slots"].get(body.get("slot_id"))
  if not slot or slot["service_id"] != body.get("service_id"):
    return usp({"messages": [msg("validation_error", "Unknown slot.")]})
  svc = S["services"][slot["service_id"]]
  party = int(body.get("party_size", 1))
  hold = None
  if body.get("hold_id"):
    hold = S["holds"].get(body["hold_id"])
    if hold is None or hold["slot_id"] != slot["id"]:
      return usp({"messages": [msg("validation_error", "Unknown hold_id.")]})
    if hold["status"] == "converted":
      prior = S["bookings"][hold["booking_id"]]
      if prior.get("_request") != _request_digest(body):
        # USP availability.md: the replay that returns the existing booking
        # is "replayed with the same request". A different request on a
        # converted hold (another buyer) must not be shown that booking.
        return usp({"messages": [msg("hold_converted",
                                     "This hold was already used.")]})
      if FAULT != "hold_replay_duplicates":
        return usp({"booking": booking_view(prior)})
    elif hold["status"] in ("expired", "released") and not (
        FAULT == "expired_hold_converts" and hold["status"] == "expired"):
      code = "hold_expired" if remaining(slot) >= party else "slot_unavailable"
      return usp({"messages": [msg(code, f"The hold is {hold['status']}.")]})
    if party > hold["spots"]:
      return usp({"messages": [msg(
        "capacity_exceeded", "party_size exceeds the hold's spots.")]})
  else:
    if remaining(slot) < party:
      return usp({"messages": [msg("slot_unavailable",
                                   "The slot is no longer available.")]})
    if FAULT == "race_check_then_write":
      time.sleep(0.05)  # the window between check and write
  return usp({"booking": booking_view(new_booking(
    svc, slot, body, party, hold, concluded=concluded or now(),
    immediate=immediate or bool(body.get("immediate_start_requested"))))},
    201)


def _request_digest(body):
  return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def new_booking(svc, slot, body, party, hold, *, concluded, immediate):
  b = {"id": nid("bkg"), "service_id": svc["id"], "slot_id": slot["id"],
       "status": "confirmed", "party_size": party,
       "buyer": body.get("buyer", {}), "created_at": now(),
       "hold_id": hold["id"] if hold else None,
       "_request": _request_digest(body)}
  if svc.get("policy"):
    frozen = terms_for(svc, concluded=concluded, starts=slot["start"],
                       immediate=immediate)
    if hold and "terms" in hold:
      # Money terms are the ones the buyer saw on the hold.
      for k in ("commitment", "on_no_show", "on_arrived"):
        frozen["commitment_terms"][k] = hold["terms"]["commitment_terms"][k]
    b["attendance"] = {"state": "expected", **frozen, "events": [],
                       "_attestations": [], "_withdrawn_at": None,
                       "_provider_arrived_at": None,
                       "_business_no_show": False}
  if hold:
    hold["status"] = "converted"
    hold["booking_id"] = b["id"]
  S["bookings"][b["id"]] = b
  return b


def booking_view(b):
  svc = S["services"][b["service_id"]]
  slot = S["slots"][b["slot_id"]]
  v = {"id": b["id"], "service_id": b["service_id"], "slot_id": b["slot_id"],
       "status": b["status"], "party_size": b["party_size"],
       "start": iso(slot["start"], svc["tz"]),
       "end": iso(slot["end"], svc["tz"]), "buyer": b["buyer"]}
  if b.get("hold_id"):
    v["hold_id"] = b["hold_id"]
  att = attendance_view(b)
  if att is not None:
    v["attendance"] = att
  return v


@app.get("/usp/v1/bookings/{booking_id}")
def get_booking(booking_id: str):
  with LOCK:
    tick()
    b = S["bookings"].get(booking_id)
    if not b:
      return problem(404, "booking-not-found", "Not Found")
    return usp({"booking": booking_view(b)})


@app.post("/usp/v1/bookings/{booking_id}/cancel")
async def cancel_booking(booking_id: str, request: Request):
  body = await read_json(request)
  with LOCK:
    tick()
    b = S["bookings"].get(booking_id)
    if not b:
      return problem(404, "booking-not-found", "Not Found")
    if b["status"] in ("confirmed", "pending"):
      b["status"] = "canceled"
      if b.get("attendance") and body.get("reason") == "withdrawal":
        b["attendance"]["_withdrawn_at"] = now()
    tick()
    return usp({"booking": booking_view(b)})


# ----------------------------------------------------------- USP: waitlist

@app.post("/usp/v1/waitlist")
async def join_waitlist(request: Request):
  body = await read_json(request)
  with LOCK:
    tick()
    slot = S["slots"].get(body.get("slot_id"))
    if not slot:
      return usp({"messages": [msg("validation_error", "Unknown slot.")]})
    ahead = [e for e in S["waitlist"].values() if e["slot_id"] == slot["id"]
             and e["status"] in ("waiting", "offered")]
    e = {"id": nid("wl"), "service_id": slot["service_id"],
         "slot_id": slot["id"], "buyer": body.get("buyer", {}),
         "status": "waiting", "created_at": now(),
         "created_seq": next(_ids), "position": len(ahead) + 1}
    S["waitlist"][e["id"]] = e
    tick()
    return usp({"entry": entry_view(e)}, 201)


def entry_view(e):
  pos = 1 + sum(1 for o in S["waitlist"].values() if o["slot_id"] ==
                e["slot_id"] and o["status"] in ("waiting", "offered")
                and o["created_seq"] < e["created_seq"])
  v = {"id": e["id"], "service_id": e["service_id"], "buyer": e["buyer"],
       "status": e["status"], "position": pos,
       "created_at": iso(e["created_at"])}
  if e["status"] == "offered":
    slot = S["slots"][e["slot_id"]]
    v["offered_slot"] = {"slot_id": slot["id"], "start": iso(slot["start"]),
                         "end": iso(slot["end"])}
    v["offer_expires_at"] = iso(e["offer_expires_at"])
  return v


@app.get("/usp/v1/waitlist/{entry_id}")
def get_entry(entry_id: str):
  with LOCK:
    tick()
    e = S["waitlist"].get(entry_id)
    if not e:
      return problem(404, "entry-not-found", "Not Found")
    return usp({"entry": entry_view(e)})


@app.post("/usp/v1/waitlist/{entry_id}/accept")
def accept_offer(entry_id: str):
  with LOCK:
    tick()
    e = S["waitlist"].get(entry_id)
    if not e:
      return problem(404, "entry-not-found", "Not Found")
    if e["status"] != "offered":
      return usp({"entry": entry_view(e), "messages": [msg(
        "offer_expired", "There is no open offer on this entry.")]})
    slot = S["slots"][e["slot_id"]]
    svc = S["services"][slot["service_id"]]
    if FAULT != "offer_on_competing_request" and remaining(slot) < 1:
      return usp({"entry": entry_view(e), "messages": [msg(
        "offer_already_accepted", "The slot is no longer available.")]})
    e["status"] = "accepted"
    b = new_booking(svc, slot, {"buyer": e["buyer"]}, 1, None,
                    concluded=now(), immediate=False)
    return usp({"entry": entry_view(e), "booking": booking_view(b)})


@app.post("/usp/v1/waitlist/{entry_id}/decline")
def decline_offer(entry_id: str):
  with LOCK:
    tick()
    e = S["waitlist"].get(entry_id)
    if not e:
      return problem(404, "entry-not-found", "Not Found")
    if e["status"] == "offered":
      e["status"] = "declined"
    tick()
    return usp({"entry": entry_view(e)})


# ------------------------------------------- UCP checkout + quote + booking

def quote_view(q, c):
  v = {"id": q["id"], "subtotal": q["subtotal"],
       "expires_at": iso(q["expires_at"], q["tz"])}
  v["status"] = c["quote_status"]
  if c.get("accepted_id"):
    v["accepted_id"] = c["accepted_id"]
  return v


def evaluate_checkout(c):
  """Recompute derived state: quote status, totals, readiness."""
  tick()
  c["messages"] = []
  svc = S["services"][c["service_id"]]
  slot = S["slots"][c["slot_id"]]
  listed = svc["price"] * c["quantity"]
  totals = [{"type": "subtotal", "amount": listed}]
  q = S["quotes"].get(c.get("accepted_id") or "")
  c["quote_status"] = None
  c["concluded_at"] = None
  if c.get("accepted_id"):
    if q is None or q["buyer_email"] != c["buyer"].get("email"):
      c["messages"].append(msg("quote_changed", "accepted_id does not "
                               "resolve.", type_="warning"))
    elif q.get("reconfirmed_at"):
      c["quote_status"] = "accepted"
      c["concluded_at"] = (c["accepted_at"] if FAULT == "clock_from_click"
                           else q["reconfirmed_at"])
    elif c["accepted_at"] <= q["expires_at"] or FAULT == "accept_expired_quote":
      c["quote_status"] = "accepted"
      c["concluded_at"] = c["accepted_at"]
    else:
      # #930: an expired quotation does not resolve. #1165 0.3: the late
      # click is a new offer the business may reconfirm.
      c["quote_status"] = "accepted_pending_reconfirmation"
      c["messages"].append(msg("quote_changed", "The quotation expired "
                               "before acceptance; the business has been "
                               "asked to reconfirm.", type_="warning"))
    if c["quote_status"] == "accepted":
      totals.append({"type": "quote", "amount": q["subtotal"] - listed,
                     "display_text": "Agreed quotation"})
  total = listed + sum(t["amount"] for t in totals if t["type"] == "quote")
  totals.append({"type": "total", "amount": total})
  c["totals"] = totals
  ready = c["quote_status"] in (None, "accepted") and not c["messages"]
  if ready and c["quote_status"] == "accepted" and svc.get("policy"):
    deadline = deadline_for(svc, c["concluded_at"])
    if (deadline and slot["start"] < deadline and not c["immediate"]
        and FAULT != "start_before_deadline"):
      c["messages"].append(msg(
        "immediate_start_required", "The job starts before the withdrawal "
        "deadline; the buyer must expressly request an early start.",
        severity="requires_buyer_input"))
      ready = False
  if c["status"] != "completed":
    c["status"] = "ready_for_complete" if ready else "incomplete"


def checkout_view(c):
  v = {"ucp": {"version": UCP_VERSION, "capabilities": {}},
       "id": c["id"], "status": c["status"], "currency": c["currency"],
       "buyer": c["buyer"],
       "line_items": [{"id": "li_1", "item": {"id": c["service_id"]},
                       "quantity": c["quantity"]}],
       "totals": c["totals"], "messages": c["messages"],
       "booking": {"service_id": c["service_id"],
                   "slot": {"id": c["slot_id"]},
                   "immediate_start_requested": c["immediate"]}}
  q = S["quotes"].get(c.get("accepted_id") or "")
  if q and c["quote_status"]:
    v["quote"] = quote_view(q, c)
  if c.get("booking_id"):
    v["booking"] = booking_view(S["bookings"][c["booking_id"]])
  if c.get("order_id"):
    v["order"] = {"id": c["order_id"]}
  return v


def apply_checkout_input(c, body):
  bk = body.get("booking") or {}
  if bk:
    c["service_id"] = bk.get("service_id", c.get("service_id"))
    c["slot_id"] = (bk.get("slot") or {}).get("id", c.get("slot_id"))
    c["immediate"] = bool(bk.get("immediate_start_requested",
                                 c.get("immediate", False)))
  if body.get("buyer"):
    c["buyer"] = body["buyer"]
  acc = (body.get("quote") or {}).get("accepted_id")
  if acc and acc != c.get("accepted_id"):
    c["accepted_id"] = acc
    c["accepted_at"] = now()


@app.post("/ucp/v1/checkout-sessions")
async def create_checkout(request: Request):
  body = await read_json(request)
  with LOCK:
    def run():
      c = {"id": nid("chk"), "status": "incomplete",
           "currency": body.get("currency", "EUR"), "buyer": {},
           "quantity": 1, "immediate": False}
      apply_checkout_input(c, body)
      if c.get("slot_id") not in S["slots"]:
        return JSONResponse({"messages": [msg("validation_error",
                             "booking.slot.id is unknown")]}, 200)
      S["checkouts"][c["id"]] = c
      evaluate_checkout(c)
      return JSONResponse(checkout_view(c), 201)
    return idempotent(request, body, run)


@app.get("/ucp/v1/checkout-sessions/{cid}")
def get_checkout(cid: str):
  with LOCK:
    c = S["checkouts"].get(cid)
    if not c:
      return problem(404, "checkout-not-found", "Not Found")
    if c["status"] != "completed":
      evaluate_checkout(c)
    return JSONResponse(checkout_view(c))


@app.put("/ucp/v1/checkout-sessions/{cid}")
async def update_checkout(cid: str, request: Request):
  body = await read_json(request)
  with LOCK:
    c = S["checkouts"].get(cid)
    if not c:
      return problem(404, "checkout-not-found", "Not Found")
    apply_checkout_input(c, body)
    evaluate_checkout(c)
    return JSONResponse(checkout_view(c))


@app.post("/ucp/v1/checkout-sessions/{cid}/complete")
async def complete_checkout(cid: str, request: Request):
  body = await read_json(request)
  with LOCK:
    def run():
      c = S["checkouts"].get(cid)
      if not c:
        return problem(404, "checkout-not-found", "Not Found")
      if c["status"] == "completed":
        return JSONResponse(checkout_view(c))
      evaluate_checkout(c)
      if c["status"] != "ready_for_complete":
        return JSONResponse(checkout_view(c))
      svc = S["services"][c["service_id"]]
      slot = S["slots"][c["slot_id"]]
      if remaining(slot) < 1:
        c["messages"] = [msg("slot_unavailable", "The slot is taken.")]
        return JSONResponse(checkout_view(c))
      declined = payment_declined(body)
      if FAULT == "confirm_before_payment" or not declined:
        b = new_booking(svc, slot, {"buyer": c["buyer"]}, 1, None,
                        concluded=c["concluded_at"] or now(),
                        immediate=c["immediate"])
        c["booking_id"] = b["id"]
      if declined:
        # UCP checkout Standard Errors: payment_failed, recoverable. The
        # checkout stays open for another instrument; no booking exists.
        c["messages"] = [msg("payment_failed", "The payment credential was "
                             "declined.", severity="recoverable")]
        return JSONResponse(checkout_view(c))
      c.update(status="completed", order_id=nid("ord"))
      return JSONResponse(checkout_view(c))
    return idempotent(request, body, run)


def payment_declined(body: dict) -> bool:
  """Test credentials: a token containing `decline` is declined."""
  pay = body.get("payment") or {}
  for ins in pay.get("instruments") or []:
    token = ((ins.get("credential") or {}).get("token") or "")
    if "decline" in token:
      return True
  return False


# ------------------------------------------------ simulation (test-only)

def guard(request: Request):
  if request.headers.get("simulation-secret") != SECRET:
    return problem(403, "forbidden", "Forbidden")
  return None


@app.post("/testing/clock")
async def clock(request: Request):
  if (denied := guard(request)):
    return denied
  body = await read_json(request)
  with LOCK:
    if "set" in body:
      S["now"] = datetime.fromisoformat(body["set"])
    if "advance" in body:
      S["now"] = S["now"] + dur(body["advance"])
    tick()
    return {"now": iso(now())}


DEFAULT_POLICY = {
  "commitment": {"amount": 15000, "currency": "USD"},
  "forfeit": {"amount": 15000, "currency": "USD"},
  "on_arrived": "apply_to_bill",
  "arrival_window": {"opens_before": "PT30M", "closes_after": "PT2H"},
  "contest_window": "P2D",
  "arriving_party": "business",
  "declared_sources": [{"type": "business_staff", "party": "business",
                        "operator": BUSINESS}],
}


@app.post("/testing/scenario")
async def scenario(request: Request):
  """Provision a fresh service and its slots for one test."""
  if (denied := guard(request)):
    return denied
  body = await read_json(request)
  with LOCK:
    kind = body["kind"]
    tz = body.get("tz", "UTC")
    svc = {"id": nid("svc"), "type": "group" if kind == "group" else
           "appointment", "tz": tz, "buyer_tz": body.get("buyer_tz", tz),
           "duration_min": int(body.get("duration_min", 60)),
           "price": int(body.get("price", 10000)),
           "jurisdiction": body.get("jurisdiction", "US"),
           "sale_context": body.get("sale_context", "on_premises"),
           "exemption": body.get("exemption"),
           "provisional": kind == "venue_date",
           "provisional_ttl": body.get("provisional_ttl", "P7D"),
           "waitlist": True}
    if "policy" in body:
      pol = json.loads(json.dumps(DEFAULT_POLICY))
      pol.update(body["policy"] or {})
      svc["policy"] = pol
    S["services"][svc["id"]] = svc
    resource = nid("res")
    starts = [datetime.fromisoformat(s) for s in body.get("starts", [])]
    out = []
    if kind == "dst_day":
      out = dst_slots(svc, resource, body)
    else:
      for st in starts or [now() + timedelta(days=30)]:
        slot = {"id": nid("slot"), "service_id": svc["id"], "start": st,
                "end": st + timedelta(minutes=svc["duration_min"]),
                "resource": resource if kind != "group" else nid("res"),
                "capacity": int(body.get("capacity", 1))}
        S["slots"][slot["id"]] = slot
        out.append(slot["id"])
    res = {"service_id": svc["id"], "slot_ids": out}
    if "quote" in body:
      q = body["quote"]
      quote = {"id": nid("quo"), "service_id": svc["id"],
               "subtotal": int(q["subtotal"]), "tz": svc["buyer_tz"],
               "expires_at": datetime.fromisoformat(q["expires_at"]),
               "buyer_email": q["buyer_email"]}
      S["quotes"][quote["id"]] = quote
      res["quote_id"] = quote["id"]
    return res


def dst_slots(svc, resource, body):
  """Every start on a 30-minute grid across the local night, as instants."""
  tz = ZoneInfo(svc["tz"])
  day = datetime.fromisoformat(body["date"]).date()
  first = datetime(day.year, day.month, day.day, 0, 0, tzinfo=tz)
  last = datetime(day.year, day.month, day.day, 6, 0, tzinfo=tz)
  length = timedelta(minutes=svc["duration_min"])
  ids = []
  if FAULT == "wallclock_dst":
    naive = first.replace(tzinfo=None)
    while naive <= last.replace(tzinfo=None):
      st = naive.replace(tzinfo=tz)
      en = (naive + length).replace(tzinfo=tz)
      label = (naive.isoformat() + st.strftime("%z")[:3] + ":" +
               st.strftime("%z")[3:],
               (naive + length).isoformat() + st.strftime("%z")[:3] + ":" +
               st.strftime("%z")[3:])
      slot = {"id": nid("slot"), "service_id": svc["id"], "start": st,
              "end": en, "resource": resource, "capacity": 1, "label": label}
      S["slots"][slot["id"]] = slot
      ids.append(slot["id"])
      naive += timedelta(minutes=30)
    return ids
  t = first.astimezone(timezone.utc)
  while t <= last.astimezone(timezone.utc):
    slot = {"id": nid("slot"), "service_id": svc["id"], "start": t,
            "end": t + length, "resource": resource, "capacity": 1}
    S["slots"][slot["id"]] = slot
    ids.append(slot["id"])
    t += timedelta(minutes=30)
  return ids


@app.post("/testing/quotes/{quote_id}/reconfirm")
def reconfirm(quote_id: str, request: Request):
  if (denied := guard(request)):
    return denied
  with LOCK:
    q = S["quotes"][quote_id]
    q["reconfirmed_at"] = now()
    return {"quote_id": quote_id, "reconfirmed_at": iso(now())}


@app.post("/testing/policy")
async def change_policy(request: Request):
  if (denied := guard(request)):
    return denied
  body = await read_json(request)
  with LOCK:
    S["services"][body["service_id"]]["policy"].update(body["policy"])
    return {"ok": True}


@app.post("/testing/attendance")
async def attendance_event(request: Request):
  """Record what a source observed: an arrival attestation, the business's
  own no-show record, or the provider reaching the buyer's address."""
  if (denied := guard(request)):
    return denied
  body = await read_json(request)
  with LOCK:
    b = S["bookings"][body["booking_id"]]
    a = b["attendance"]
    at = datetime.fromisoformat(body["at"]) if "at" in body else now()
    ev = body["event"]
    if ev == "attest_arrival":
      a["_attestations"].append({"source_type": body["source_type"],
                                 "party": body["party"], "at": at})
    elif ev == "business_no_show":
      a["_business_no_show"] = True
    elif ev == "provider_arrived":
      a["_provider_arrived_at"] = at
    tick()
    return {"booking": booking_view(b)}


@app.get("/testing/faults")
def faults():
  return {"active": FAULT or None, "known": FAULTS}
