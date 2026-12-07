"""One settlement function over frozen terms, so the four #1198 scenarios are checkable.

Precedence, highest first:
1. A withdrawal received before `withdrawal_deadline` releases the commitment.
2. If the business travels and arrived after the window closed, the failure is
   the provider's: release (terms define no buyer forfeit for it).
3. An `arrived` determination applies `on_arrived`.
4. A `no_show` determination forfeits only if admissible (evidence.py), and
   never becomes final before the earliest-finality instant (finality.py).
"""
from datetime import datetime

from .evidence import no_show_admissible
from .finality import duration, earliest_finality


def settle(doc, *, business_profile, declared_sources=(), withdrawal_at=None,
           provider_arrived_at=None, determination=None) -> dict:
    t, timing = doc["terms"], doc["timing"]
    wd = t.get("withdrawal_deadline")
    if withdrawal_at and wd and datetime.fromisoformat(withdrawal_at) < datetime.fromisoformat(wd):
        return {"outcome": "release", "why": "withdrawal received before withdrawal_deadline"}
    if provider_arrived_at and t.get("arriving_party") == "business":
        closes = datetime.fromisoformat(timing["starts_at"]) + duration(timing["arrival_window"]["closes_after"])
        if datetime.fromisoformat(provider_arrived_at) > closes:
            return {"outcome": "release", "why": "provider arrived after the window closed"}
    if determination is None:
        return {"outcome": "pending"}
    if determination["state"] == "arrived":
        return {"outcome": t["on_arrived"]}
    if not no_show_admissible(determination, t, list(declared_sources), business_profile):
        return {"outcome": "release", "why": "no source outside the payee could have attested"}
    final = max(earliest_finality(doc), datetime.fromisoformat(determination["contest_closes_at"]))
    return {"outcome": "forfeit", "amount": t["on_no_show"]["forfeit"],
            "final_not_before": final.isoformat()}
