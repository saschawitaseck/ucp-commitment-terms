"""Validate every `examples` entry in UCP's source/schemas against the schema
(or subschema) that carries it. ucp-schema 2.1.1 `lint` skips 22 files'
examples with W006 ("schema could not be compiled with root context"); this
checks them with a full $id registry and a format checker."""
import glob, json, os, sys
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
ROOT = os.path.join(os.environ.get("SCRATCH", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scratch")), "ucp", "source", "schemas")
docs = {}
for p in glob.glob(os.path.join(ROOT, "**", "*.json"), recursive=True):
  d = json.load(open(p)); docs[p] = d
REG = Registry().with_resources([(d["$id"], Resource.from_contents(d)) for d in docs.values() if "$id" in d])
total = bad = 0
def walk(node, ptr, doc, path):
  global total, bad
  if isinstance(node, dict):
    ex = node.get("examples")
    if isinstance(ex, list) and any(k in node for k in ("type", "$ref", "properties", "allOf", "oneOf", "anyOf", "enum", "const", "format")):
      sub = {k: v for k, v in node.items() if k != "examples"}
      base = doc.get("$id", "")
      schema = {"$ref": f"{base}#{ptr}"} if base else sub
      v = Draft202012Validator(schema, registry=REG, format_checker=Draft202012Validator.FORMAT_CHECKER)
      for i, e in enumerate(ex):
        total += 1
        errs = list(v.iter_errors(e))
        if errs:
          bad += 1
          rel = os.path.relpath(path, ROOT)
          print(f"{rel}#{ptr}/examples/{i}: {errs[0].message[:160]}  (at /{'/'.join(map(str, errs[0].absolute_path))})")
    for k, v2 in node.items():
      walk(v2, f"{ptr}/{k.replace('~','~0').replace('/','~1')}", doc, path)
  elif isinstance(node, list):
    for i, v2 in enumerate(node):
      walk(v2, f"{ptr}/{i}", doc, path)
for p, d in sorted(docs.items()):
  try: walk(d, "", d, p)
  except Exception as exc: print("ERROR", os.path.relpath(p, ROOT), type(exc).__name__, str(exc)[:120])
print(f"\n{total} examples checked, {bad} invalid")

# Negative control: corrupt every example (replace it with a value of a
# different JSON type) and count how many the same validator now rejects.
caught = seen = 0
def corrupt(node, ptr, doc):
  global caught, seen
  if isinstance(node, dict):
    ex = node.get("examples")
    if isinstance(ex, list) and any(k in node for k in ("type", "$ref", "properties", "allOf", "oneOf", "anyOf", "enum", "const", "format")) and doc.get("$id"):
      v = Draft202012Validator({"$ref": f"{doc['$id']}#{ptr}"}, registry=REG, format_checker=Draft202012Validator.FORMAT_CHECKER)
      for e in ex:
        wrong = 12345.5 if isinstance(e, (str, dict, list, bool)) else "not-the-right-type"
        seen += 1; caught += bool(list(v.iter_errors(wrong)))
    for k, v2 in node.items():
      corrupt(v2, f"{ptr}/{k.replace('~','~0').replace('/','~1')}", doc)
  elif isinstance(node, list):
    for i, v2 in enumerate(node): corrupt(v2, f"{ptr}/{i}", doc)
for p, d in sorted(docs.items()): corrupt(d, "", d)
print(f"negative control: {caught} of {seen} corrupted examples rejected")
