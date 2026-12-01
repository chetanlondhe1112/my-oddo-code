#!/usr/bin/env python3
"""Phase 1 validator for the IT Services add-ons.

Checks every __manifest__.py for: Python syntax, required keys, version prefix,
missing custom dependencies, dependency cycles, and redundant (transitively
implied) dependencies. Prints a safe install order.

Usage:  python3 tools/validate_dependencies.py [addons_path]
Optional: --odoo-addons /path/to/odoo/addons --enterprise /path/to/enterprise
          verifies that every standard dependency exists in your Odoo 19 source.
"""
import argparse, ast, os, sys

REQUIRED = {"name", "version", "depends", "license", "installable"}

def load(path):
    mods = {}
    for d in sorted(os.listdir(path)):
        mf = os.path.join(path, d, "__manifest__.py")
        if os.path.isfile(mf):
            with open(mf, encoding="utf-8") as fh:
                mods[d] = ast.literal_eval(fh.read())  # raises on bad syntax
            compile(open(os.path.join(path, d, "__init__.py")).read(), d, "exec")
    return mods

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path", nargs="?", default=os.path.join(os.path.dirname(__file__), ".."))
    ap.add_argument("--odoo-addons"); ap.add_argument("--enterprise")
    a = ap.parse_args()
    mods, errors, warns = load(a.path), [], []
    custom = set(mods)
    for m, man in mods.items():
        if REQUIRED - set(man):
            errors.append(f"{m}: missing keys {sorted(REQUIRED - set(man))}")
        if not str(man.get("version", "")).startswith("19.0."):
            errors.append(f"{m}: version must start with 19.0.")
    # cycle detection + topological order (Kahn)
    graph = {m: [d for d in man["depends"] if d in custom] for m, man in mods.items()}
    indeg = {m: len(v) for m, v in graph.items()}
    order, ready = [], sorted(m for m, n in indeg.items() if n == 0)
    while ready:
        n = ready.pop(0); order.append(n)
        for m, deps in graph.items():
            if n in deps:
                indeg[m] -= 1
                if indeg[m] == 0: ready.append(m); ready.sort()
    if len(order) != len(mods):
        errors.append(f"dependency cycle among {sorted(set(mods) - set(order))}")
    # transitive closure for redundancy check
    def closure(m, seen=None):
        seen = set() if seen is None else seen
        for d in mods.get(m, {}).get("depends", []):
            if d not in seen:
                seen.add(d); closure(d, seen)
        return seen
    for m, man in mods.items():
        for d in man["depends"]:
            others = set(man["depends"]) - {d}
            if any(d in closure(o) for o in others if o in custom):
                warns.append(f"{m}: '{d}' is already implied by another dependency")
    standard = sorted({d for man in mods.values() for d in man["depends"]} - custom)
    if a.odoo_addons or a.enterprise:
        roots = [p for p in (a.odoo_addons, a.enterprise) if p]
        for d in standard:
            if not any(os.path.isfile(os.path.join(r, d, "__manifest__.py")) for r in roots):
                errors.append(f"standard module '{d}' not found in {roots}")
    print(f"Custom modules : {len(mods)}")
    print(f"Standard deps  : {', '.join(standard)}")
    print("Install order  :"); [print(f"  {i+1:2}. {m}") for i, m in enumerate(order)]
    for w in warns: print("WARN ", w)
    for e in errors: print("ERROR", e)
    print("RESULT:", "FAIL" if errors else "PASS")
    sys.exit(1 if errors else 0)

if __name__ == "__main__":
    main()
