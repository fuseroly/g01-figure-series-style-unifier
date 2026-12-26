#!/usr/bin/env python3
"""inspect_case.py - read a case.json without assuming its schema.

Usage:
  python3 inspect_case.py /input/case.json [--task-md /input/task.md] [--save case_summary.json] [--full]

Prints a normalised summary (case_id, output_contract, figures, assets, style,
object specification) and lists every top-level key that was NOT understood, so
the agent reads those parts of the raw JSON itself. Nothing is invented: missing
information is printed as UNRESOLVED.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import load_json, read_text, save_json  # noqa: E402

KEYS = {
    "case_id": ["case_id", "caseid", "case", "id"],
    "output_contract": ["output_contract", "outputcontract", "contract", "outputs", "deliverables",
                        "required_outputs", "expected_outputs", "expected_artifacts", "result_schema",
                        "result_contract", "交付要求", "输出要求"],
    "figures": ["figures", "figure_series", "series", "existing_figures", "current_figures", "panels",
                "图稿", "images", "figure_list"],
    "assets": ["assets", "materials", "asset_library", "available_assets", "resources", "素材", "asset_list"],
    "style": ["style", "style_reference", "style_rules", "reference_style", "visual_style", "style_guide",
              "样式", "风格", "visual_rules", "design_tokens"],
    "objects": ["objects", "object_types", "entities", "nodes", "object_specs", "object_list", "对象", "元素"],
    "task": ["task", "instruction", "instructions", "description", "prompt", "requirements", "要求", "任务"],
    "reference_images": ["reference_images", "reference_image", "style_reference_image", "style_images",
                         "reference", "参考图", "references"],
}

NEW_RE = re.compile(r"new|add|create|generate|compose|draw|新增|添加|绘制|生成|补充", re.I)
REPLACE_RE = re.compile(r"replace|substitute|swap|重绘|替换|更换", re.I)
RESTYLE_RE = re.compile(r"restyle|unify|update|keep|preserve|existing|retouch|统一|保留|现有|修改|调整", re.I)


def walk(obj, names, depth=0, max_depth=8, path=""):
    """Depth-first search for the first key matching `names` (case-insensitive).

    Returns (value, key, path) where path shows where the key was found, e.g. "figures[0].objects".
    """
    if depth > max_depth:
        return None, None, None
    if isinstance(obj, dict):
        lowered = {str(k).lower().replace("-", "_"): k for k in obj.keys()}
        for name in names:
            key = lowered.get(name.lower())
            if key is not None:
                return obj[key], key, (path + "." if path else "") + str(key)
        for key, value in obj.items():
            if isinstance(value, (dict, list)):
                found, fkey, fpath = walk(value, names, depth + 1, max_depth, (path + "." if path else "") + str(key))
                if found is not None:
                    return found, fkey, fpath
    elif isinstance(obj, list):
        for index, value in enumerate(obj):
            if isinstance(value, (dict, list)):
                found, fkey, fpath = walk(value, names, depth + 1, max_depth, "%s[%d]" % (path, index))
                if found is not None:
                    return found, fkey, fpath
    return None, None, None


def guess_role(entry) -> str:
    if isinstance(entry, str):
        return "UNRESOLVED"
    for key in ("action", "role", "operation", "task", "mode", "status", "type", "kind", "change", "处理", "操作"):
        if key in entry and isinstance(entry[key], str):
            value = entry[key]
            if NEW_RE.search(value) and not REPLACE_RE.search(value):
                return "new"
            if REPLACE_RE.search(value):
                return "replace"
            if RESTYLE_RE.search(value):
                return "restyle/keep"
    text = json.dumps(entry, ensure_ascii=False)
    if REPLACE_RE.search(text) and "replace" in text.lower():
        return "replace?"
    if NEW_RE.search(text):
        return "new?"
    return "UNRESOLVED"


def first_of(entry, keys, default=None):
    if not isinstance(entry, dict):
        return default
    lowered = {str(k).lower(): v for k, v in entry.items()}
    for key in keys:
        if key in lowered and lowered[key] not in (None, "", []):
            return lowered[key]
    return default


def norm_text(value):
    return re.sub(r"\s+", " ", str(value).replace("\u200b", "")).strip()


def preview(value, limit=160) -> str:
    text = json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value
    text = text.replace("\n", " ")
    return text if len(text) <= limit else text[:limit] + " …"


def normalise_contract(contract):
    items = []
    if contract is None:
        return items
    if isinstance(contract, dict):
        for name, spec in contract.items():
            if isinstance(spec, dict):
                item = dict(spec)
                item.setdefault("name", name)
            else:
                item = {"name": name, "description": spec}
            items.append(item)
    elif isinstance(contract, list):
        for spec in contract:
            if isinstance(spec, dict):
                items.append(dict(spec))
            else:
                items.append({"name": str(spec), "description": str(spec)})
    elif isinstance(contract, str):
        items.append({"description": contract})
    return items


def contract_path(item) -> str:
    for key in ("path", "file", "filename", "output_path", "location", "路径"):
        if key in item and isinstance(item[key], str):
            return item[key]
    return ""


def svg_to_layout(svg_path):
    """Draft a compose_svg.py layout from an existing SVG: canvas, object icons with labels, texts, arrows.

    Positions come from element coordinates (transforms of text elements are not resolved), so the
    result is a starting point that the agent adjusts against the case description.
    """
    from common import estimate_bbox, identify_object, local, parse_svg
    root = parse_svg(svg_path)
    parent = {c: p for p in root.iter() for c in p}

    def has_object_ancestor(el):
        node = parent.get(el)
        while node is not None:
            if node.get("data-object") or identify_object(node):
                return True
            node = parent.get(node)
        return False

    def num(value, default=0.0):
        try:
            return float(re.sub(r"[^0-9.\-]", "", str(value)) or default)
        except ValueError:
            return default

    width, height = num(root.get("width"), 0), num(root.get("height"), 0)
    vb = root.get("viewBox")
    if not (width and height) and vb:
        parts = [float(v) for v in vb.replace(",", " ").split()]
        if len(parts) == 4:
            width, height = parts[2], parts[3]
    canvas = {"width": round(width or 1200), "height": round(height or 800)}

    def group_bbox_global(g):
        """Bounding box of a group in canvas coordinates (group and ancestor transforms applied)."""
        from common import apply_transform, estimate_bbox
        box = estimate_bbox(g)
        if not box:
            return None
        pts = [(box[0], box[1]), (box[2], box[3])]
        chain, node = [], g
        while node is not None:
            if node.get("transform"):
                chain.append(node.get("transform"))
            node = parent.get(node)
        for tr in reversed(chain):
            pts = apply_transform(pts, tr)
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return min(xs), min(ys), max(xs), max(ys)

    elements, used_texts = [], set()
    groups = [el for el in root.iter() if identify_object(el) and not has_object_ancestor(el)]
    for g in groups:
        box = group_bbox_global(g)
        if not box:
            continue
        x0, y0, x1, y1 = box
        cx, cy, size = (x0 + x1) / 2, (y0 + y1) / 2, max(x1 - x0, y1 - y0)
        for t in g.iter():
            used_texts.add(t)
        label, best = None, None
        for t in root.iter():
            if local(t.tag) != "text" or t in used_texts:
                continue
            tx, ty = num(t.get("x")), num(t.get("y"))
            if abs(tx - cx) <= max(size, 60) and -size * 0.2 <= ty - y1 <= size * 1.2:
                dist = abs(tx - cx) + abs(ty - y1)
                if best is None or dist < best[0]:
                    best = (dist, t)
        if best is not None:
            label = norm_text("".join(best[1].itertext()))
            used_texts.add(best[1])
        elements.append({"type": "icon", "object": identify_object(g), "x": round(cx), "y": round(cy), "size": round(size),
                         "label": label, "label_pos": "bottom" if label else "none"})

    texts = [t for t in root.iter() if local(t.tag) == "text" and t not in used_texts and norm_text("".join(t.itertext()))]
    title, texts_out = None, []
    for t in texts:
        size = num(t.get("font-size"), 12)
        role = "title" if size >= 15 else ("label" if size >= 11 else "caption")
        item = {"type": "text", "role": role, "x": round(num(t.get("x"))), "y": round(num(t.get("y"))),
                "text": norm_text("".join(t.itertext())), "align": {"middle": "middle", "end": "end"}.get(t.get("text-anchor", ""), "start")}
        if role == "title" and title is None:
            title = {"text": item["text"], "x": item["x"], "y": item["y"], "align": item["align"]}
        else:
            texts_out.append(item)

    arrows = []
    for el in root.iter():
        tag = local(el.tag)
        if tag == "line" and (el.get("marker-end") or el.get("marker-start")):
            arrows.append({"type": "arrow", "from": [round(num(el.get("x1"))), round(num(el.get("y1")))],
                           "to": [round(num(el.get("x2"))), round(num(el.get("y2")))]})
        elif tag == "path" and el.get("marker-end"):
            nums = [float(v) for v in re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)", el.get("d", ""))]
            if len(nums) >= 4 and el.get("d", "").strip().lower().startswith("m"):
                arrows.append({"type": "arrow", "from": [round(nums[0]), round(nums[1])], "to": [round(nums[-2]), round(nums[-1])]})

    layout = {"canvas": canvas, "draft": True,
              "note": "Draft exported from %s by inspect_case.py --svg-to-layout: object positions are bounding-box centres, "
                      "text positions ignore transforms. Adjust objects, labels and arrows to the case description; "
                      "keep canvas aspect and object counts." % os.path.basename(svg_path),
              "elements": texts_out + arrows + elements}
    if title:
        layout["title"] = title
    return layout


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("case_json", nargs="?", help="/input/case.json (omit when using --svg-to-layout)")
    ap.add_argument("--task-md", help="optional task.md with extra instructions")
    ap.add_argument("--save", help="write a normalised summary JSON here")
    ap.add_argument("--full", action="store_true", help="also print the raw JSON")
    ap.add_argument("--svg-to-layout", metavar="SVG", help="export a layout.json draft from an existing SVG figure")
    ap.add_argument("--layout-out", help="where to write the layout draft (default: print only)")
    ap.add_argument("--list-inputs", metavar="DIR", help="list every file under the case input directory (e.g. /input)")
    ap.add_argument("--terms", metavar="CSV", help="print a terminology table (terms.csv) that labels must follow")
    args = ap.parse_args()

    if args.list_inputs:
        base = os.path.abspath(args.list_inputs)
        rows = []
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(d for d in dirnames if d not in ("__pycache__", ".git"))
            for fn in sorted(filenames):
                full = os.path.join(dirpath, fn)
                rows.append((os.path.relpath(full, base).replace("\\", "/"), os.path.getsize(full)))
        print("input files under %s: %d" % (base, len(rows)))
        for rel, size in rows:
            print("  %-60s %8d bytes" % (rel, size))
        return 0
    if args.terms:
        import csv
        with open(args.terms, "r", encoding="utf-8-sig", newline="") as fh:
            for i, row in enumerate(csv.reader(fh)):
                print("  " + " | ".join(row))
                if i >= 60:
                    print("  …")
                    break
        print("  (use these exact term strings for object labels in every figure of the series)")
        return 0

    if args.svg_to_layout:
        layout = svg_to_layout(args.svg_to_layout)
        text = json.dumps(layout, ensure_ascii=False, indent=2)
        if args.layout_out:
            save_json(args.layout_out, layout)
            print("layout draft written: %s" % os.path.abspath(args.layout_out))
        else:
            print(text)
        kinds = Counter(e["type"] for e in layout["elements"])
        print("  canvas %dx%d, elements: %s" % (layout["canvas"]["width"], layout["canvas"]["height"], dict(kinds)))
        return 0
    if not args.case_json:
        ap.error("case_json is required unless --svg-to-layout is used")

    case = load_json(args.case_json)
    print("== case file: %s" % os.path.abspath(args.case_json))
    if not isinstance(case, dict):
        print("WARNING: top-level JSON is %s, not an object" % type(case).__name__)

    top_keys = list(case.keys()) if isinstance(case, dict) else []
    found = {}
    for label, names in KEYS.items():
        found[label] = walk(case, names)

    summary = {"case_file": os.path.abspath(args.case_json), "top_level_keys": top_keys}

    case_id, key, kpath = found["case_id"]
    summary["case_id"] = case_id
    print("\n[case_id] %s  (at: %s)" % (case_id, kpath or "UNRESOLVED"))

    # ---- output contract
    contract, key, kpath = found["output_contract"]
    items = normalise_contract(contract)
    summary["contract_key"] = kpath
    summary["contract_items"] = items
    print("\n[output_contract] at=%s items=%d" % (kpath or "UNRESOLVED", len(items)))
    for i, item in enumerate(items, 1):
        req = item.get("required", item.get("mandatory", "?"))
        print("  %d. name=%s path=%s type=%s required=%s" % (
            i, item.get("name", item.get("field", "-")), contract_path(item) or "-",
            item.get("type", item.get("format", "-")), req))
        desc = item.get("description") or item.get("desc")
        if desc:
            print("     %s" % preview(desc, 200))
        for extra in ("fields", "schema", "properties", "enum", "allowed_values"):
            if extra in item:
                print("     %s: %s" % (extra, preview(item[extra], 300)))
    if not items:
        print("  UNRESOLVED: read the raw case JSON and task.md to find what must be delivered.")

    # ---- figures
    figures, key, kpath = found["figures"]
    fig_list = figures if isinstance(figures, list) else ([figures] if figures else [])
    summary["figures_key"] = kpath
    norm_figs = []
    print("\n[figures] at=%s count=%d" % (kpath or "UNRESOLVED", len(fig_list)))
    for i, fig in enumerate(fig_list, 1):
        if isinstance(fig, dict):
            fid = first_of(fig, ["id", "figure_id", "name", "index", "编号", "名称"], i)
            path = first_of(fig, ["file", "path", "source", "svg", "png", "image", "文件", "路径"])
            role = guess_role(fig)
            objects = first_of(fig, ["objects", "nodes", "elements", "entities", "对象", "节点"], None)
            n_obj = len(objects) if isinstance(objects, (list, dict)) else (objects if isinstance(objects, int) else "?")
            labels = first_of(fig, ["labels", "texts", "text", "caption", "title", "description", "desc"], None)
            norm_figs.append({"index": i, "id": fid, "path": path, "role": role,
                              "objects": objects, "keys": list(fig.keys())})
            print("  %d. id=%s file=%s role=%s objects=%s" % (i, fid, path or "-", role, n_obj))
            print("     keys: %s" % ", ".join(map(str, fig.keys())))
            if labels:
                print("     labels/description: %s" % preview(labels, 240))
            if objects is not None:
                print("     objects: %s" % preview(objects, 300))
        else:
            norm_figs.append({"index": i, "raw": fig})
            print("  %d. %s" % (i, preview(fig)))
    summary["figures"] = norm_figs

    # ---- assets
    assets, key, kpath = found["assets"]
    asset_list = assets if isinstance(assets, list) else ([assets] if assets else [])
    summary["assets_key"] = kpath
    summary["assets"] = assets
    print("\n[assets] at=%s count=%d" % (kpath or "UNRESOLVED", len(asset_list)))
    for a in asset_list:
        if isinstance(a, dict):
            print("  - %s | object/type=%s | %s" % (
                first_of(a, ["file", "path", "name", "id", "文件", "名称"], "-"),
                first_of(a, ["object", "type", "object_type", "for", "applies_to", "对象", "类型"], "-"),
                preview({k: v for k, v in a.items() if k not in ("file", "path", "name", "id")}, 200)))
        else:
            print("  - %s" % preview(a))

    # ---- style
    style, key, kpath = found["style"]
    summary["style_key"] = kpath
    summary["style"] = style
    print("\n[style] at=%s" % (kpath or "UNRESOLVED"))
    if style is not None:
        print("  %s" % preview(style, 1200))
    refs, key, kpath = found["reference_images"]
    summary["reference_images_key"] = kpath
    summary["reference_images"] = refs
    print("[reference_images] at=%s" % (kpath or "UNRESOLVED"))
    if refs is not None:
        print("  %s" % preview(refs, 600))

    # ---- objects spec
    objects, key, kpath = found["objects"]
    summary["objects_key"] = kpath
    summary["objects"] = objects
    print("\n[objects spec] at=%s%s" % (kpath or "UNRESOLVED", "  (nested inside a figure: counts are per figure)" if kpath and kpath.startswith("figures") else ""))
    if objects is not None:
        print("  %s" % preview(objects, 1200))

    # ---- task text
    task, key, kpath = found["task"]
    print("\n[task text in case] at=%s" % (kpath or "UNRESOLVED"))
    if task is not None:
        print("  %s" % preview(task, 800))
    if args.task_md and os.path.exists(args.task_md):
        print("\n[task.md] %s (%d bytes)" % (args.task_md, os.path.getsize(args.task_md)))
        text = read_text(args.task_md)
        heads = [line.strip() for line in text.splitlines() if line.strip().startswith("#")][:40]
        print("  headings: %s" % " | ".join(heads))
        summary["task_md"] = os.path.abspath(args.task_md)

    # ---- anything not understood
    understood = {v[1] for v in found.values() if v[1]} | {"case_id", "id"}
    unknown = [k for k in top_keys if k not in understood]
    summary["unresolved_keys"] = unknown
    print("\n[unresolved top-level keys - read these in the raw JSON] %s" % (unknown or "none"))

    if args.full:
        print("\n[raw case JSON]\n%s" % json.dumps(case, ensure_ascii=False, indent=2))

    if args.save:
        save_json(args.save, summary)
        print("\n[saved] %s" % os.path.abspath(args.save))
    return 0


if __name__ == "__main__":
    sys.exit(main())
