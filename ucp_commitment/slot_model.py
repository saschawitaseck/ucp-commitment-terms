"""Exhaustive check of one venue date: a provisional hold (rank 1) plus a waitlist (USP 11.1).

State: (hold, entry, bookings)
  hold  in {active, converted, expired, released}
  entry in {none, waiting, offered, accepted, expired}
Safety: the date is never booked twice.

`offer_guard` decides when the business may offer the date to the waitlist.
The sound guard waits until the hold can no longer convert. The naive one
offers as soon as a competing request arrives, i.e. a ranked second hold.
"""
from collections import deque

HOLD_LIVE = {"active"}


def sound_guard(hold, entry):
    return entry == "waiting" and hold not in HOLD_LIVE and hold != "converted"


def naive_guard(hold, entry):
    return entry == "waiting" and hold != "converted"


def successors(s, offer_guard):
    hold, entry, bookings = s
    if hold == "active":
        yield "holder_converts", ("converted", entry, bookings + 1)
        yield "holder_releases", ("released", entry, bookings)
        yield "hold_expires", ("expired", entry, bookings)
    if entry == "none":
        yield "competitor_joins_waitlist", (hold, "waiting", bookings)
    if offer_guard(hold, entry):
        yield "business_offers_date", (hold, "offered", bookings)
    if entry == "offered":
        yield "competitor_accepts", (hold, "accepted", bookings + 1)
        yield "offer_expires", (hold, "expired", bookings)


def unsafe(s):
    return s[2] > 1          # the date is sold twice


def check(offer_guard):
    """BFS over every interleaving. Returns (states_explored, shortest counterexample or None)."""
    start = ("active", "none", 0)
    seen, queue = {start: None}, deque([start])
    while queue:
        s = queue.popleft()
        if unsafe(s):
            trace, cur = [], s
            while seen[cur]:
                prev, ev = seen[cur]
                trace.append(ev)
                cur = prev
            return len(seen), trace[::-1]
        for ev, n in successors(s, offer_guard):
            if n not in seen:
                seen[n] = (s, ev)
                queue.append(n)
    return len(seen), None
