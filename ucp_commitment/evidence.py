"""Which no-show determinations may move money?

Rule: no party may gain from a record it alone controls.

A no_show is an inference from silence: the arrival window closed without the
attestation that would have prevented it. Silence is evidence only against a
party that could have broken it. So, for a determination that pays the forfeit
recipient (the payee):

* records the payee controls are ignored, both what they say ("our technician
  was there, nobody was home") and what they leave unsaid (staff never checked
  the customer in);
* what remains must support the no_show: some source not controlled by the
  payee, declared in the terms before the buyer committed, could have attested
  and did not.

If nothing remains, the commitment settles as release. Both-sides-silent and a
provider running late therefore never become forfeits.
"""


def no_show_admissible(determination: dict, terms: dict, declared_sources: list[dict],
                       business_profile: str) -> bool:
    """declared_sources: who could attest during the window, declared before commitment,
    e.g. [{"type": "business_staff", "party": "business"},
          {"type": "buyer_device", "party": "buyer"}]."""
    if determination["state"] != "no_show":
        return True                       # an arrival never moves money to the payee
    payee = "business" if terms["on_no_show"]["recipient"] == business_profile else "third_party"
    return any(s["party"] != payee for s in declared_sources)
