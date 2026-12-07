"""Withdrawal-deadline calculators the *stub business* uses.

The protocol carries only the resulting instant (`withdrawal_deadline`); the
business computes it under the law of its contract. These calculators exist so
the stub can answer the suite's jurisdiction fixtures. They cover the federal US
floor and the EU directive only and are not legal advice.
"""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

# Public holidays the stub knows. A real business uses its own calendar.
HOLIDAYS = {
  # Germany, nationwide (Weihnachten, Neujahr) and Austria (Neujahr,
  # Heilige Drei Könige) around the fixture dates.
  "DE": {date(2026, 12, 25), date(2026, 12, 26), date(2027, 1, 1)},
  "AT": {
    date(2026, 12, 25),
    date(2026, 12, 26),
    date(2027, 1, 1),
    date(2027, 1, 6),
  },
  # US federal holidays, 5 U.S.C. 6103 (Presidents' Day = Washington's
  # Birthday, third Monday of February).
  "US": {date(2027, 1, 1), date(2027, 1, 18), date(2027, 2, 15)},
}


def eu_14_day_deadline(concluded: datetime, country: str, tz: str) -> datetime:
  """Directive 2011/83/EU Art. 9(2)(a) with Regulation 1182/71 Art. 3.

  The day of conclusion is not counted; a period ending on a Saturday, Sunday
  or public holiday runs to the end of the next working day. Returned as an
  exclusive bound: local midnight at the end of the last day.
  """
  local_day = concluded.astimezone(ZoneInfo(tz)).date()
  d = local_day + timedelta(days=14)
  while d.weekday() >= 5 or d in HOLIDAYS.get(country, set()):
    d += timedelta(days=1)
  return datetime.combine(d + timedelta(days=1), time(0), ZoneInfo(tz))


def us_429_deadline(concluded: datetime, tz: str) -> datetime:
  """16 CFR 429.1(a): midnight of the third business day after the sale.

  429.0(f): a business day is any calendar day except Sunday or a federal
  holiday, so Saturdays count.
  """
  d = concluded.astimezone(ZoneInfo(tz)).date()
  counted = 0
  while counted < 3:
    d += timedelta(days=1)
    if d.weekday() != 6 and d not in HOLIDAYS["US"]:
      counted += 1
  return datetime.combine(d + timedelta(days=1), time(0), ZoneInfo(tz))


def withdrawal_deadline(
  *, jurisdiction: str, sale_context: str, exemption: str | None,
  concluded: datetime, buyer_tz: str,
) -> datetime | None:
  """Return the instant the right ends, or None when no right applies."""
  if exemption:
    return None
  country = jurisdiction.split("-")[0]
  if country in ("DE", "AT"):
    if sale_context in ("distance", "off_premises"):
      return eu_14_day_deadline(concluded, country, buyer_tz)
    return None
  if country == "US":
    if sale_context == "off_premises":
      return us_429_deadline(concluded, buyer_tz)
    return None
  return None
