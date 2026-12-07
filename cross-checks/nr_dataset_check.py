"""Measured checks on Neighborhood Registry's public dataset (CC BY 4.0,
github.com/mortgages11-sketch/neighborhood-registry-verified-pros, snapshot
2026-11-11), read against NR's own draft 0.2 (§3.1 verbatim status, §3.3
mandatory asOf, §5 field mapping, §10 vectors V1-V3)."""
import collections, csv, hashlib, os
D = os.path.join(os.environ.get("SCRATCH", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scratch")), "nr", "data")
P = list(csv.DictReader(open(os.path.join(D, "nr-listed-profiles-2026-11-11.csv"))))
L = list(csv.DictReader(open(os.path.join(D, "nr-verification-ledger-snapshot-2026-11-11.csv"))))
print(f"listed profiles: {len(P)}   ledger seats: {len(L)}")
st = collections.Counter((r["authority"], r["license_status"]) for r in P + L)
print("distinct license_status values:", sorted({s for _, s in st}),
      "across", len({a for a, _ in st}), "authorities")
after = [r for r in P + L if r["license_last_checked_at"][:10] > r["snapshot_date"]]
by = collections.Counter(r["authority"] for r in after)
times = sorted(r["license_last_checked_at"] for r in after)
print(f"rows checked after their own snapshot_date: {len(after)} {dict(by)}"
      + (f"  range {times[0]} .. {times[-1]}" if times else ""))
naive = sum(1 for r in P + L if r["license_last_checked_at"] and
            not r["license_last_checked_at"].endswith(("Z", "+00:00")) and
            r["license_last_checked_at"][-6] not in "+-")
print(f"license_last_checked_at without an offset: {naive} of {len(P) + len(L)}")
print("profiles with no authority_source_url:", sum(not r["authority_source_url"] for r in P))
print("profiles with no city or no state:", sum(not r["city"] or not r["state"] for r in P))
from datetime import date
iv = collections.Counter((date.fromisoformat(r["next_reverification_at"][:10]) -
                          date.fromisoformat(r["first_verified_at"][:10])).days
                         for r in P + L if r["next_reverification_at"] and r["first_verified_at"])
print("reverification interval (days) -> rows:", dict(iv.most_common()))
for line in open(os.path.join(D, "checksums-sha256.txt")):
  h, name = line.split()
  f = os.path.join(D, name.lstrip("*"))
  if not os.path.exists(f):
    f = os.path.join(D, "..", name.lstrip("*"))
  if not os.path.exists(f):
    print(f"checksum {name}: listed, but the file is not in the repo"); continue
  real = hashlib.sha256(open(f, "rb").read()).hexdigest()
  print(f"checksum {name}: {'match' if real == h else 'MISMATCH'}")
