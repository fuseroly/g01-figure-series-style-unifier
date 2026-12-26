#!/usr/bin/env python3
"""Shared helpers for the figure-series style unifier.

Standard library only. Pillow is optional and is used only when present
(text measurement, PNG trimming, palette extraction). Nothing here writes
outside the paths it is given.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import subprocess
import sys
from xml.etree import ElementTree as ET

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
ET.register_namespace("", SVG_NS)
ET.register_namespace("xlink", XLINK_NS)

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS_DIR = os.path.join(SKILL_DIR, "assets")
ICONS_DIR = os.path.join(ASSETS_DIR, "icons")
DEFAULT_STYLE = os.path.join(ASSETS_DIR, "style.default.json")

HEX_RE = re.compile(r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
RGB_RE = re.compile(r"^rgba?\(\s*([^)]+)\)$", re.I)

# Named colours that are safe to treat as plain colours (no alpha tricks).
NAMED_COLORS = {
    "white": "#FFFFFF", "black": "#000000", "red": "#FF0000", "green": "#008000", "blue": "#0000FF",
    "yellow": "#FFFF00", "orange": "#FFA500", "purple": "#800080", "grey": "#808080", "gray": "#808080",
    "none": None, "transparent": None, "currentcolor": None,
}

# Canonical object types with English/Chinese aliases (lower-case, underscored).
OBJECT_ALIASES = {
    "cell": ["cell", "cells", "细胞"],
    "bacterium": ["bacterium", "bacteria", "bacterial", "e_coli", "ecoli", "细菌", "菌"],
    "virus": ["virus", "viruses", "viral", "病毒"],
    "molecule": ["molecule", "molecules", "molecular", "compound", "ligand", "small_molecule", "drug", "分子", "化合物", "小分子", "药物"],
    "protein": ["protein", "proteins", "enzyme", "antibody", "peptide", "蛋白", "蛋白质", "酶", "抗体", "肽"],
    "dna": ["dna", "rna", "gene", "helix", "基因", "双螺旋", "核酸"],
    "nanoparticle": ["nanoparticle", "nanoparticles", "np", "particle", "particles", " quantum_dot", "量子点", "纳米颗粒", "纳米粒子", "颗粒"],
    "beaker": ["beaker", "烧杯"],
    "flask": ["flask", "烧瓶"],
    "petri_dish": ["petri_dish", "petri", "dish", "plate", "culture_plate", "培养皿"],
    "microscope": ["microscope", "显微镜"],
    "mouse": ["mouse", "mice", "rat", "animal", "小鼠", "大鼠", "老鼠", "动物"],
    "human": ["human", "humans", "patient", "person", "people", "subject", "人", "患者", "受试者", "人体"],
    "plant": ["plant", "plants", "植物"],
    "earth": ["earth", "globe", "environment", "地球", "环境"],
    "battery": ["battery", "batteries", "电池"],
    "chip": ["chip", "computer", "gpu", "cpu", "芯片", "计算机", "服务器"],
    "magnet": ["magnet", "magnetic", "磁铁", "磁体", "磁场"],
    "laser": ["laser", "light_source", "激光", "光源"],
    "model": ["model", "ai", "ai_model", "neural_network", "neural", "network", "algorithm", "llm", "模型", "算法", "神经网络", "大模型"],
    "chart": ["chart", "graph", "plot", "data", "结果", "图表", "数据"],
    "membrane": ["membrane", "bilayer", "lipid", "膜", "脂质体"],
    "crystal": ["crystal", "material", "lattice", "晶体", "材料", "晶格"],
    "reactor": ["reactor", "reaction", "反应器", "反应釜"],
    "document": ["document", "paper", "dataset", "文献", "论文", "数据集", "文本"],
    "sample_tube": ["sample_tube", "tube", "microtube", "eppendorf", "vial", "试管", "离心管", "样品管", "ep管"],
    "incubator": ["incubator", "incubation", "培养箱", "孵育箱", "孵化器"],
    "plate_reader": ["plate_reader", "microplate_reader", "reader", "酶标仪", "读板机", "读数仪"],
    "pipette": ["pipette", "移液枪", "移液器"],
    "centrifuge": ["centrifuge", "离心机"],
    "generic": ["object", "entity", "item", "对象", "实体"],
}
_ALIAS_INDEX = {}
for _canon, _aliases in OBJECT_ALIASES.items():
    for _a in _aliases:
        _ALIAS_INDEX[_a.strip().lower()] = _canon


def match_object(name):
    """Canonical type for a known object name (English or Chinese alias), else None."""
    if name is None:
        return None
    text = str(name).strip().lower().replace("-", " ").replace("/", " ")
    text = re.sub(r"\s+", " ", text)
    if text in _ALIAS_INDEX:
        return _ALIAS_INDEX[text]
    for alias, canon in sorted(_ALIAS_INDEX.items(), key=lambda kv: -len(kv[0])):
        if alias and alias in text:
            return canon
    return None


def canon_object(name) -> str:
    """Canonical key for an object name: a known type when an alias matches, otherwise a slug of the name.

    Unknown types keep their own key (e.g. 'plate_reader') so that case-provided assets for new
    object types never collapse into one 'generic' entry.
    """
    found = match_object(name)
    if found:
        return found
    if name is None:
        return "generic"
    slug = re.sub(r"[^a-z0-9]+", "_", str(name).strip().lower()).strip("_")
    return slug or "generic"


def read_text(path: str) -> str:
    with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
        return fh.read()


def load_json(path: str):
    """Load JSON tolerating a BOM and // comments (common in hand-edited config)."""
    text = read_text(path)
    stripped = "\n".join(
        line for line in text.splitlines() if not line.strip().startswith("//")
    )
    return json.loads(stripped)


def save_json(path: str, obj) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- SVG I/O

_ENTITY_RE = re.compile(r"&(?!(?:amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)([a-zA-Z][a-zA-Z0-9]*);")
_COMMON_ENTITIES = {
    "nbsp": " ", "middot": "·", "times": "×", "mu": "μ", "micro": "μ", "alpha": "α", "beta": "β",
    "gamma": "γ", "delta": "δ", "Delta": "Δ", "deg": "°", "pm": "±", "le": "≤", "ge": "≥", "rarr": "→",
    "larr": "←", "hellip": "…", "ndash": "–", "mdash": "—", "lsquo": "‘", "rsquo": "’", "ldquo": "“",
    "rdquo": "”", "copy": "©", "reg": "®", "trade": "™", "Aacute": "Á", "Eacute": "É", "aacute": "á",
    "eacute": "é", "uuml": "ü", "ouml": "ö", "auml": "ä", "szlig": "ß", "ntilde": "ñ", "ccedil": "ç",
}


def _replace_entity(match):
    name = match.group(1)
    return _COMMON_ENTITIES.get(name, " ")


def parse_svg(source):
    """Parse an SVG from a path or a string. Returns the root Element."""
    text = read_text(source) if os.path.exists(str(source)) else str(source)
    text = _ENTITY_RE.sub(_replace_entity, text)
    return ET.fromstring(text)


def write_svg(root, path: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    xml = ET.tostring(root, encoding="unicode")
    if not xml.startswith("<?xml"):
        xml = '<?xml version="1.0" encoding="UTF-8"?>\n' + xml
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(xml)
        fh.write("\n")


def q(tag: str) -> str:
    """Namespaced SVG tag."""
    return "{%s}%s" % (SVG_NS, tag)


def local(tag: str) -> str:
    """Local name of a possibly namespaced tag/attribute."""
    return tag.rsplit("}", 1)[-1]


def iter_elements(root):
    yield root
    for el in root.iter():
        if el is not root:
            yield el


def href_of(el):
    for key in ("{%s}href" % XLINK_NS, "href"):
        if key in el.attrib:
            return el.attrib[key]
    return None


# ---------------------------------------------------------------- colours

def parse_color(value):
    """Return '#RRGGBB' or None. Accepts #RGB/#RRGGBB/#RRGGBBAA, rgb(), rgba() and common names."""
    if value is None:
        return None
    v = str(value).strip()
    if not v or v.lower() in ("none", "transparent", "currentcolor", "inherit"):
        return None
    if v.lower().startswith("url("):
        return None
    if HEX_RE.match(v):
        h = v[1:]
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        if len(h) == 8:
            h = h[:6]
        return "#" + h.upper()
    m = RGB_RE.match(v)
    if m:
        parts = [p.strip() for p in m.group(1).split(",")]
        try:
            r, g, b = (int(round(float(p.rstrip("%")) * (255 / 100 if p.endswith("%") else 1))) for p in parts[:3])
            return "#%02X%02X%02X" % (max(0, min(255, r)), max(0, min(255, g)), max(0, min(255, b)))
        except ValueError:
            return None
    if v.lower() in NAMED_COLORS:
        return NAMED_COLORS[v.lower()]
    return None


def hex_to_rgb(hex_color: str):
    h = hex_color.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def rgb_to_hex(rgb) -> str:
    return "#%02X%02X%02X" % tuple(max(0, min(255, int(round(c)))) for c in rgb)


def rgb_to_lab(rgb):
    r, g, b = (c / 255.0 for c in rgb)

    def lin(c):
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = lin(r), lin(g), lin(b)
    x = (r * 0.4124 + g * 0.3576 + b * 0.1805) / 0.95047
    y = (r * 0.2126 + g * 0.7152 + b * 0.0722) / 1.00000
    z = (r * 0.0193 + g * 0.1192 + b * 0.9505) / 1.08883

    def f(t):
        return t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116

    fx, fy, fz = f(x), f(y), f(z)
    return 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)


def delta_e(c1: str, c2: str) -> float:
    a, b = rgb_to_lab(hex_to_rgb(c1)), rgb_to_lab(hex_to_rgb(c2))
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def saturation(hex_color: str) -> float:
    r, g, b = hex_to_rgb(hex_color)
    mx, mn = max(r, g, b) / 255, min(r, g, b) / 255
    return 0 if mx == 0 else (mx - mn) / mx


def lightness(hex_color: str) -> float:
    r, g, b = hex_to_rgb(hex_color)
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255


def hue(hex_color: str) -> float:
    """Hue angle in degrees (0-360); 0 for greys."""
    r, g, b = (c / 255.0 for c in hex_to_rgb(hex_color))
    mx, mn = max(r, g, b), min(r, g, b)
    d = mx - mn
    if d == 0:
        return 0.0
    if mx == r:
        h = ((g - b) / d) % 6
    elif mx == g:
        h = (b - r) / d + 2
    else:
        h = (r - g) / d + 4
    return h * 60


def hue_distance(a: float, b: float) -> float:
    d = abs(a - b) % 360
    return min(d, 360 - d)


def role_distance(hex_color: str, role_color: str) -> float:
    """Distance that prefers keeping the hue family: CIE76 plus a penalty for hue shifts > 45 degrees."""
    d = delta_e(hex_color, role_color)
    if saturation(hex_color) > 0.15 and saturation(role_color) > 0.15:
        hd = hue_distance(hue(hex_color), hue(role_color))
        if hd > 45:
            d += (hd - 45) / 3.0
    return d


def nearest_color(hex_color: str, candidates):
    """Closest colour by CIE76; candidates is a list of '#RRGGBB'. Returns (hex, distance)."""
    best, best_d = None, 1e9
    for cand in candidates:
        d = delta_e(hex_color, cand)
        if d < best_d:
            best, best_d = cand, d
    return best, best_d


# ---------------------------------------------------------------- process

def run_quiet(cmd, cwd=None, timeout=120):
    """Run a command without capturing through pipes (sandbox-safe). Returns exit code."""
    try:
        proc = subprocess.run(
            [str(c) for c in cmd], cwd=cwd, timeout=timeout,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        return proc.returncode
    except Exception as exc:  # FileNotFoundError, TimeoutExpired, PermissionError
        print("  command failed: %s (%s)" % (cmd[0], type(exc).__name__), file=sys.stderr)
        return 127


def find_executable(names):
    from shutil import which
    for name in names:
        path = which(name)
        if path:
            return path
    return None


# ---------------------------------------------------------------- text metrics

_FONT_FILE_CANDIDATES = [
    # Windows
    r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simhei.ttf", r"C:\Windows\Fonts\arial.ttf",
    # Linux
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    # macOS
    "/System/Library/Fonts/PingFang.ttc", "/System/Library/Fonts/Helvetica.ttc",
]
_FONT_CACHE = {}


def _load_font(size_px: float):
    try:
        from PIL import ImageFont  # type: ignore
    except Exception:
        return None
    for path in _FONT_FILE_CANDIDATES:
        if os.path.exists(path):
            key = (path, size_px)
            if key not in _FONT_CACHE:
                try:
                    _FONT_CACHE[key] = ImageFont.truetype(path, int(max(8, round(size_px))))
                except Exception:
                    _FONT_CACHE[key] = None
            if _FONT_CACHE[key] is not None:
                return _FONT_CACHE[key]
    return None


def measure_text(text: str, size_px: float) -> float:
    """Approximate rendered width in px. Uses Pillow when a font file is available."""
    text = "" if text is None else str(text)
    if not text:
        return 0.0
    font = _load_font(size_px)
    if font is not None:
        try:
            return float(font.getlength(text))
        except Exception:
            pass
    width = 0.0
    for ch in text:
        if ord(ch) > 0x2E80:  # CJK and full-width punctuation
            width += 1.0
        elif ch in " il.,:;'|!":
            width += 0.28
        elif ch.isupper():
            width += 0.68
        elif ch.isdigit():
            width += 0.56
        else:
            width += 0.52
    return width * size_px


def escape_xml(text: str) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


# ---------------------------------------------------------------- assets

def normalize_assets_map(data, base_dir: str = None):
    """Bring an assets map of any common shape to {"version": 1, "objects": {type: {asset, source, ...}}}.

    Accepted shapes: the native form; {type: "path.svg"}; {"assets": {type: path} | [ {object|type|for, file|path|asset|href} ]};
    a list of such records. Relative paths are resolved against base_dir when given.
    """
    if not isinstance(data, dict):
        data = {"assets": data}
    objects = {}
    raw_objects = data.get("objects")
    if isinstance(raw_objects, dict) and all(isinstance(v, dict) for v in raw_objects.values()):
        objects.update(raw_objects)
    else:
        if isinstance(raw_objects, dict):
            candidates = raw_objects
        else:
            candidates = []
            for key in ("assets", "mapping", "materials", "素材"):
                if key in data:
                    candidates = data[key]
                    break
            else:
                foreign = {k: v for k, v in data.items() if k not in ("version", "style_name", "rules", "builtin_icons_used", "style_prompt_suffix")}
                if foreign and all(isinstance(v, (str, dict)) for v in foreign.values()):
                    candidates = foreign
        if isinstance(candidates, dict):
            candidates = [dict({"object": k}, **(v if isinstance(v, dict) else {"asset": v})) for k, v in candidates.items()]
        for rec in candidates if isinstance(candidates, list) else []:
            if not isinstance(rec, dict):
                continue
            name = rec.get("object") or rec.get("type") or rec.get("object_type") or rec.get("for") or rec.get("applies_to") or rec.get("对象") or rec.get("name")
            path = rec.get("asset") or rec.get("file") or rec.get("path") or rec.get("href") or rec.get("文件")
            if not name or not path:
                continue
            entry = {k: v for k, v in rec.items() if k not in ("object", "type", "object_type", "for", "applies_to", "name")}
            entry["asset"] = path
            entry.setdefault("source", "provided")
            objects[canon_object(name)] = entry
    for key, entry in objects.items():
        p = entry.get("asset")
        if isinstance(p, str) and base_dir and not os.path.isabs(p) and not p.startswith("data:"):
            entry["asset"] = os.path.normpath(os.path.join(base_dir, p))
    result = {"version": data.get("version", 1), "objects": objects}
    for key in ("style_name", "rules", "builtin_icons_used", "style_prompt_suffix"):
        if key in data:
            result[key] = data[key]
    return result


def load_assets_map(path: str, base_dir: str = None):
    if path and os.path.exists(path):
        try:
            data = load_json(path) or {}
            if base_dir is None:
                base_dir = os.path.dirname(os.path.abspath(path))
            return normalize_assets_map(data, base_dir)
        except Exception as exc:
            print("  warning: could not read assets map %s: %s" % (path, exc), file=sys.stderr)
    return {"version": 1, "objects": {}}


def resolve_asset(object_type: str, assets_map: dict, base_dir: str):
    """Return (kind, path) for an object: ('svg'|'png', absolute path) or (None, reason).

    Priority: case-provided asset recorded in assets_map -> built-in icon library.
    """
    canon = canon_object(object_type)
    entry = (assets_map.get("objects") or {}).get(canon) or (assets_map.get("objects") or {}).get(str(object_type))
    if entry and entry.get("asset"):
        p = entry["asset"]
        if not os.path.isabs(p):
            p = os.path.join(base_dir, p)
        if os.path.exists(p):
            ext = os.path.splitext(p)[1].lower()
            if ext == ".svg":
                return "svg", p
            if ext in (".png", ".jpg", ".jpeg", ".webp"):
                return "png", p
        else:
            print("  warning: asset for %s listed but missing: %s" % (object_type, p), file=sys.stderr)
    icon = os.path.join(ICONS_DIR, canon + ".svg")
    if os.path.exists(icon):
        return "svg", icon
    return "svg", os.path.join(ICONS_DIR, "generic.svg")


def object_color(style: dict, object_type: str) -> str:
    palette = style.get("palette", {})
    canon = canon_object(object_type)
    mapping = palette.get("object_types") or {}
    if canon in mapping:
        return mapping[canon]
    roles = ["primary", "secondary", "accent", "highlight", "success", "purple", "teal", "indigo", "brown", "pink"]
    order = list(OBJECT_ALIASES.keys())
    try:
        idx = order.index(canon)
    except ValueError:
        idx = sum(ord(ch) for ch in canon)  # stable role for types outside the library
    role = roles[idx % len(roles)]
    return palette.get(role, "#2563EB")


def font_stack(style: dict) -> str:
    fam = style.get("typography", {}).get("family") or ["Arial", "sans-serif"]
    return ", ".join('"%s"' % f if " " in f and not f.startswith('"') else f for f in fam)


def data_uri(path: str) -> str:
    import base64
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    mime = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp"}.get(ext, "image/png")
    with open(path, "rb") as fh:
        return "data:%s;base64,%s" % (mime, base64.b64encode(fh.read()).decode("ascii"))


def icon_svg_group(object_type: str, style: dict, assets_map: dict, base_dir: str,
                   cx: float, cy: float, size: float, node_id: str = None):
    """Build an SVG <g> for an object icon centred at (cx, cy) with edge length `size`."""
    kind, path = resolve_asset(object_type, assets_map, base_dir)
    color = object_color(style, object_type)
    accent = style.get("palette", {}).get("accent", "#F59E0B")
    attrs = {'data-object': canon_object(object_type), 'data-node': '1'}
    if node_id:
        attrs['id'] = node_id
    if kind == "png":
        attrs.update({"x": fmt(cx - size / 2), "y": fmt(cy - size / 2), "width": fmt(size), "height": fmt(size),
                      "preserveAspectRatio": "xMidYMid meet", "{%s}href" % XLINK_NS: data_uri(path)})
        return ET.Element(q("image"), attrs)
    text = read_text(path)
    text = text.replace("#ICON_MAIN", color).replace("#ICON_ACCENT", accent)
    icon = ET.fromstring(text)
    vb = [float(v) for v in icon.get("viewBox", "0 0 24 24").replace(",", " ").split()]
    scale = size / max(vb[2], vb[3]) if len(vb) == 4 else size / 24.0
    # Library icons (data-icon) are drawn with a 1.5-unit stroke on a 24-unit grid; normalise them
    # to the series outline token. Any icon is compensated for the transform so that the rendered
    # stroke does not depend on the icon size.
    outline = float(style.get("strokes", {}).get("outline", 1.5))
    library_icon = icon.get("data-icon") is not None
    for el in icon.iter():
        sw = el.get("stroke-width")
        if sw:
            try:
                factor = (outline / 1.5) if library_icon else 1.0
                el.set("stroke-width", fmt(float(str(sw).replace("px", "")) * factor / scale))
            except ValueError:
                pass
    g = ET.Element(q("g"), attrs)
    g.set("transform", "translate(%s %s) scale(%s)" % (fmt(cx - size / 2), fmt(cy - size / 2), fmt(scale)))
    for child in list(icon):
        g.append(child)
    return g


def fmt(value) -> str:
    if abs(value - round(value)) < 1e-6:
        return str(int(round(value)))
    return ("%.2f" % value).rstrip("0").rstrip(".")


def identify_object(el, extra_names=()):
    """Canonical object type of an SVG group, or None when it cannot be recognised.

    Recognised through data-object, a <title>/<desc> child naming a known object type, id/class/
    icon tokens matching a known alias, or an exact match with a registered object name.
    """
    extra = {str(n).strip().lower() for n in extra_names if n}
    obj = el.get("data-object")
    if obj:
        return canon_object(obj)
    for child in el:
        if local(child.tag) in ("title", "desc") and child.text:
            found = match_object(child.text) or (canon_object(child.text) if child.text.strip().lower() in extra else None)
            if found:
                return found
    for token in (el.get("id", ""), el.get("class", ""), el.get("data-icon", "")):
        words = [w for w in re.split(r"[\s_\-.]+", token.lower()) if w]
        found = match_object(" ".join(words)) or next((match_object(w) for w in words if match_object(w)), None)
        if not found:
            found = next((canon_object(w) for w in words if w in extra), None)
        if found:
            return found
    return None


# ---------------------------------------------------------------- geometry

_NUM_RE = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def apply_transform(points, transform):
    """Apply an SVG transform list (translate/scale/rotate/matrix) to (x, y) points."""
    if not transform:
        return points
    for name, args in re.findall(r"(matrix|translate|scale|rotate)\s*\(([^)]*)\)", transform):
        nums = [float(x) for x in _NUM_RE.findall(args)]
        if name == "translate" and nums:
            tx, ty = nums[0], (nums[1] if len(nums) > 1 else 0)
            points = [(x + tx, y + ty) for x, y in points]
        elif name == "scale" and nums:
            sx = nums[0]
            sy = nums[1] if len(nums) > 1 else sx
            points = [(x * sx, y * sy) for x, y in points]
        elif name == "rotate" and nums:
            a = math.radians(nums[0])
            cx, cy = (nums[1], nums[2]) if len(nums) > 2 else (0, 0)
            ca, sa = math.cos(a), math.sin(a)
            points = [(cx + (x - cx) * ca - (y - cy) * sa, cy + (x - cx) * sa + (y - cy) * ca) for x, y in points]
        elif name == "matrix" and len(nums) == 6:
            a, b, c, d, e, f = nums
            points = [(a * x + c * y + e, b * x + d * y + f) for x, y in points]
    return points


def _numeric_len(value, default=0.0):
    try:
        return float(str(value).replace("px", ""))
    except ValueError:
        return default


def estimate_bbox(group):
    """Approximate bounding box (x0, y0, x1, y1) of an SVG group in the group's own coordinates.

    Uses circle/ellipse/rect/line/polyline/polygon/path coordinates (path control points included),
    text extents (approximate) and image boxes, with the transform chain of each descendant applied.
    """
    parent = {child: p for p in group.iter() for child in p}
    xs, ys = [], []
    for el in group.iter():
        tag = local(el.tag)
        a = el.attrib
        pts = []
        try:
            if tag == "circle":
                cx, cy, r = _numeric_len(a.get("cx")), _numeric_len(a.get("cy")), _numeric_len(a.get("r"))
                pts = [(cx - r, cy - r), (cx + r, cy + r)]
            elif tag == "ellipse":
                cx, cy, rx, ry = _numeric_len(a.get("cx")), _numeric_len(a.get("cy")), _numeric_len(a.get("rx")), _numeric_len(a.get("ry"))
                pts = [(cx - rx, cy - ry), (cx + rx, cy + ry)]
            elif tag == "rect":
                x, y, w, h = _numeric_len(a.get("x")), _numeric_len(a.get("y")), _numeric_len(a.get("width")), _numeric_len(a.get("height"))
                pts = [(x, y), (x + w, y + h)]
            elif tag == "line":
                pts = [(_numeric_len(a.get("x1")), _numeric_len(a.get("y1"))), (_numeric_len(a.get("x2")), _numeric_len(a.get("y2")))]
            elif tag in ("polyline", "polygon"):
                nums = [float(v) for v in _NUM_RE.findall(a.get("points", ""))]
                pts = list(zip(nums[0::2], nums[1::2]))
            elif tag == "path":
                nums = [float(v) for v in _NUM_RE.findall(a.get("d", ""))]
                pts = list(zip(nums[0::2], nums[1::2]))
            elif tag == "image":
                x, y = _numeric_len(a.get("x")), _numeric_len(a.get("y"))
                pts = [(x, y), (x + _numeric_len(a.get("width")), y + _numeric_len(a.get("height")))]
            elif tag == "use":
                x, y = _numeric_len(a.get("x")), _numeric_len(a.get("y"))
                pts = [(x, y), (x + _numeric_len(a.get("width"), 10), y + _numeric_len(a.get("height"), 10))]
            elif tag in ("text", "tspan"):
                x, y = _numeric_len(a.get("x")), _numeric_len(a.get("y"))
                size = _numeric_len(a.get("font-size"), 12)
                w = measure_text("".join(el.itertext()), size)
                pts = [(x, y - size), (x + w, y + size * 0.3)]
        except ValueError:
            pts = []
        chain, node = [], el
        while node is not None and node is not group:
            if node.get("transform"):
                chain.append(node.get("transform"))
            node = parent.get(node)
        for tr in reversed(chain):
            pts = apply_transform(pts, tr)
        xs.extend(p[0] for p in pts)
        ys.extend(p[1] for p in pts)
    if not xs or not ys:
        return None
    return min(xs), min(ys), max(xs), max(ys)
