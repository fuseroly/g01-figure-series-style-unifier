#!/usr/bin/env python3
"""write_result.py - write /app/output/result.json from the case's output_contract and the real files.

Usage:
  python3 write_result.py --case /input/case.json --output /app/output
         [--style style.json] [--map assets_map.json] [--validation validation.json]
         [--status auto|complete|partial] [--notes "text"] [--result-name result.json]

Rules: every value is taken from files that actually exist or from the case; nothing is
invented. Fields the contract names but this script cannot compute are listed under
"unresolved" and the status becomes "partial" so the agent can fix them before finishing.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
from collections import Counter
from xml.etree import ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import canon_object, load_json, parse_svg, save_json, sha256_file  # noqa: E402
from inspect_case import KEYS, contract_path, normalise_contract, walk  # noqa: E402

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv"}


def figure_facts(path, outdir):
    rel = os.path.relpath(path, outdir).replace("\\", "/")
    facts = {"path": rel, "bytes": os.path.getsize(path), "sha256": sha256_file(path)}
    try:
        root = parse_svg(path)
        nodes, texts = Counter(), 0
        parent = {c: p for p in root.iter() for c in p}

        def has_anc(el):
            n = parent.get(el)
            while n is not None:
                if n.get("data-object"):
                    return True
                n = parent.get(n)
            return False

        for el in root.iter():
            if el.get("data-object") and el.get("data-legend") != "1" and not has_anc(el):
                nodes[canon_object(el.get("data-object"))] += 1
            if el.tag.rsplit("}", 1)[-1] == "text" and "".join(el.itertext()).strip():
                texts += 1
        facts.update({"nodes": dict(nodes), "node_total": sum(nodes.values()), "text_elements": texts,
                      "style": root.get("data-style-name")})
        vb = root.get("viewBox")
        if vb:
            facts["viewBox"] = vb
    except Exception as exc:
        facts["error"] = str(exc)
    png = os.path.splitext(path)[0] + ".png"
    if os.path.isfile(png):
        facts["png_preview"] = os.path.relpath(png, outdir).replace("\\", "/")
    return facts


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--style")
    ap.add_argument("--map")
    ap.add_argument("--validation")
    ap.add_argument("--status", default="auto", choices=["auto", "complete", "partial"])
    ap.add_argument("--notes", default="")
    ap.add_argument("--result-name", default="result.json")
    args = ap.parse_args()

    outdir = os.path.abspath(args.output)
    os.makedirs(outdir, exist_ok=True)
    case = load_json(args.case) if os.path.exists(args.case) else {}
    case_id = walk(case, KEYS["case_id"])[0] if walk else None
    contract = walk(case, KEYS["output_contract"])[0] if walk else None
    items = normalise_contract(contract) if normalise_contract else []

    # copy style / map into the output dir so the configuration is reusable
    for label, src, default in (("style_config", args.style, "style.json"), ("asset_mapping", args.map, "assets_map.json")):
        if src and os.path.isfile(src):
            dst = os.path.join(outdir, default)
            if os.path.abspath(src) != os.path.abspath(dst):
                with open(src, "rb") as fh_in, open(dst, "wb") as fh_out:
                    fh_out.write(fh_in.read())

    outputs = []
    for dirpath, dirnames, filenames in os.walk(outdir):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in sorted(filenames):
            if fn == args.result_name:
                continue
            full = os.path.join(dirpath, fn)
            outputs.append({"path": os.path.relpath(full, outdir).replace("\\", "/"), "bytes": os.path.getsize(full),
                            "sha256": sha256_file(full)})

    figures = [figure_facts(os.path.join(outdir, o["path"]), outdir) for o in outputs if o["path"].lower().endswith(".svg")]

    validation = load_json(args.validation) if args.validation and os.path.isfile(args.validation) else None
    result = {
        "case_id": case_id,
        "status": None,
        "generated_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "figures": figures,
        "outputs": outputs,
        "style_config": "style.json" if any(o["path"] == "style.json" for o in outputs) else None,
        "asset_mapping": "assets_map.json" if any(o["path"] == "assets_map.json" for o in outputs) else None,
        "validation": validation.get("summary") if validation else None,
        "notes": args.notes,
    }

    unresolved = []
    known_values = {
        "case_id": case_id, "figures": [f["path"] for f in figures], "figure_paths": [f["path"] for f in figures],
        "style_config": result["style_config"], "style": result["style_config"], "style_path": result["style_config"],
        "asset_mapping": result["asset_mapping"], "assets_map": result["asset_mapping"],
        "node_counts": {k: sum(f.get("nodes", {}).get(k, 0) for f in figures) for k in sorted({k for f in figures for k in f.get("nodes", {})})},
    }
    for item in items:
        name = item.get("name") or item.get("field")
        path = contract_path(item)
        if path:
            full = os.path.join(outdir, path.replace("\\", "/"))
            if os.path.isfile(full):
                if name and str(name).isidentifier():
                    result[str(name)] = path
                continue
            unresolved.append("missing file for contract item %s: %s" % (name, path))
            continue
        if name:
            if str(name) in result:
                continue
            if str(name) in known_values:
                result[str(name)] = known_values[str(name)]
                continue
            unresolved.append("contract field %r not computed" % name)
        for field in item.get("fields") or [] if isinstance(item.get("fields"), list) else []:
            fname = field if isinstance(field, str) else (field.get("name") or field.get("path"))
            if not fname:
                continue
            if os.path.isfile(os.path.join(outdir, fname.replace("\\", "/"))):
                result.setdefault(fname, fname)
            elif fname in known_values:
                result.setdefault(fname, known_values[fname])
            elif fname not in result:
                unresolved.append("contract field %r not computed" % fname)

    if args.status != "auto":
        status = args.status
    else:
        fails = (validation or {}).get("summary", {}).get("FAIL", 0) if validation else 0
        status = "complete" if not unresolved and not fails else "partial"
    result["status"] = status
    if unresolved:
        result["unresolved"] = unresolved

    target = os.path.join(outdir, args.result_name)
    save_json(target, result)
    print("result written: %s" % target)
    print("  case_id=%s status=%s figures=%d outputs=%d" % (case_id, status, len(figures), len(outputs)))
    for u in unresolved:
        print("  unresolved: %s" % u)
    return 0


if __name__ == "__main__":
    sys.exit(main())
