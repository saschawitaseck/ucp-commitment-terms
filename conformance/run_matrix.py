"""Run the local services suite against the reference stub and every fault.

Writes results/matrix.json and results/RESULTS.md. Usage:
  .venv-suite/bin/python run_matrix.py
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

import httpx

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT / "reference_server"))
from server import FAULTS  # noqa: E402

PY = str(ROOT / ".venv-suite/bin/python")
OUT = ROOT / "results"
OUT.mkdir(exist_ok=True)


def run(fault: str, port: int) -> dict:
  env = dict(os.environ, FAULT=fault, SIMULATION_SECRET="demo-only-not-a-secret")
  server = subprocess.Popen(
    [str(ROOT / ".venv-suite/bin/uvicorn"), "server:app", "--port", str(port),
     "--log-level", "warning"], cwd=ROOT / "reference_server", env=env,
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
  try:
    for _ in range(100):
      try:
        httpx.get(f"http://localhost:{port}/.well-known/ucp", timeout=1)
        break
      except httpx.HTTPError:
        time.sleep(0.1)
    xml = OUT / f"junit-{fault or 'clean'}.xml"
    t0 = time.time()
    proc = subprocess.run(
      [PY, "-m", "pytest", "local_services", "-q", "-s", "-p",
       "no:cacheprovider", "--log-cli-level=INFO", f"--junitxml={xml}"], cwd=ROOT / "conformance",
      env=dict(env, SERVER_URL=f"http://localhost:{port}"),
      capture_output=True, text=True)
    elapsed = time.time() - t0
  finally:
    server.terminate()
    server.wait()
  cases = []
  for tc in ET.parse(xml).getroot().iter("testcase"):
    name = f"{tc.get('classname').split('.')[-1]}.{tc.get('name')}"
    status, detail = "pass", ""
    for kind in ("failure", "error", "skipped"):
      node = tc.find(kind)
      if node is not None:
        status = "fail" if kind != "skipped" else "skip"
        detail = (node.get("message") or "").splitlines()[0][:300]
    cases.append({"test": name, "status": status, "detail": detail})
  notes = [l[l.index("["):] for l in proc.stdout.splitlines()
           if "[race]" in l or "[interleavings]" in l]
  return {"fault": fault or None, "seconds": round(elapsed, 1),
          "cases": cases, "notes": notes}


def main() -> None:
  runs = [run("", 8190)]
  for i, fault in enumerate(sorted(FAULTS), 1):
    runs.append(run(fault, 8190 + i))
    print(fault, sum(c["status"] == "fail" for c in runs[-1]["cases"]),
          flush=True)
  (OUT / "matrix.json").write_text(json.dumps(runs, indent=2))
  clean = runs[0]
  count = lambda r, s: sum(c["status"] == s for c in r["cases"])  # noqa: E731
  lines = [
    "# Local services booking suite: results",
    "",
    f"Run {time.strftime('%a %d %b %Y, %H:%M %Z')}. Reference "
    "stub, then the stub with one deliberate fault at a time.",
    "",
    f"**Clean stub:** {count(clean, 'pass')} passed, {count(clean, 'fail')} "
    f"failed, {count(clean, 'skip')} skipped ({clean['seconds']} s).",
    "",
  ]
  lines += [f"- `{n}`" for n in clean["notes"]]
  lines += ["", "| Fault (one per rule) | What the broken server does | Tests "
            "that failed | First failure message |", "|---|---|---|---|"]
  caught = 0
  for r in runs[1:]:
    fails = [c for c in r["cases"] if c["status"] == "fail"]
    caught += bool(fails)
    first = fails[0]["detail"].replace("|", "\\|") if fails else "NOT CAUGHT"
    lines.append(f"| `{r['fault']}` | {FAULTS[r['fault']]} | "
                 + ("<br>".join(f"`{c['test']}`" for c in fails) or "—")
                 + f" | {first} |")
  lines += ["", f"**{caught} of {len(runs) - 1} faults caught.**", ""]
  (OUT / "RESULTS.md").write_text("\n".join(lines) + "\n")
  print("\n".join(lines))


if __name__ == "__main__":
  main()
