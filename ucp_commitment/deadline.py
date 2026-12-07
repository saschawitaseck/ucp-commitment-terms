"""Withdrawal deadlines, computed by the business under the law of the contract.

The protocol carries only the resulting instant (`withdrawal_deadline`).
These two functions exist to show why a duration cannot carry it.
"""
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo


def us_429_deadline(sold_on: date, federal_holidays: set[date], tz: str) -> datetime:
    """16 CFR 429.1: cancel 'prior to midnight of the third business day after
    the date of the transaction'. 429.0(f): business day = any calendar day
    except Sunday or a federal holiday, so Saturdays count."""
    d, counted = sold_on, 0
    while counted < 3:
        d += timedelta(days=1)
        if d.weekday() != 6 and d not in federal_holidays:   # 6 = Sunday
            counted += 1
    # midnight at the end of day 3, local to the buyer; exclusive bound
    return datetime.combine(d + timedelta(days=1), time(0), ZoneInfo(tz))


def eu_14_day_deadline(concluded_on: date, public_holidays: set[date], tz: str) -> datetime:
    """Directive 2011/83/EU Art. 9(1)-(2)(a): 14 days from conclusion of a
    service contract. Recital 41 / Reg. 1182/71 Art. 3: the day of conclusion
    is not counted; a period ending on a Saturday, Sunday or public holiday
    runs to the end of the next working day."""
    d = concluded_on + timedelta(days=14)
    while d.weekday() >= 5 or d in public_holidays:
        d += timedelta(days=1)
    return datetime.combine(d + timedelta(days=1), time(0), ZoneInfo(tz))


def concluded_at(valid_until: datetime, accepted_at: datetime,
                 reconfirmed_at: datetime | None = None) -> datetime | None:
    """When the contract is concluded, which is when withdrawal clocks start.

    An acceptance before `valid_until` concludes the contract. An acceptance
    after it is only a new offer by the buyer (e.g. BGB s.150(1); Restatement
    (Second) of Contracts s.70), so the contract is concluded when the business
    reconfirms. None means no contract yet: there is no deadline to compute.
    """
    if accepted_at <= valid_until:
        return accepted_at
    return reconfirmed_at
