#!/usr/bin/env python3
"""compose_svg.py - build a new (or replacement) figure as editable SVG from a small layout JSON.

Usage:
  python3 compose_svg.py layout.json OUT.svg --style style.json [--map assets_map.json] [--asset-base DIR] [--report layout_report.json]

layout.json (all coordinates in px on the canvas; see references/svg-figure-patterns.md):
{
  "canvas": {"width": 1200, "height": 800},
  "title":   {"text": "Figure 3", "x": 600, "y": 44},
  "elements": [
    {"type": "panel", "id": "p1", "x": 80, "y": 120, "width": 320, "height": 480, "role": "primary", "label": "Stage 1"},
    {"type": "icon",  "id": "e1", "object": "cell", "x": 200, "y": 260, "size": 120, "label": "HeLa cells", "label_pos": "bottom"},
    {"type": "text",  "role": "label", "x": 200, "y": 380, "text": "48 h", "align": "middle"},
    {"type": "arrow", "from_id": "e1", "to_id": "e2", "label": "transfect", "kind": "straight"},
    {"type": "arrow", "from": [100, 500], "to": [300, 500], "dash": true},
    {"type": "legend", "x": 900, "y": 140, "items": [{"object": "cell", "label": "Cell"}, {"swatch": "primary", "label": "Group A"}]}
  ]
}
Rules enforced here: every glyph comes from the shared style (fonts, palette, strokes,
arrowhead) and from the registered asset map; icons carry data-object / data-node so the
validator can count objects; text stays real <text> (editable). Scientific content
(node counts, labels, orientation) is the author's responsibility and is checked by
validate_outputs.py against the case specification.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter

from xml.etree import ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (SVG_NS, XLINK_NS, canon_object, escape_xml, fmt, font_stack, icon_svg_group, load_assets_map,  # noqa: E402
                    load_json, measure_text, object_color, q, save_json, write_svg)

ROLE_SIZES = {"title": "title_size", "label": "label_size", "caption": "caption_size", "unit": "unit_size"}


class Composer:
    def __init__(self, layout, style, assets_map, asset_base):
        self.layout = layout
        self.style = style
        self.typo = style.get("typography", {})
        self.palette = style.get("palette", {})
        self.strokes = style.get("strokes", {})
        self.shapes = style.get("shapes", {})
        self.assets_map = assets_map
        self.asset_base = asset_base
        self.family = font_stack(style)
        canvas = layout.get("canvas") or style.get("layout", {}).get("canvas") or {"width": 1200, "height": 800}
        self.width, self.height = float(canvas.get("width", 1200)), float(canvas.get("height", 800))
        self.nodes = Counter()
        self.texts = []
        self.warnings = []
        self.centers = {}

    def size(self, role):
        return float(self.typo.get(ROLE_SIZES.get(role, "label_size"), 12))

    def color(self, role, default="text"):
        if isinstance(role, str) and role.startswith("#"):
            return role
        return self.palette.get(role, self.palette.get(default, "#1F2937"))

    # ---- text
    def text_el(self, parent, x, y, text, role="label", align=None, weight="regular", color=None, halo=True, max_width=None):
        size = self.size(role)
        font_size = size
        if max_width:
            w = measure_text(text, size)
            if w > max_width and w > 0:
                font_size = max(self.size("unit"), size * max_width / w)
        el = ET.SubElement(parent, q("text"), {
            "x": fmt(x), "y": fmt(y), "font-family": self.family, "font-size": fmt(font_size),
            "fill": self.color(color, "text") if color else self.typo.get("fill", self.palette.get("text", "#1F2937")),
            "font-weight": str(self.typo.get("weight_bold" if weight == "bold" else "weight_regular", 700 if weight == "bold" else 400)),
            "data-role": role,
        })
        if align:
            el.set("text-anchor", {"start": "start", "middle": "middle", "center": "middle", "end": "end"}[align])
        if halo:
            bg = self.palette.get("background", "#FFFFFF")
            el.set("paint-order", "stroke")
            el.set("stroke", bg)
            el.set("stroke-width", "3")
            el.set("stroke-linejoin", "round")
        lines = str(text).split("\n")
        el.text = lines[0]
        for extra in lines[1:]:
            ET.SubElement(el, q("tspan"), {"x": fmt(x), "dy": "%g" % (font_size * 1.25)}).text = extra
        self.texts.append(str(text))
        return el

    # ---- geometry helpers
    def anchor(self, ident, toward):
        cx, cy, half_w, half_h = self.centers[ident]
        dx, dy = toward[0] - cx, toward[1] - cy
        if dx == 0 and dy == 0:
            return cx, cy
        tx = half_w / abs(dx) if dx else float("inf")
        ty = half_h / abs(dy) if dy else float("inf")
        t = min(tx, ty)
        return cx + dx * t, cy + dy * t

    def resolve_point(self, spec, other):
        if isinstance(spec, (list, tuple)) and len(spec) == 2:
            return float(spec[0]), float(spec[1])
        if isinstance(spec, str) and spec in self.centers:
            return self.anchor(spec, other)
        raise ValueError("point %r must be [x, y] or the id of an icon/panel element" % (spec,))

    # ---- elements
    def add_panel(self, parent, e):
        role = e.get("role", "frame")
        fill = e.get("fill", "none")
        stroke = self.color(e.get("stroke", role), "outline")
        rect = ET.SubElement(parent, q("rect"), {
            "x": fmt(e["x"]), "y": fmt(e["y"]), "width": fmt(e["width"]), "height": fmt(e["height"]),
            "rx": fmt(e.get("radius", self.shapes.get("corner_radius", 6))), "fill": fill, "stroke": stroke,
            "stroke-width": fmt(self.strokes.get("frame", 1.0)), "data-role": "panel",
        })
        if e.get("dash"):
            rect.set("stroke-dasharray", self.shapes.get("dash_pattern", "6 4"))
        if e.get("id"):
            rect.set("id", e["id"])
            self.centers[e["id"]] = (e["x"] + e["width"] / 2, e["y"] + e["height"] / 2, e["width"] / 2, e["height"] / 2)
        if e.get("label"):
            pos = e.get("label_pos", "top-left")
            size = self.size("label")
            if pos == "top-left":
                self.text_el(parent, e["x"] + 10, e["y"] + size + 6, e["label"], "label", color=e.get("label_color", role), weight="bold")
            elif pos == "top-center":
                self.text_el(parent, e["x"] + e["width"] / 2, e["y"] + size + 6, e["label"], "label", align="middle", color=e.get("label_color", role), weight="bold")
            else:
                self.text_el(parent, e["x"] + e["width"] / 2, e["y"] + e["height"] - 8, e["label"], "label", align="middle", color=e.get("label_color", role), weight="bold")

    def add_icon(self, parent, e):
        obj = e.get("object") or e.get("type_name") or "generic"
        size = float(e.get("size", 96))
        cx, cy = float(e["x"]), float(e["y"])
        gid = e.get("id") or "node-%d" % (len(self.centers) + 1)
        g = icon_svg_group(obj, self.style, self.assets_map, self.asset_base, cx, cy, size, node_id=gid)
        parent.append(g)
        self.nodes[canon_object(obj)] += 1
        self.centers[gid] = (cx, cy, size / 2, size / 2)
        pos = e.get("label_pos", "bottom")
        gap = float(self.style.get("layout", {}).get("label_gap", 8))
        label = e.get("label") or e.get("text")
        if label and pos != "none":
            role = e.get("label_role", "label")
            ls = self.size(role)
            if pos == "bottom":
                self.text_el(parent, cx, cy + size / 2 + gap + ls * 0.8, label, role, align="middle")
            elif pos == "top":
                self.text_el(parent, cx, cy - size / 2 - gap - ls * 0.2, label, role, align="middle")
            elif pos == "left":
                self.text_el(parent, cx - size / 2 - gap, cy + ls * 0.35, label, role, align="end")
            elif pos == "right":
                self.text_el(parent, cx + size / 2 + gap, cy + ls * 0.35, label, role, align="start")
        if e.get("sublabel"):
            cs = self.size("caption")
            offset = (ls if label and pos != "none" else 0)
            self.text_el(parent, cx, cy + size / 2 + gap + offset + cs * 0.9 + (ls * 0.8 if label and pos != "none" else 0), e["sublabel"], "caption", align="middle", color="muted")

    def add_text(self, parent, e):
        self.text_el(parent, e["x"], e["y"], e["text"], e.get("role", "label"), align=e.get("align"),
                     weight=e.get("weight", "regular"), color=e.get("color"), halo=e.get("halo", True), max_width=e.get("max_width"))

    def add_connector(self, parent, e, defs, head=True):
        if e.get("from_id") and e.get("to_id"):
            fc = self.centers[e["from_id"]][:2]
            tc = self.centers[e["to_id"]][:2]
            start = self.anchor(e["from_id"], tc)
            end = self.anchor(e["to_id"], fc)
        else:
            end_guess = e["to"] if e.get("to") is not None else self.centers[e["to_id"]][:2]
            start = self.resolve_point(e["from"], end_guess) if e.get("from") is not None else self.resolve_point(e["from_id"], end_guess)
            end = self.resolve_point(e["to"], start) if e.get("to") is not None else self.resolve_point(e["to_id"], start)
        color = self.color(e.get("color", "outline"), "outline")
        width = float(e.get("width", self.strokes.get("arrow", 1.5)))
        common = {"fill": "none", "stroke": color, "stroke-width": fmt(width), "data-role": "arrow" if head else "line"}
        if e.get("dash"):
            common["stroke-dasharray"] = self.shapes.get("dash_pattern", "6 4")
        if e.get("kind", "straight") == "elbow":
            mx = (start[0] + end[0]) / 2
            d = "M%s %s L%s %s L%s %s L%s %s" % (fmt(start[0]), fmt(start[1]), fmt(mx), fmt(start[1]), fmt(mx), fmt(end[1]), fmt(end[0]), fmt(end[1]))
        else:
            d = "M%s %s L%s %s" % (fmt(start[0]), fmt(start[1]), fmt(end[0]), fmt(end[1]))
        path = ET.SubElement(parent, q("path"), dict(common, d=d))
        if head:
            path.set("marker-end", "url(#%s)" % self.marker_id)
        if e.get("id"):
            path.set("id", e["id"])
        if e.get("label"):
            mx, my = (start[0] + end[0]) / 2, (start[1] + end[1]) / 2
            self.text_el(parent, mx, my - 6, e["label"], e.get("label_role", "caption"), align="middle")

    def add_legend(self, parent, e):
        items = e.get("items", [])
        size = self.size("label")
        icon_size = size * 1.6
        gap = size * 1.2
        x, y = float(e["x"]), float(e["y"])
        cols = max(1, int(e.get("columns", 1)))
        per_col = (len(items) + cols - 1) // cols
        col_width = float(e.get("column_width", 220))
        for i, item in enumerate(items):
            col, row = i // per_col, i % per_col
            cx = x + col * col_width
            cy = y + row * gap + icon_size / 2
            label = item.get("label", item.get("object", ""))
            if item.get("object"):
                g = icon_svg_group(item["object"], self.style, self.assets_map, self.asset_base, cx + icon_size / 2, cy, icon_size)
                g.set("data-legend", "1")
                parent.append(g)
            elif item.get("swatch"):
                ET.SubElement(parent, q("rect"), {"x": fmt(cx), "y": fmt(cy - icon_size / 2), "width": fmt(icon_size), "height": fmt(icon_size),
                                                   "rx": fmt(self.shapes.get("corner_radius", 6) / 2), "fill": self.color(item["swatch"], "primary"),
                                                   "data-legend": "1"})
            self.text_el(parent, cx + icon_size + 8, cy + size * 0.35, label, "label", align="start", halo=False)
        if e.get("title"):
            self.text_el(parent, x, y - 6, e["title"], "label", weight="bold", halo=False)

    # ---- build
    def build(self):
        root = ET.Element(q("svg"), {
            "width": fmt(self.width), "height": fmt(self.height),
            "viewBox": "0 0 %s %s" % (fmt(self.width), fmt(self.height)),
            "data-style-name": str(self.style.get("name", "series")), "data-style-version": str(self.style.get("version", "1.0")),
        })
        defs = ET.SubElement(root, q("defs"))
        self.marker_id = "arrow-head"
        marker = ET.SubElement(defs, q("marker"), {
            "id": self.marker_id, "viewBox": "0 0 10 10", "refX": "9", "refY": "5", "markerWidth": fmt(self.shapes.get("arrowhead_size", 8)),
            "markerHeight": fmt(self.shapes.get("arrowhead_size", 8)), "orient": "auto-start-reverse", "markerUnits": "strokeWidth",
        })
        ET.SubElement(marker, q("path"), {"d": "M0 0 L10 5 L0 10 z", "fill": self.palette.get("outline", "#374151")})
        bg = (self.layout.get("canvas") or {}).get("background", self.palette.get("background", "#FFFFFF"))
        if bg and str(bg).lower() not in ("none", "transparent"):
            ET.SubElement(root, q("rect"), {"x": "0", "y": "0", "width": fmt(self.width), "height": fmt(self.height), "fill": bg, "data-role": "background"})
        for key in ("title", "subtitle"):
            spec = self.layout.get(key)
            if spec and spec.get("text"):
                self.text_el(root, spec.get("x", self.width / 2), spec.get("y", 44 if key == "title" else 70), spec["text"],
                             "title" if key == "title" else "label", align=spec.get("align", "middle"), weight="bold" if key == "title" else "regular")
        body = ET.SubElement(root, q("g"), {"id": "content"})
        order = {"panel": 0, "text": 3, "icon": 1, "arrow": 2, "line": 2, "legend": 3}
        elements = sorted(enumerate(self.layout.get("elements", [])), key=lambda t: (order.get(t[1].get("type"), 5), t[0]))
        # first pass: panels + icons register anchors; second pass: connectors, text, legends
        for _, e in elements:
            t = e.get("type")
            if t == "panel":
                self.add_panel(body, e)
        for _, e in elements:
            t = e.get("type")
            if t == "icon":
                self.add_icon(body, e)
        for _, e in elements:
            t = e.get("type")
            if t in ("arrow", "line"):
                try:
                    self.add_connector(body, e, defs, head=(t == "arrow"))
                except (KeyError, ValueError) as exc:
                    self.warnings.append("connector skipped: %s" % exc)
        for _, e in elements:
            t = e.get("type")
            if t == "text":
                self.add_text(body, e)
            elif t == "legend":
                self.add_legend(body, e)
            elif t not in ("panel", "icon", "arrow", "line"):
                self.warnings.append("unknown element type ignored: %r" % t)
        return root


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("layout")
    ap.add_argument("output")
    ap.add_argument("--style", required=True)
    ap.add_argument("--map")
    ap.add_argument("--asset-base", default=".")
    ap.add_argument("--report")
    args = ap.parse_args()

    layout = load_json(args.layout)
    style = load_json(args.style)
    assets_map = load_assets_map(args.map) if args.map else {"objects": {}}
    comp = Composer(layout, style, assets_map, args.asset_base)
    root = comp.build()
    write_svg(root, args.output)
    report = {"output": os.path.abspath(args.output), "canvas": [comp.width, comp.height], "nodes": dict(comp.nodes),
              "node_total": sum(comp.nodes.values()), "texts": comp.texts, "warnings": comp.warnings}
    print("written %s (%dx%d)" % (report["output"], comp.width, comp.height))
    print("  nodes: %s" % (", ".join("%s=%d" % kv for kv in sorted(comp.nodes.items())) or "none"))
    print("  text elements: %d" % len(comp.texts))
    for w in comp.warnings:
        print("  warning: %s" % w)
    if args.report:
        save_json(args.report, report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
