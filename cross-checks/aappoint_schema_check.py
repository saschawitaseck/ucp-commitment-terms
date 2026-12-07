"""Drive the reference stub through a no-show and validate what it emits
against AAppoint's published me.aappoint.attendance schema (draft 2026-11-27,
fetched live 2026-12-07, identical to the vendored copy).

Question asked: can a booking that carries the #1165 withdrawal fields and
the #1199 attendance object be expressed in the published schema as-is?
"""
import json, os, subprocess, sys, time
import httpx, jsonschema

PORT = 8300
SCHEMA = json.load(open(os.path.join(os.path.dirname(__file__),
                                     "aappoint-attendance-live-2026-12-07.json")))
SUITE = os.path.join(os.path.dirname(__file__), "..", "conformance")
H = {"Simulation-Secret": "demo-only-not-a-secret"}


def sub(defname):
  s = dict(SCHEMA["$defs"][defname]); s["$defs"] = SCHEMA["$defs"]; return s


def errors(defname, inst):
  v = jsonschema.Draft202012Validator(sub(defname))
  return [f"{'/'.join(map(str, e.absolute_path)) or '(root)'}: {e.message}"
          for e in v.iter_errors(inst)]


def main():
  env = dict(os.environ, SIMULATION_SECRET="demo-only-not-a-secret")
  srv = subprocess.Popen([os.path.join(SUITE, "serve.sh"), str(PORT)], env=env,
                         cwd=SUITE, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
  try:
    base = f"http://localhost:{PORT}"
    for _ in range(50):
      try: httpx.get(base + "/.well-known/ucp"); break
      except Exception: time.sleep(0.2)
    c = httpx.Client(base_url=base, headers=H, timeout=10)
    c.post("/testing/clock", json={"set": "2027-02-01T09:00:00-05:00"})
    s = c.post("/testing/scenario", json={
      "kind": "appointment", "starts": ["2027-02-23T10:00:00-05:00"],
      "tz": "America/New_York", "jurisdiction": "US-OH",
      "sale_context": "off_premises",
      "policy": {"declared_sources": [
        {"type": "business_staff", "party": "business"},
        {"type": "buyer_device", "party": "buyer"}]}}).json()
    b = c.post("/usp/v1/bookings", headers={"Idempotency-Key": "x1"}, json={
      "service_id": s["service_id"], "slot_id": s["slot_ids"][0],
      "party_size": 1}).json()["booking"]
    if "--provider-arrives" in sys.argv:
      c.post("/testing/attendance", json={"booking_id": b["id"],
             "event": "provider_arrived", "at": "2027-02-23T10:10:00-05:00"})
    c.post("/testing/clock", json={"set": "2027-03-10T00:00:00-05:00"})
    att = c.get(f"/usp/v1/bookings/{b['id']}").json()["booking"]["attendance"]
    report = {"emitted": att, "checks": {}}
    report["checks"]["commitment_terms"] = errors("commitment_terms",
                                                  att["commitment_terms"])
    report["checks"]["timing"] = errors("timing", att["timing"])
    if att.get("determination"):
      report["checks"]["determination"] = errors("determination",
                                                 att["determination"])
    report["checks"]["declared_sources[] as $defs/source"] = [
      e for src in att["declared_sources"] for e in errors("source", src)]
    if att.get("outcome_event"):
      report["checks"]["outcome_event"] = errors("outcome_event",
                                                 att["outcome_event"])
    # Same terms with only AAppoint's five members: does the core validate?
    core = {k: att["commitment_terms"][k] for k in
            ("commitment", "form", "on_arrived", "on_no_show", "authority")}
    report["checks"]["commitment_terms_core_only"] = errors("commitment_terms",
                                                            core)
    json.dump(report, open("aappoint_schema_check.result" + ("-provider-arrives" if "--provider-arrives" in sys.argv else "") + ".json", "w"), indent=2)
    for k, v in report["checks"].items():
      print(f"{k}: {'valid' if not v else str(len(v)) + ' error(s)'}")
      for e in v: print("   ", e)
  finally:
    srv.terminate()

main()
