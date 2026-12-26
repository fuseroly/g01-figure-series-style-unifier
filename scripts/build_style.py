#!/usr/bin/env python3
"""build_style.py - create or update the series style configuration (style.json).

Usage (one source at a time, then optional overrides):
  python3 build_style.py --out style.json                                    # built-in default
  python3 build_style.py --out style.json --rules rules.json|--rules rules.txt
  python3 build_style.py --out style.json --reference-image ref.png
  python3 build_style.py --out style.json --from-series fig1.svg fig2.svg ... [--color-map-out color_map.json]
  python3 build_style.py --out style.json --base existing_style.json        # keep confirmed tokens
Options:
  --object-color TYPE=#RRGGBB   (repeatable) fix the colour of an object type
  --set path.to.key=VALUE       (repeatable) override any token, VALUE parsed as JSON
  --protect #RRGGBB             (repeatable) colours that must never be recoloured

The output is the single source of truth for every figure in the series:
restyle_svg.py, compose_svg.py and validate_outputs.py all read it.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (DEFAULT_STYLE, canon_object, delta_e, hex_to_rgb, lightness, load_json,  # noqa: E402
                    parse_color, parse_svg, role_distance, saturation, save_json)

ROLE_ORDER = ["primary", "secondary", "accent", "highlight", "success", "purple", "teal", "indigo", "brown", "pink"]
TEXT_KEYS = ("font", "fonts", "font_family", "fontfamily", "family", "字体", "typography")
PALETTE_KEYS = ("palette", "colors", "colours", "配色", "color_scheme", "color_palette")
RULE_TEXT_KEYS = ("rules", "style_rules", "visual_rules", "notes", "description", "requirements", "说明", "规则")


def deep_set(obj, dotted, value):
    keys = dotted.split(".")
    cur = obj
    for key in keys[:-1]:
        nxt = cur.get(key)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[key] = nxt
        cur = nxt
    cur[keys[-1]] = value


def snake(name):
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(name)).replace("-", "_").replace(" ", "_").lower()


def merge_rules(style, rules, notes):
    """Merge a JSON rule document into the style. Unknown keys are reported, not guessed.

    Accepts the native token layout as well as common foreign shapes: palette/colors/font/
    fontFamily/strokeWidths/fontSizes objects, "primary": "#hex" style keys, and "*_color" keys.
    """
    if not isinstance(rules, dict):
        notes.append("rules: top level is %s, ignored" % type(rules).__name__)
        return
    for key, value in rules.items():
        lk = snake(key)
        if lk in PALETTE_KEYS:
            if isinstance(value, dict):
                for role, hexv in value.items():
                    c = parse_color(hexv) if not isinstance(hexv, dict) else parse_color(hexv.get("color") or hexv.get("fill"))
                    if c:
                        if str(role).lower() in ("object_types", "objects", "对象"):
                            continue
                        style["palette"][snake(role)] = c
                    else:
                        notes.append("palette.%s: not a colour (%r)" % (role, hexv))
            elif isinstance(value, list):
                for role, hexv in zip(ROLE_ORDER, value):
                    c = parse_color(hexv)
                    if c:
                        style["palette"][role] = c
            notes.append("palette merged from key %r" % key)
        elif (lk in ROLE_ORDER or lk in ("background", "text", "muted", "outline", "background_color", "text_color", "muted_color", "outline_color")) and parse_color(value):
            role = lk[:-6] if lk.endswith("_color") else lk
            style["palette"][role] = parse_color(value)
            notes.append("palette.%s from key %r" % (role, key))
        elif lk in ("object_types", "objects", "object_colors", "对象配色"):
            if isinstance(value, dict):
                for name, hexv in value.items():
                    c = parse_color(hexv) if not isinstance(hexv, dict) else parse_color(hexv.get("color") or hexv.get("fill"))
                    if c:
                        style["palette"]["object_types"][canon_object(name)] = c
        elif lk in TEXT_KEYS or lk == "typography":
            if isinstance(value, dict):
                for k, v in value.items():
                    sk = snake(k)
                    if sk in ("family", "font_family", "fonts", "字体", "font") and isinstance(v, (list, str)):
                        style["typography"]["family"] = [v] if isinstance(v, str) else [str(x) for x in v]
                    elif sk in ("title_size", "label_size", "caption_size", "unit_size", "title", "label", "caption") and isinstance(v, (int, float, str)):
                        try:
                            size = float(str(v).replace("px", ""))
                            role = {"title": "title_size", "label": "label_size", "caption": "caption_size"}.get(sk, sk)
                            style["typography"][role] = size
                        except ValueError:
                            notes.append("typography.%s ignored (not a size)" % k)
                    elif sk in ("weight_regular", "weight_bold", "bold", "regular") and isinstance(v, (int, str)):
                        try:
                            weight = int(v)
                            role = {"bold": "weight_bold", "regular": "weight_regular"}.get(sk, sk)
                            style["typography"][role] = weight
                        except (TypeError, ValueError):
                            notes.append("typography.%s ignored" % k)
                    elif sk in ("sizes", "font_sizes") and isinstance(v, dict):
                        for sk2, v2 in v.items():
                            if snake(sk2) in ("title", "label", "caption", "unit", "title_size", "label_size", "caption_size", "unit_size") and isinstance(v2, (int, float)):
                                role = snake(sk2) if snake(sk2).endswith("_size") else snake(sk2) + "_size"
                                style["typography"][role] = v2
                    else:
                        notes.append("typography.%s ignored (add --set typography.<key>=<value> if it matters)" % k)
            elif isinstance(value, (list, str)):
                style["typography"]["family"] = [value] if isinstance(value, str) else [str(x) for x in value]
            notes.append("typography merged from key %r" % key)
        elif lk in ("strokes", "stroke_widths", "线宽") and isinstance(value, dict):
            style["strokes"].update({snake(k): v for k, v in value.items() if isinstance(v, (int, float))})
            notes.append("strokes merged from key %r" % key)
        elif lk in ("font_sizes", "sizes", "type_scale", "字号") and isinstance(value, dict):
            for k, v in value.items():
                role = snake(k)
                role = role if role.endswith("_size") else role + "_size"
                if role in ("title_size", "label_size", "caption_size", "unit_size") and isinstance(v, (int, float)):
                    style["typography"][role] = v
            notes.append("font sizes merged from key %r" % key)
        elif lk in ("shapes", "icon_style", "layout") and isinstance(value, dict):
            style[lk].update({snake(k): v for k, v in value.items()})
        elif lk in ("preserve_colors", "protected_colors", "keep_colors") and isinstance(value, list):
            style["preserve_colors"] = [c for c in (parse_color(v) for v in value) if c]
        elif lk in RULE_TEXT_KEYS:
            notes.append("rules text kept for reference: %s" % json.dumps(value, ensure_ascii=False)[:300])
        else:
            notes.append("rules: unknown key %r ignored (translate it with --set if it matters)" % key)


def parse_rules_text(text, notes):
    """Very small key: value / key=value line format so a plain-text brief can be used."""
    rules = {"palette": {}, "object_types": {}}
    for raw in text.splitlines():
        line = raw.strip().lstrip("-*•").strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"^([^=:：]{1,60})\s*[=:：]\s*(.+)$", line)
        if not m:
            continue
        key, value = m.group(1).strip().lower(), m.group(2).strip()
        hexv = parse_color(value.split()[0]) if value else None
        if hexv is None:
            continue
        if key in ROLE_ORDER or key in ("background", "text", "muted", "outline"):
            rules["palette"][key] = hexv
        else:
            rules["object_types"][canon_object(key)] = hexv
    notes.append("text rules parsed: %d colours" % (len(rules["palette"]) + len(rules["object_types"])))
    return rules


def palette_from_image(path, style, notes):
    try:
        from PIL import Image  # type: ignore
    except Exception:
        notes.append("reference image skipped: Pillow not installed")
        return
    img = Image.open(path).convert("RGB")
    img.thumbnail((256, 256))
    quant = img.quantize(colors=10, method=Image.Quantize.MEDIANCUT if hasattr(Image, "Quantize") else 0)
    pal = quant.getpalette()[:30]
    counts = Counter(quant.getdata())
    ranked = []
    for idx, cnt in counts.most_common():
        rgb = tuple(pal[idx * 3: idx * 3 + 3])
        hexv = "#%02X%02X%02X" % rgb
        ranked.append((hexv, cnt, saturation(hexv), lightness(hexv)))
    # background = lightest among the top-3 by area, text = darkest
    top = ranked[:3]
    bg = max(top, key=lambda c: c[3])[0] if top else "#FFFFFF"
    style["palette"]["background"] = bg if lightness(bg) > 0.6 else "#FFFFFF"
    darkest = min(ranked, key=lambda c: c[3])[0]
    style["palette"]["text"] = darkest if lightness(darkest) < 0.5 else "#1F2937"
    sat = [c for c in ranked if c[2] > 0.25 and 0.15 < c[3] < 0.95 and delta_e(c[0], bg) > 25]
    sat.sort(key=lambda c: -c[1])
    for role, (hexv, cnt, _, _) in zip(ROLE_ORDER, sat):
        style["palette"][role] = hexv
    notes.append("reference image: %d colours extracted, %d saturated roles assigned" % (len(ranked), len(sat)))


def collect_svg_style(path):
    """Count font families, colours and stroke widths used in one SVG."""
    fonts, colors, widths = Counter(), Counter(), Counter()
    try:
        root = parse_svg(path)
    except Exception as exc:
        return fonts, colors, widths, ["%s: %s" % (os.path.basename(path), exc)]
    warns = []
    for el in root.iter():
        attrs = dict(el.attrib)
        inline = attrs.get("style")
        if inline:
            for decl in inline.split(";"):
                if ":" in decl:
                    k, v = decl.split(":", 1)
                    attrs[k.strip().lower()] = v.strip()
        for k, v in attrs.items():
            lk = k.rsplit("}", 1)[-1].lower()
            if lk == "font-family" and v:
                fonts[v.split(",")[0].strip().strip('"\'')] += 1
            elif lk in ("fill", "stroke", "stop-color", "color", "flood-color", "lighting-color"):
                c = parse_color(v)
                if c:
                    colors[c] += 1
            elif lk == "stroke-width":
                try:
                    widths[float(str(v).replace("px", ""))] += 1
                except ValueError:
                    pass
        if el.tag.rsplit("}", 1)[-1] == "style" and el.text:
            for m in re.finditer(r"font-family\s*:\s*([^;}\"]+)", el.text):
                fonts[m.group(1).split(",")[0].strip().strip('"\'')] += 1
            for m in re.finditer(r"(?:fill|stroke|color)\s*:\s*(#[0-9a-fA-F]{3,8}|rgb\([^)]*\))", el.text):
                c = parse_color(m.group(1))
                if c:
                    colors[c] += 1
    return fonts, colors, widths, warns


def color_map_from_series(color_counter, style, notes):
    """Assign every distinct series colour to a palette role, preserving distinctions.

    Light colours -> background, dark greys -> text, mid greys -> muted, saturated
    colours -> primary, secondary, accent, ... in order of frequency. If two
    clearly different colours would land on the same role, the second is kept
    unchanged (and reported) instead of collapsing the meaning.
    """
    palette = style["palette"]
    distinct = []
    for hexv, cnt in color_counter.most_common():
        if any(delta_e(hexv, d[0]) < 6 for d in distinct):
            continue
        distinct.append((hexv, cnt))
    mapping, taken_roles = {}, {}
    for hexv, cnt in distinct:
        s, l = saturation(hexv), lightness(hexv)
        if l > 0.93 and s < 0.1:
            target = "background"
        elif l < 0.45 and s < 0.2:
            target = "text"
        elif s < 0.14:
            target = "muted" if l > 0.6 else "outline"
        else:
            candidates = sorted(ROLE_ORDER, key=lambda r: role_distance(hexv, palette[r]))
            target = None
            for role in candidates:
                if role not in taken_roles or delta_e(taken_roles[role], hexv) < 12:
                    target = role
                    break
            if target is None:
                notes.append("colour %s kept unchanged (no free palette role)" % hexv)
                continue
            taken_roles[target] = hexv
        new = palette.get(target)
        if new and new != hexv:
            mapping[hexv] = new
    notes.append("series colours: %d distinct, %d remapped" % (len(distinct), len(mapping)))
    return mapping


def validate(style, notes):
    errors = []
    for role in ["background", "text", "muted", "outline"] + ROLE_ORDER:
        if not parse_color(style["palette"].get(role, "")):
            errors.append("palette.%s invalid" % role)
    if not style["typography"].get("family"):
        errors.append("typography.family empty")
    for k in ("title_size", "label_size", "caption_size"):
        if not isinstance(style["typography"].get(k), (int, float)):
            errors.append("typography.%s not numeric" % k)
    for k, v in style["strokes"].items():
        if not isinstance(v, (int, float)) or v <= 0:
            errors.append("strokes.%s invalid" % k)
    return errors


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--base", help="start from an existing style.json (keeps confirmed tokens)")
    ap.add_argument("--rules", help="JSON or plain-text style rules")
    ap.add_argument("--reference-image")
    ap.add_argument("--from-series", nargs="*", help="existing SVG figures of the series")
    ap.add_argument("--color-map-out", help="write the series colour map (#old -> #new) here")
    ap.add_argument("--object-color", action="append", default=[])
    ap.add_argument("--set", action="append", default=[], dest="overrides")
    ap.add_argument("--protect", action="append", default=[])
    args = ap.parse_args()

    notes = []
    if args.base and os.path.exists(args.base):
        data = load_json(args.base)
        native = (isinstance(data, dict) and isinstance(data.get("palette"), dict)
                  and isinstance(data.get("typography", {}).get("family"), list))
        if native:
            style = data
            notes.append("base: native style config %s" % os.path.abspath(args.base))
        else:
            # a case-provided style file with a foreign schema: start from the defaults and merge
            # every rule the importer understands; report the rest so the agent maps them with --set
            style = load_json(DEFAULT_STYLE)
            style["source"] = {"kind": "default", "reference": None, "notes": ""}
            merge_rules(style, data if isinstance(data, dict) else {}, notes)
            kind, reference = "imported", os.path.abspath(args.base)
            notes.append("base: %s imported as rules (foreign schema)" % os.path.abspath(args.base))
    else:
        style = load_json(DEFAULT_STYLE)
        style["source"] = {"kind": "default", "reference": None, "notes": ""}
    kind, reference = style.get("source", {}).get("kind", "default"), style.get("source", {}).get("reference")

    if args.rules:
        text = open(args.rules, "r", encoding="utf-8-sig").read()
        try:
            rules = json.loads(text)
        except json.JSONDecodeError:
            rules = parse_rules_text(text, notes)
        merge_rules(style, rules, notes)
        kind, reference = "rules", os.path.abspath(args.rules)

    if args.reference_image:
        palette_from_image(args.reference_image, style, notes)
        kind, reference = "reference_image", os.path.abspath(args.reference_image)

    # explicit overrides are applied before the series analysis so that the
    # derived colour map is consistent with the final tokens
    for spec in args.object_color:
        name, _, hexv = spec.partition("=")
        c = parse_color(hexv)
        if c:
            style["palette"]["object_types"][canon_object(name)] = c
        else:
            notes.append("object colour ignored (bad value): %s" % spec)
    for hexv in args.protect:
        c = parse_color(hexv)
        if c and c not in style["preserve_colors"]:
            style["preserve_colors"].append(c)
    for spec in args.overrides:
        key, _, value = spec.partition("=")
        try:
            deep_set(style, key.strip(), json.loads(value))
        except json.JSONDecodeError:
            deep_set(style, key.strip(), value)

    if args.from_series:
        fonts, colors, widths = Counter(), Counter(), Counter()
        for path in args.from_series:
            f, c, w, warns = collect_svg_style(path)
            fonts.update(f)
            colors.update(c)
            widths.update(w)
            notes.extend(warns)
        if fonts:
            best = fonts.most_common(1)[0][0]
            if best.lower() not in ("sans-serif", "serif", "monospace", "inherit"):
                style["typography"]["family"] = [best] + [f for f in style["typography"]["family"] if f.lower() != best.lower()]
                notes.append("font family taken from series: %s" % best)
        mapping = color_map_from_series(colors, style, notes)
        if args.color_map_out:
            save_json(args.color_map_out, {"version": 1, "mapping": mapping})
            notes.append("colour map written: %s" % os.path.abspath(args.color_map_out))
        kind, reference = "series", [os.path.abspath(p) for p in args.from_series]

    style["source"] = {"kind": kind, "reference": reference, "notes": "; ".join(notes)}
    errors = validate(style, notes)
    save_json(args.out, style)
    print("style written: %s" % os.path.abspath(args.out))
    print("  fonts : %s" % ", ".join(style["typography"]["family"][:3]))
    print("  roles : " + " ".join("%s=%s" % (r, style["palette"][r]) for r in ["primary", "secondary", "accent", "highlight"]))
    print("  object colours: %s" % (", ".join("%s=%s" % kv for kv in style["palette"]["object_types"].items()) or "auto by type"))
    for n in notes:
        print("  note  : %s" % n)
    for e in errors:
        print("  ERROR : %s" % e)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
