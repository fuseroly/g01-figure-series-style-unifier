#!/usr/bin/env python3
"""validate_outputs.py - check the deliverables against the case contract, the style and the originals.

Usage:
  python3 validate_outputs.py --case /input/case.json --output /app/output --style style.json
         [--map assets_map.json] [--originals DIR] [--report validation.json] [--no-fail]

Checks (FAIL blocks a "complete" status, WARN should be explained in result.json):
  contract   every output_contract item with a path exists and has the right file type;
             result.json exists, carries case_id, and every named contract field is present
  svg        well-formed, sized, fonts/colours/stroke widths come from style.json, no external
             hrefs (assets must be embedded), no placeholder text, carries data-style-name
  content    when --originals has the same file: every original text string survives, the
             depicted object count per type is unchanged, canvas orientation/aspect unchanged
  series     all SVG figures share one font set and one palette (the series consistency test)
  objects    object counts required by the case specification (when it states numbers)
Exit code: 0 when there is no FAIL, 1 otherwise (unless --no-fail).
"""
from __future__ import annotations

import argparse
import math
import os
import re
import sys
from collections import Counter
from xml.etree import ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (canon_object, href_of, load_json, local, parse_color, parse_svg, read_text, save_json)  # noqa: E402

PLACEHOLDERS = re.compile(r"\b(lorem|ipsum|todo|tbd|placeholder|xxx|fixme)\b|占位|待定|待补|示例文字", re.I)
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv"}
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from inspect_case import normalise_contract, contract_path, walk, KEYS  # noqa: E402
except Exception:  # pragma: no cover
    normalise_contract = contract_path = walk = KEYS = None


class Report:
    def __init__(self):
        self.items = []

    def add(self, level, category, message):
        self.items.append({"level": level, "category": category, "message": message})

    def fail(self, c, m):
        self.add("FAIL", c, m)

    def warn(self, c, m):
        self.add("WARN", c, m)

    def ok(self, c, m):
        self.add("PASS", c, m)

    def counts(self):
        return Counter(i["level"] for i in self.items)


def resolve_contract_path(path, outdir):
    p = str(path).replace("\\", "/").strip()
    for prefix in ("/app/output/", "/output/", "outputs/", "output/", "./"):
        if p.startswith(prefix):
            p = p[len(prefix):]
    p = p.lstrip("/")
    return os.path.join(outdir, p)


def norm_text(s):
    return re.sub(r"\s+", " ", str(s).replace("\u200b", "")).strip()


def transform_scale(transform):
    """Cumulative scale factor of a transform list (geometric mean of x and y scales)."""
    if not transform:
        return 1.0
    factor = 1.0
    for name, args in re.findall(r"(matrix|scale|translate|rotate)\s*\(([^)]*)\)", transform):
        nums = [float(v) for v in re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", args)]
        if name == "scale" and nums:
            sx = nums[0]
            sy = nums[1] if len(nums) > 1 else sx
            factor *= math.sqrt(abs(sx * sy)) or 1.0
        elif name == "matrix" and len(nums) == 6:
            a, b, c, d = nums[:4]
            factor *= math.sqrt(abs(a * d - b * c)) or 1.0
    return factor


def svg_facts(path):
    root = parse_svg(path)
    fonts, colors, widths, texts = Counter(), Counter(), Counter(), []
    nodes = Counter()
    hrefs = []
    parent = {child: p for p in root.iter() for child in p}
    scale_cache = {}

    def cum_scale(el):
        if el in scale_cache:
            return scale_cache[el]
        node = parent.get(el)
        value = transform_scale(el.get("transform")) * (cum_scale(node) if node is not None else 1.0)
        scale_cache[el] = value
        return value

    def ancestors(el):
        node = parent.get(el)
        while node is not None:
            yield node
            node = parent.get(node)

    for el in root.iter():
        attrs = dict(el.attrib)
        in_icon = lambda e: any(a.get("data-node") == "1" and a.get("data-object") for a in ancestors(e))
        inline = attrs.get("style")
        if inline:
            for decl in inline.split(";"):
                if ":" in decl:
                    k, v = decl.split(":", 1)
                    attrs[k.strip().rsplit("}", 1)[-1].lower()] = v.strip()
        for k, v in attrs.items():
            lk = k.rsplit("}", 1)[-1].lower()
            if lk == "font-family" and v:
                fonts[v.split(",")[0].strip().strip('"\'').lower()] += 1
            elif lk in ("fill", "stroke", "stop-color", "color", "flood-color", "lighting-color"):
                c = parse_color(v)
                if c:
                    colors[c] += 1
            elif lk == "stroke-width" and local(el.tag) != "text" and not in_icon(el):  # text haloes and icon internals are not series strokes
                try:
                    widths[round(float(str(v).replace("px", "")) * cum_scale(el), 2)] += 1
                except ValueError:
                    pass
            elif lk == "href":
                hrefs.append(v)
        if local(el.tag) == "text":
            t = norm_text("".join(el.itertext()))
            if t:
                texts.append(t)
        if el.tag.rsplit("}", 1)[-1] == "style" and el.text:
            for m in re.finditer(r"font-family\s*:\s*([^;}\"]+)", el.text):
                fonts[m.group(1).split(",")[0].strip().strip('"\'').lower()] += 1
            for m in re.finditer(r"(?:fill|stroke|color)\s*:\s*(#[0-9a-fA-F]{3,8}|rgb\([^)]*\))", el.text):
                c = parse_color(m.group(1))
                if c:
                    colors[c] += 1
    vb = root.get("viewBox")
    size = None
    parent = {child: p for p in root.iter() for child in p}

    def has_object_ancestor(el):
        node = parent.get(el)
        while node is not None:
            if node.get("data-object"):
                return True
            node = parent.get(node)
        return False

    for el in root.iter():
        obj = el.get("data-object")
        if obj and el.get("data-legend") != "1" and not has_object_ancestor(el):
            nodes[canon_object(obj)] += 1
    try:
        w = float(re.sub(r"[^0-9.]", "", root.get("width", "")) or 0)
        h = float(re.sub(r"[^0-9.]", "", root.get("height", "")) or 0)
        if not (w and h) and vb:
            parts = [float(v) for v in vb.replace(",", " ").split()]
            w, h = parts[2], parts[3]
        if w and h:
            size = (w, h)
    except ValueError:
        pass
    return {"path": path, "fonts": fonts, "colors": colors, "widths": widths, "texts": texts, "nodes": nodes,
            "hrefs": hrefs, "size": size, "style_name": root.get("data-style-name"), "root": root}


def allowed_colors(style):
    pal = style.get("palette", {})
    allowed = {parse_color(v) for v in pal.values() if isinstance(v, str)}
    allowed |= {parse_color(v) for v in (pal.get("object_types") or {}).values() if isinstance(v, str)}
    allowed |= {parse_color(v) for v in style.get("preserve_colors", []) if isinstance(v, str)}
    allowed |= {"#FFFFFF", "#000000"}
    return {c for c in allowed if c}


def allowed_fonts(style):
    typo = style.get("typography", {})
    names = [str(f).strip().lower() for f in typo.get("family", [])] + [str(f).strip().lower() for f in typo.get("mono_family", [])]
    return set(names)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--style", required=True)
    ap.add_argument("--map")
    ap.add_argument("--originals")
    ap.add_argument("--report")
    ap.add_argument("--no-fail", action="store_true")
    args = ap.parse_args()

    rep = Report()
    outdir = os.path.abspath(args.output)
    style = load_json(args.style)
    case = load_json(args.case) if os.path.exists(args.case) else {}
    os.makedirs(outdir, exist_ok=True)

    # ---------------------------------------------------------------- contract
    items = []
    if normalise_contract:
        items = normalise_contract(walk(case, KEYS["output_contract"])[0])
    case_id = walk(case, KEYS["case_id"])[0] if walk else None
    contract_ok = True
    for item in items:
        path = contract_path(item)
        name = item.get("name") or item.get("field") or path
        if path:
            full = resolve_contract_path(path, outdir)
            if not os.path.isfile(full):
                rep.fail("contract", "missing output %s (%s)" % (name, path))
                contract_ok = False
                continue
            ext = os.path.splitext(full)[1].lower()
            if ext == ".svg":
                try:
                    parse_svg(full)
                    rep.ok("contract", "%s is a well-formed SVG" % path)
                except Exception as exc:
                    rep.fail("contract", "%s is not valid SVG: %s" % (path, exc))
                    contract_ok = False
            elif ext == ".png":
                with open(full, "rb") as fh:
                    ok = fh.read(8) == b"\x89PNG\r\n\x1a\n"
                (rep.ok if ok else rep.fail)("contract", "%s %s" % (path, "is a PNG" if ok else "is not a PNG"))
                contract_ok &= ok
            elif ext == ".json":
                try:
                    load_json(full)
                    rep.ok("contract", "%s is valid JSON" % path)
                except Exception as exc:
                    rep.fail("contract", "%s is not valid JSON: %s" % (path, exc))
                    contract_ok = False
            else:
                rep.ok("contract", "%s present (%d bytes)" % (path, os.path.getsize(full)))
        elif item.get("description") and not item.get("fields"):
            rep.warn("contract", "contract item without path - make sure it is covered: %s" % item["description"][:120])
    if not items:
        rep.warn("contract", "no output_contract found in the case; deliver at least result.json + figures + style config")

    result_path = os.path.join(outdir, "result.json")
    result = None
    if os.path.isfile(result_path):
        try:
            result = load_json(result_path)
            rep.ok("contract", "result.json parses")
        except Exception as exc:
            rep.fail("contract", "result.json invalid: %s" % exc)
    else:
        rep.fail("contract", "result.json missing")
    if isinstance(result, dict):
        if case_id is not None and str(result.get("case_id")) != str(case_id):
            rep.fail("contract", "result.json case_id=%r but case says %r" % (result.get("case_id"), case_id))
        elif case_id is not None:
            rep.ok("contract", "result.json case_id matches")
        for item in items:
            name = item.get("name") or item.get("field")
            if name and not contract_path(item) and name not in result:
                rep.fail("contract", "result.json lacks field %r required by output_contract" % name)
            elif name and not contract_path(item):
                rep.ok("contract", "result.json has field %r" % name)
            for field in (item.get("fields") or []) if isinstance(item.get("fields"), list) else []:
                fname = field if isinstance(field, str) else (field.get("name") or field.get("path"))
                if fname and fname not in result and not os.path.isfile(resolve_contract_path(fname, outdir)):
                    rep.fail("contract", "result.json/outputs lack %r" % fname)

    # ---------------------------------------------------------------- svg checks
    facts = []
    for dirpath, dirnames, filenames in os.walk(outdir):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in sorted(filenames):
            if fn.lower().endswith(".svg"):
                full = os.path.join(dirpath, fn)
                try:
                    f = svg_facts(full)
                except Exception as exc:
                    rep.fail("svg", "%s: cannot parse (%s)" % (fn, exc))
                    continue
                facts.append(f)
                rel = os.path.relpath(full, outdir)
                if not f["size"]:
                    rep.warn("svg", "%s: no width/height or viewBox" % rel)
                if f["style_name"] != str(style.get("name")):
                    rep.warn("svg", "%s: data-style-name=%r (series %r)" % (rel, f["style_name"], style.get("name")))
                bad_fonts = set(f["fonts"]) - allowed_fonts(style)
                if bad_fonts:
                    rep.fail("svg", "%s: fonts outside the series stack: %s" % (rel, ", ".join(sorted(bad_fonts))))
                elif f["fonts"]:
                    rep.ok("svg", "%s: fonts from the series stack" % rel)
                bad_colors = set(f["colors"]) - allowed_colors(style)
                if bad_colors:
                    rep.fail("svg", "%s: colours outside the palette: %s" % (rel, ", ".join(sorted(bad_colors)[:8])))
                else:
                    rep.ok("svg", "%s: colours from the palette (%d used)" % (rel, len(f["colors"])))
                tokens = {round(float(v), 2) for v in style.get("strokes", {}).values()}
                bad_w = [w for w in f["widths"] if not any(abs(w - t) <= 0.05 for t in tokens)]
                if bad_w:
                    rep.warn("svg", "%s: stroke widths outside tokens: %s" % (rel, sorted(bad_w)[:6]))
                ext = [h for h in f["hrefs"] if h and not h.startswith(("data:", "#"))]
                if ext:
                    rep.fail("svg", "%s: external hrefs must be embedded: %s" % (rel, ext[:3]))
                ph = [t for t in f["texts"] if PLACEHOLDERS.search(t)]
                if ph:
                    rep.fail("svg", "%s: placeholder text: %s" % (rel, ph[:3]))
                if not f["texts"]:
                    rep.warn("svg", "%s: contains no text" % rel)

    # ---------------------------------------------------------------- content preservation
    if args.originals and os.path.isdir(args.originals):
        for f in facts:
            rel = os.path.relpath(f["path"], outdir)
            orig = os.path.join(args.originals, rel)
            if not os.path.isfile(orig):
                cand = [os.path.join(args.originals, n) for n in os.listdir(args.originals)
                        if os.path.splitext(n)[0] == os.path.splitext(rel)[0]]
                orig = cand[0] if cand else None
            if not orig:
                continue
            try:
                o = svg_facts(orig)
            except Exception as exc:
                rep.warn("content", "%s: original unreadable (%s)" % (rel, exc))
                continue
            missing = [t for t in set(o["texts"]) if t not in set(f["texts"])]
            if missing:
                rep.fail("content", "%s: text lost: %s" % (rel, missing[:3]))
            else:
                rep.ok("content", "%s: all %d original text strings kept" % (rel, len(set(o["texts"]))))
            if o["size"] and f["size"]:
                ar_o, ar_n = o["size"][0] / o["size"][1], f["size"][0] / f["size"][1]
                if (ar_o - 1) * (ar_n - 1) < 0 or not (0.9 <= ar_n / ar_o <= 1.1):
                    rep.fail("content", "%s: orientation/aspect changed (%.2f -> %.2f)" % (rel, ar_o, ar_n))
                else:
                    rep.ok("content", "%s: canvas orientation/aspect preserved" % rel)
            if o["nodes"]:
                if f["nodes"] == o["nodes"]:
                    rep.ok("content", "%s: object counts unchanged %s" % (rel, dict(o["nodes"])))
                else:
                    rep.fail("content", "%s: object counts changed %s -> %s" % (rel, dict(o["nodes"]), dict(f["nodes"])))

    # ---------------------------------------------------------------- series consistency
    if len(facts) > 1:
        font_sets = [tuple(sorted(f["fonts"])) for f in facts]
        if len(set(font_sets)) == 1:
            rep.ok("series", "all %d figures use the same font set" % len(facts))
        else:
            rep.warn("series", "font sets differ between figures: %s" % [list(x) for x in set(font_sets)][:3])
        sizes = Counter({w for f in facts for w in f["widths"]})
        rep.ok("series", "stroke widths across the series: %s" % sorted(sizes))

    # ---------------------------------------------------------------- object specification
    if walk and normalise_contract:
        def count_check(spec, facts_for_scope, scope_label):
            for entry in spec if isinstance(spec, list) else []:
                if not isinstance(entry, dict):
                    continue
                name = entry.get("type") or entry.get("object") or entry.get("name") or entry.get("对象")
                count = entry.get("count", entry.get("number", entry.get("数量", entry.get("n"))))
                if name is None or count is None:
                    continue
                try:
                    wanted = int(count)
                except (TypeError, ValueError):
                    continue
                canon = canon_object(name)
                total = sum(f["nodes"].get(canon, 0) for f in facts_for_scope)
                if wanted == total:
                    rep.ok("objects", "%s: %s depicted %d as specified" % (scope_label, name, total))
                else:
                    rep.fail("objects", "%s: %s should appear %d times, figures show %d" % (scope_label, name, wanted, total))

        spec, _, spec_path = walk(case, KEYS["objects"])
        if spec_path and not spec_path.startswith("figures"):
            count_check(spec, facts, "series")
        figs = walk(case, KEYS["figures"])[0]
        for fig in (figs if isinstance(figs, list) else []):
            if not isinstance(fig, dict):
                continue
            fig_spec = fig.get("objects") or fig.get("nodes") or fig.get("elements")
            if not isinstance(fig_spec, list) or not fig_spec:
                continue
            fid = fig.get("id") or fig.get("name") or fig.get("figure_id")
            target = None
            for item in items:
                if (item.get("name") or item.get("field")) == fid and contract_path(item):
                    target = os.path.abspath(resolve_contract_path(contract_path(item), outdir))
            if target is None and fid is not None:
                cands = [f["path"] for f in facts if os.path.splitext(os.path.basename(f["path"]))[0].lower().startswith(str(fid).lower())]
                target = cands[0] if cands else None
            if target is None:
                rep.warn("objects", "figure %s: no output SVG found to check its object counts" % fid)
                continue
            count_check(fig_spec, [f for f in facts if f["path"] == target], str(fid))

    counts = rep.counts()
    print("validation: %d PASS, %d WARN, %d FAIL" % (counts.get("PASS", 0), counts.get("WARN", 0), counts.get("FAIL", 0)))
    for it in rep.items:
        if it["level"] != "PASS":
            print("  [%s] %s: %s" % (it["level"], it["category"], it["message"]))
    if args.report:
        save_json(args.report, {"summary": dict(counts), "items": rep.items})
    return 0 if (args.no_fail or not counts.get("FAIL")) else 1


if __name__ == "__main__":
    sys.exit(main())
