#!/usr/bin/env python3
"""restyle_svg.py - apply the series style to an existing SVG without changing its content.

Usage:
  python3 restyle_svg.py IN.svg OUT.svg --style style.json
         [--color-map color_map.json] [--map assets_map.json] [--asset-base DIR]
         [--swap-icons] [--report report.json] [--dry-run]

What is changed (presentation only):
  colours      fill / stroke / stop-color / flood-color / lighting-color / color,
               inline style="..." and <style> CSS blocks -> palette roles
  fonts        font-family -> the series stack; font-size -> title/label/caption/unit;
               font-weight -> 400 or 700
  strokes      stroke-width -> the series stroke tokens
  icons        only with --swap-icons AND a registered asset for that object: the group
               carrying data-object="<type>" (or an id/class naming the object) gets the
               canonical icon fitted to the group's bounding box (one icon per group)
  images       <image> elements that depict a mapped object get the registered asset

What is never changed: text content, element count (one icon replaces one group's
children, so the depicted object count is preserved), positions, viewBox, width, height.
Exit code 0 on success (also for --dry-run), 1 when the input cannot be read.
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
from common import (canon_object, delta_e, estimate_bbox, fmt, font_stack, href_of, icon_svg_group, identify_object,  # noqa: E402
                    lightness, load_assets_map, load_json, local, parse_color, parse_svg, q, role_distance,
                    saturation, save_json, write_svg)

COLOR_ATTRS = {"fill", "stroke", "stop-color", "flood-color", "lighting-color", "color"}
ROLES = ["primary", "secondary", "accent", "highlight", "success", "purple", "teal", "indigo", "brown", "pink"]
NUM = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"


def parse_len(value, default=16.0):
    """font-size / length -> px."""
    m = re.match(r"^\s*(" + NUM + r")\s*(px|pt|em|rem|%)?", str(value))
    if not m:
        return default
    v = float(m.group(1))
    unit = (m.group(2) or "px").lower()
    if unit == "pt":
        return v * 4 / 3
    if unit in ("em", "rem"):
        return v * 16
    if unit == "%":
        return v / 100 * 16
    return v


class Restyler:
    def __init__(self, style, color_map, assets_map, asset_base, swap_icons, dry_run):
        self.style = style
        self.palette = style.get("palette", {})
        self.family = font_stack(style)
        typo = style.get("typography", {})
        self.sizes = sorted([(typo.get("title_size", 18), "title"), (typo.get("label_size", 12), "label"),
                             (typo.get("caption_size", 10), "caption"), (typo.get("unit_size", 9), "unit")])
        self.widths = sorted(set(float(v) for v in style.get("strokes", {}).values()))
        self.explicit = {k.upper(): v for k, v in (color_map or {}).items()}
        self.auto = {}
        self.taken = {}
        self.preserve = set(c.upper() for c in style.get("preserve_colors", []) if c)
        self.assets_map = assets_map
        self.asset_base = asset_base
        self.swap_icons = swap_icons
        self.dry_run = dry_run
        self.report = {"input": None, "fonts_replaced": Counter(), "colors_mapped": {}, "colors_preserved": [],
                       "font_sizes_snapped": 0, "stroke_widths_snapped": 0, "icons_swapped": [],
                       "images_replaced": [], "warnings": []}

    # ---- colours
    def map_color(self, hex_color: str):
        up = hex_color.upper()
        if up in self.preserve:
            self.report["colors_preserved"].append(up)
            return hex_color
        if up in self.explicit:
            new = self.explicit[up].upper()
            if new != up:
                self.report["colors_mapped"][up] = new
            return new
        if up in self.auto:
            return self.auto[up]
        s, l = saturation(up), lightness(up)
        if l > 0.95 and s < 0.08:
            target = "background"
        elif l < 0.45 and s < 0.2:
            target = "text"
        elif s < 0.14:
            target = "muted" if l > 0.6 else "outline"
        else:
            target = None
            for role in sorted(ROLES, key=lambda r: role_distance(up, self.palette.get(r, "#000000"))):
                if role not in self.taken or self._dist(self.taken[role], up) < 12:
                    target = role
                    break
            if target is None:
                self.report["warnings"].append("colour %s kept (no free palette role)" % up)
                self.auto[up] = up
                return up
            self.taken[target] = up
        new = (self.palette.get(target) or up).upper()
        self.auto[up] = new
        if new != up:
            self.report["colors_mapped"][up] = new
        return new

    @staticmethod
    def _dist(a, b):
        from common import delta_e
        try:
            return delta_e(a, b)
        except Exception:
            return 999.0

    def map_color_value(self, value: str):
        """Map a CSS colour value; alpha in rgba() is kept."""
        m = re.match(r"^\s*rgba?\(\s*([^)]+)\)\s*$", str(value), re.I)
        if m:
            parts = [p.strip() for p in m.group(1).split(",")]
            base = parse_color("rgb(%s)" % ",".join(parts[:3]))
            if base is None:
                return value
            new = self.map_color(base)
            if len(parts) == 4:
                return "rgba(%d,%d,%d,%s)" % (int(new[1:3], 16), int(new[3:5], 16), int(new[5:7], 16), parts[3])
            return new.lower()
        c = parse_color(value)
        if c is None:
            return value
        return self.map_color(c)

    # ---- sizes / widths / weights
    def snap_size(self, px: float) -> float:
        for value, _role in reversed(self.sizes):
            if px >= value * 0.85:
                return float(value)
        return float(self.sizes[0][0])

    def snap_width(self, w: float) -> float:
        return min(self.widths, key=lambda t: abs(t - w))

    @staticmethod
    def snap_weight(w: str) -> str:
        try:
            n = float(str(w).strip())
        except ValueError:
            wl = str(w).strip().lower()
            return "700" if wl in ("bold", "bolder") else "400"
        return "700" if n >= 600 else "400"

    # ---- CSS text
    def rewrite_css(self, css: str) -> str:
        fam = self.family.replace("\\", "\\\\")
        css = re.sub(r"font-family\s*:\s*[^;}\"']+", "font-family: %s" % fam, css)
        css = re.sub(r"font-size\s*:\s*(" + NUM + r")\s*(px|pt|em|rem|%)?",
                     lambda m: "font-size: %gpx" % self.snap_size(parse_len(m.group(1) + (m.group(2) or ""))), css)
        css = re.sub(r"stroke-width\s*:\s*(" + NUM + r")\s*(px)?",
                     lambda m: "stroke-width: %g" % self.snap_width(float(m.group(1))), css)
        css = re.sub(r"(?<![-\w])(fill|stroke|color|stop-color|flood-color|lighting-color)\s*:\s*(#[0-9a-fA-F]{3,8}|rgba?\([^)]*\))",
                     lambda m: "%s: %s" % (m.group(1), self.map_color_value(m.group(2))), css)
        return css

    # ---- geometry for icon swap
    def bbox(self, group):
        """Approximate bounding box of a group in the group's own coordinate system."""
        return estimate_bbox(group)

    def object_of(self, el):
        return identify_object(el, (self.assets_map.get("objects") or {}).keys())

    def maybe_swap(self, el, depth=0):
        if not self.swap_icons or local(el.tag) not in ("g", "a", "symbol"):
            return
        obj = self.object_of(el)
        if not obj:
            return
        entry = (self.assets_map.get("objects") or {}).get(obj)
        if not entry or not entry.get("asset"):
            return  # only replace with a registered (case-provided or generated) asset
        box = self.bbox(el)
        if not box or box[2] - box[0] < 1 or box[3] - box[1] < 1:
            self.report["warnings"].append("object %s: bounding box unknown, icon not swapped" % obj)
            return
        x0, y0, x1, y1 = box
        size = min(x1 - x0, y1 - y0) * (1 - float(self.style.get("shapes", {}).get("icon_padding", 0.08)))
        icon = icon_svg_group(obj, self.style, self.assets_map, self.asset_base, (x0 + x1) / 2, (y0 + y1) / 2, size)
        for child in list(el):
            el.remove(child)
        el.append(icon)
        el.set("data-object", obj)
        el.set("data-swapped", "1")
        self.report["icons_swapped"].append({"object": obj, "bbox": [round(v, 1) for v in box]})

    def maybe_replace_image(self, el):
        if local(el.tag) != "image":
            return
        obj = self.object_of(el)
        if not obj:
            href = href_of(el) or ""
            stem = re.sub(r"\.[a-z0-9]+$", "", os.path.basename(href.split("?")[0])).lower()
            obj = canon_object(stem) if stem and canon_object(stem) != "generic" else None
        if not obj:
            return
        entry = (self.assets_map.get("objects") or {}).get(obj)
        if not entry or not entry.get("asset"):
            return
        from common import data_uri, resolve_asset
        kind, path = resolve_asset(obj, self.assets_map, self.asset_base)
        if kind != "png":
            return  # vector assets cannot be placed through <image> without rasterising
        href = href_of(el) or ""
        if href.startswith("data:") and href == data_uri(path):
            return
        for key in ("{%s}href" % "http://www.w3.org/1999/xlink", "href"):
            if key in el.attrib:
                el.set(key, data_uri(path))
        if "href" not in el.attrib and "{http://www.w3.org/1999/xlink}href" not in el.attrib:
            el.set("href", data_uri(path))
        el.set("preserveAspectRatio", "xMidYMid meet")
        el.set("data-object", obj)
        self.report["images_replaced"].append({"object": obj, "asset": os.path.basename(path)})

    # ---- main pass
    def run(self, root):
        self.parent = {child: parent for parent in root.iter() for child in parent}
        swapped = set()
        for el in list(root.iter()):
            if any(anc in swapped for anc in self._ancestors(el)):
                continue
            tag = local(el.tag)
            if tag == "style" and el.text:
                el.text = self.rewrite_css(el.text)
            for attr in list(el.attrib):
                lk = local(attr)
                val = el.attrib[attr]
                if lk in COLOR_ATTRS:
                    new = self.map_color_value(val)
                    if new != val:
                        el.set(attr, new)
                elif lk == "font-family" and val:
                    if val != self.family:
                        self.report["fonts_replaced"][val.split(",")[0].strip()] += 1
                        el.set(attr, self.family)
                elif lk == "font-size":
                    new = self.snap_size(parse_len(val))
                    if abs(new - parse_len(val)) > 0.01:
                        self.report["font_sizes_snapped"] += 1
                    el.set(attr, "%gpx" % new)
                elif lk == "font-weight":
                    el.set(attr, self.snap_weight(val))
                elif lk == "stroke-width":
                    try:
                        new = self.snap_width(float(str(val).replace("px", "")))
                        if abs(new - float(str(val).replace("px", ""))) > 0.01:
                            self.report["stroke_widths_snapped"] += 1
                        el.set(attr, "%g" % new)
                    except ValueError:
                        pass
                elif lk == "style" and val:
                    new = self.rewrite_css(val)
                    if new != val:
                        el.set(attr, new)
            if tag == "text":
                has_family = "font-family" in el.attrib or re.search(r"font-family\s*:", el.attrib.get("style", ""))
                if not has_family:
                    el.set("font-family", self.family)
            self.maybe_replace_image(el)
            before = len(self.report["icons_swapped"])
            self.maybe_swap(el)
            if len(self.report["icons_swapped"]) > before:
                swapped.add(el)
        root.set("data-style-name", str(self.style.get("name", "series")))
        root.set("data-style-version", str(self.style.get("version", "1.0")))

    def _ancestors(self, el):
        node = self.parent.get(el)
        while node is not None:
            yield node
            node = self.parent.get(node)

    def extract_assets(self, out_dir, map_path, source_name):
        """Export every top-level object group of this figure as a standalone SVG asset.

        Used on the reference figure of a series when the case provides no assets: its depiction of
        each object type becomes the registered (reusable) asset, so the other figures can be
        brought to the same glyph with --swap-icons. Existing (case-provided) entries win.
        """
        import copy
        os.makedirs(out_dir, exist_ok=True)
        self.parent = {child: parent for parent in self.root.iter() for child in parent}  # tree changed after swaps
        objects = self.assets_map.setdefault("objects", {})
        names = list(objects.keys())
        extracted = []
        for el in list(self.root.iter()):
            obj = identify_object(el, names)
            if not obj or any(identify_object(a, names) for a in self._ancestors(el)):
                continue
            if (objects.get(obj) or {}).get("asset"):
                continue  # a registered (case-provided or generated) asset is already canonical
            box = estimate_bbox(el)
            if not box or box[2] - box[0] < 1 or box[3] - box[1] < 1:
                continue
            x0, y0, x1, y1 = box
            svg = ET.Element(q("svg"), {
                "viewBox": "%s %s %s %s" % (fmt(x0), fmt(y0), fmt(x1 - x0), fmt(y1 - y0)),
                "width": fmt(x1 - x0), "height": fmt(y1 - y0), "data-extracted-from": source_name, "data-object": obj,
            })
            for child in el:
                svg.append(copy.deepcopy(child))
            path = os.path.join(out_dir, obj + ".svg")
            write_svg(svg, path)
            rel = os.path.relpath(path, os.path.dirname(os.path.abspath(map_path))) if map_path else path
            objects[obj] = {"asset": rel.replace("\\", "/"), "source": "extracted", "from": source_name}
            extracted.append(obj)
        if map_path:
            save_json(map_path, self.assets_map)
        return extracted


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("output")
    ap.add_argument("--style", required=True)
    ap.add_argument("--color-map")
    ap.add_argument("--map", help="assets_map.json to read (any common shape is normalised)")
    ap.add_argument("--map-out", help="where to write the normalised map (plus extracted assets); default: only with --extract-assets, then --map must be a working copy")
    ap.add_argument("--asset-base", default=".", help="directory that relative asset paths resolve against")
    ap.add_argument("--swap-icons", action="store_true")
    ap.add_argument("--extract-assets", metavar="DIR", help="export each object group as DIR/<type>.svg and register it in --map")
    ap.add_argument("--report")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    style = load_json(args.style)
    color_map = (load_json(args.color_map) or {}).get("mapping", {}) if args.color_map else {}
    assets_map = load_assets_map(args.map) if args.map else {"objects": {}}
    try:
        root = parse_svg(args.input)
    except Exception as exc:
        print("ERROR: cannot parse %s: %s" % (args.input, exc))
        return 1

    r = Restyler(style, color_map, assets_map, args.asset_base, args.swap_icons, args.dry_run)
    r.report["input"] = os.path.abspath(args.input)
    r.root = root
    r.run(root)
    extracted = []
    map_out = args.map_out or (args.map if args.extract_assets else None)
    if map_out:
        save_json(map_out, assets_map)  # normalised copy of whatever was read
    if args.extract_assets:
        extracted = r.extract_assets(args.extract_assets, map_out, os.path.basename(args.input))
        r.report["assets_extracted"] = extracted

    if not args.dry_run:
        write_svg(root, args.output)
    rep = r.report
    rep["fonts_replaced"] = dict(rep["fonts_replaced"])
    print("%s %s" % ("checked" if args.dry_run else "written", os.path.abspath(args.output) if not args.dry_run else args.input))
    print("  fonts replaced      : %s" % (", ".join(rep["fonts_replaced"]) or "none"))
    print("  colours mapped      : %d  (preserved: %d)" % (len(rep["colors_mapped"]), len(set(rep["colors_preserved"]))))
    for old, new in sorted(rep["colors_mapped"].items())[:12]:
        print("      %s -> %s" % (old, new))
    if len(rep["colors_mapped"]) > 12:
        print("      … %d more" % (len(rep["colors_mapped"]) - 12))
    print("  font sizes snapped  : %d" % rep["font_sizes_snapped"])
    print("  stroke widths snapped: %d" % rep["stroke_widths_snapped"])
    print("  icons swapped       : %d %s" % (len(rep["icons_swapped"]), [i["object"] for i in rep["icons_swapped"]]))
    if args.extract_assets:
        print("  assets extracted    : %d %s -> %s" % (len(extracted), extracted, args.extract_assets))
    print("  images replaced     : %d" % len(rep["images_replaced"]))
    for w in rep["warnings"]:
        print("  warning: %s" % w)
    if args.report:
        save_json(args.report, rep)
    return 0


if __name__ == "__main__":
    sys.exit(main())
