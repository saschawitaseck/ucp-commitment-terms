"""Markers that link a test to the rules it checks in requirements/catalog/.

The same shape as `framework/decorators.py` in UCP's conformance repository:
`@spec_assert(...)` cites rules by stable ID, and `partly(id, gap)` cites a rule
the test checks only in part, saying what it leaves unchecked. The marker only
labels the test; it runs exactly as before.
"""
import dataclasses

MARKER_ATTRIBUTE = "_spec_marker"


@dataclasses.dataclass(frozen=True)
class SpecMarker:
    kind: str
    rule_ids: tuple[str, ...] = ()
    gaps: tuple[tuple[str, str], ...] = ()


@dataclasses.dataclass(frozen=True)
class PartialClaim:
    rule_id: str
    gap: str


def partly(rule_id: str, gap: str) -> PartialClaim:
    if not gap.strip():
        raise ValueError(f"partly({rule_id!r}) needs the gap the test leaves unchecked")
    return PartialClaim(rule_id, gap)


def spec_assert(*claims):
    if not claims:
        raise ValueError("spec_assert needs at least one rule ID")
    ids = tuple(c.rule_id if isinstance(c, PartialClaim) else c for c in claims)
    gaps = tuple((c.rule_id, c.gap) for c in claims if isinstance(c, PartialClaim))

    def mark(fn):
        if hasattr(fn, MARKER_ATTRIBUTE):
            raise ValueError(f"{fn.__name__} already has a marker")
        setattr(fn, MARKER_ATTRIBUTE, SpecMarker("spec_assert", ids, gaps))
        return fn
    return mark
