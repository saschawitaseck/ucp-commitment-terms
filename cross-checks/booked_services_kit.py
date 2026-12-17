"""Run the venue and events fixtures through booked-services-kit, a separate
implementation of the same rules (https://github.com/saschawitaseck/booked-services-kit).

Do the two agree on F, and on the EU withdrawal deadline, for every record in
fixtures/local-services/? Both read public holidays from the `holidays` package, so
the holiday data itself is not checked this way.

Needs a clone at scratch/booked-services-kit (or SCRATCH=), and `holidays`.
Run from the repository root: python cross-checks/booked_services_kit.py
"""
import json
import os
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), os.path.join(os.environ.get("SCRATCH", ROOT / "scratch"), "booked-services-kit")]
from booked_services import rules as kit  # noqa: E402

from ucp_commitment import local_services as ours  # noqa: E402

load = lambda n: json.loads((ROOT / "fixtures/local-services" / n).read_text())
rows = []


def f(label, rec):
    a, b = ours.f_of(rec), kit.derived_f(rec)
    rows.append((label, a.isoformat(), b.isoformat(), a == b))


hold = load("long-lead-hold.json")["cases"]
f("vineyard, converted on the last day", hold[0]["booking"])
for d in hold[1]["expect"]["final_not_before_by_conversion_day"]:
    f(f"venue, converted {d}", ours.converted_on(hold[1]["booking"], date.fromisoformat(d)))
hall, move = load("deposit-schedule.json"), load("deposit-schedule.json")["move"]
b = hall["cases"][0]["booking"]
f("concert hall", b)
f("concert hall, moved earlier", ours.move_event(b, move["new_starts_at"], move["made_at"]))
group = load("group-booking.json")["booking"]
for ln in group["lines"]:
    f(f"workshop, line {ln['line_id']}", ours.line_record(group, ln))
    w = ln["withdrawal"]
    a = ours.eu_withdrawal_deadline(ln["concluded_at"], w["jurisdiction"], w["tz"])
    k = kit.withdrawal_end(w["rule"], kit.instant(ln["concluded_at"]), w["jurisdiction"], w["tz"])
    rows.append((f"workshop, withdrawal deadline of {ln['line_id']}", a.isoformat(), k.isoformat(), a == k))
for label, a, k, same in rows:
    print(("same  " if same else "DIFFER"), label, a, *([] if same else [k]))
print(f"{sum(r[3] for r in rows)} of {len(rows)} agree")
