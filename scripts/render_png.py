#!/usr/bin/env python3
"""render_png.py - rasterise an SVG to PNG with whatever renderer exists in the runtime.

Usage:
  python3 render_png.py IN.svg OUT.png [--width 1600] [--background "#FFFFFF"]

Backends are tried in this order and the first that produces a readable PNG wins:
  cairosvg (python)  ->  resvg CLI  ->  resvg_py (python)  ->  svglib+reportlab (python)
  ->  Inkscape  ->  Edge / Chrome headless screenshot  ->  ImageMagick
All external processes run without piped stdio, so the script also works in sandboxes
that forbid pipes. Exit 0 on success, 1 when no backend is available (the list of
attempts is printed so the agent can report the limitation honestly).
"""
from __future__ import annotations

import argparse
import base64
import os
import re
import shutil
import subprocess
import sys
import tempfile
from xml.etree import ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import find_executable, parse_svg, run_quiet  # noqa: E402


def svg_size(svg_path):
    try:
        root = parse_svg(svg_path)
        w, h = root.get("width"), root.get("height")
        vb = root.get("viewBox")
        if w and h:
            return float(re.sub(r"[^0-9.]", "", w) or 0), float(re.sub(r"[^0-9.]", "", h) or 0)
        if vb:
            parts = [float(v) for v in re.sub(r"[,]", " ", vb).split()]
            return parts[2], parts[3]
    except Exception:
        pass
    return 1200.0, 800.0


def png_ok(path):
    try:
        from PIL import Image  # type: ignore
        with Image.open(path) as im:
            im.verify()
        with Image.open(path) as im:
            return im.size
    except Exception:
        return None


def try_cairosvg(src, dst, width):
    try:
        import cairosvg  # type: ignore
    except Exception:
        return False
    cairosvg.svg2png(url=src, write_to=dst, output_width=int(width))
    return True


def try_resvg_py(src, dst, width):
    try:
        import resvg_py  # type: ignore
    except Exception:
        return False
    png = resvg_py.svg_to_bytes(svg_path=src, width=int(width))
    with open(dst, "wb") as fh:
        fh.write(bytes(png))
    return True


def try_svglib(src, dst, width):
    try:
        from svglib.svglib import svg2rlg  # type: ignore
        from reportlab.graphics import renderPM  # type: ignore
    except Exception:
        return False
    drawing = svg2rlg(src)
    if drawing is None:
        return False
    scale = width / float(drawing.width or 1)
    drawing.scale(scale, scale)
    drawing.width *= scale
    drawing.height *= scale
    renderPM.drawToFile(drawing, dst, fmt="PNG")
    return True


def browser_candidates():
    names = ["msedge", "chrome", "chromium", "google-chrome", "chromium-browser"]
    found = find_executable(names)
    if found:
        yield found
    for path in [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                 r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
                 r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                 r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                 "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                 "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"]:
        if os.path.exists(path):
            yield path


def try_browser(src, dst, width, height):
    for exe in browser_candidates():
        profile = tempfile.mkdtemp(prefix="render-profile-")
        cmd = [exe, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run", "--no-default-browser-check",
               "--user-data-dir=%s" % profile, "--window-size=%d,%d" % (int(width), int(height)),
               "--screenshot=%s" % os.path.abspath(dst), "file:///" + os.path.abspath(src).replace("\\", "/")]
        code = run_quiet(cmd, timeout=120)
        shutil.rmtree(profile, ignore_errors=True)
        if code == 0 and png_ok(dst):
            return True
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("output")
    ap.add_argument("--width", type=float, default=None, help="output width in px (default: SVG width, min 1200)")
    ap.add_argument("--background", default=None, help="ignored unless the renderer needs it")
    args = ap.parse_args()

    src, dst = os.path.abspath(args.input), os.path.abspath(args.output)
    w, h = svg_size(src)
    width = args.width or max(1200.0, w)
    height = width * (h / w) if w else width * 0.66
    attempts = []

    def attempt(name, fn):
        try:
            if fn():
                size = png_ok(dst)
                if size:
                    attempts.append((name, "ok %dx%d" % size))
                    return True
                attempts.append((name, "produced no readable PNG"))
        except Exception as exc:
            attempts.append((name, "%s: %s" % (type(exc).__name__, str(exc)[:120])))
            return False
        if all(a[0] != name for a in attempts):
            attempts.append((name, "not available"))
        return False

    resvg = find_executable(["resvg"])
    inkscape = find_executable(["inkscape", "inkscape.com"])
    magick = find_executable(["magick", "convert"])

    done = attempt("cairosvg", lambda: try_cairosvg(src, dst, width))
    if not done and resvg:
        done = attempt("resvg", lambda: run_quiet([resvg, "--width", str(int(width)), src, dst], timeout=120) == 0)
    if not done:
        done = attempt("resvg_py", lambda: try_resvg_py(src, dst, width))
    if not done:
        done = attempt("svglib", lambda: try_svglib(src, dst, width))
    if not done and inkscape:
        done = attempt("inkscape", lambda: run_quiet([inkscape, src, "--export-type=png", "--export-filename=%s" % dst,
                                                       "--export-width=%d" % int(width)], timeout=180) == 0)
    if not done:
        done = attempt("browser", lambda: try_browser(src, dst, width, height))
    if not done and magick:
        done = attempt("imagemagick", lambda: run_quiet([magick, "-background", "none", "-density", "200", src, dst], timeout=180) == 0)

    print("render %s -> %s" % (src, dst))
    for name, status in attempts:
        print("  %-12s %s" % (name, status))
    if done:
        print("  backend: %s" % attempts[-1][0])
        return 0
    print("  FAILED: no SVG rasteriser available in this runtime (tried: %s)" % ", ".join(a[0] for a in attempts))
    return 1


if __name__ == "__main__":
    sys.exit(main())
