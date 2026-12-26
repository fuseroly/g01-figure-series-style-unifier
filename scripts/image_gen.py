#!/usr/bin/env python3
"""image_gen.py - generate one object icon with the runtime's image model, in the series style.

Usage:
  python3 image_gen.py --object cell --out assets/cell.png [--prompt "..."] [--style style.json]
         [--map assets_map.json] [--size 1024] [--seed 7] [--model NAME]

Backend detection (first that is configured wins):
  1. OpenAI-compatible HTTP API   env IMAGE_API_BASE (e.g. https://host/v1), IMAGE_API_KEY, IMAGE_MODEL
                                   -> POST {IMAGE_API_BASE}/images/generations
  2. Command-line tool            env IMAGE_CLI, e.g. 'imgen --prompt-file {prompt_file} --out {out} --size {size}'
                                   (the prompt is passed through a file to avoid shell quoting)
  3. nothing configured           -> exit 3, so the caller falls back to the built-in SVG icons

The prompt is built as: <object description> + ", " + style.icon_style.style_prompt_suffix, so
every icon of the series shares one visual recipe. Post-processing (Pillow): trim the uniform
border, pad to a square, resize to style.icon_style.size, save PNG, record provenance in
assets_map.json. The API key is read from the environment and never printed or written.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import canon_object, load_json, save_json, sha256_file  # noqa: E402


def build_prompt(object_type, style, extra):
    suffix = style.get("icon_style", {}).get("style_prompt_suffix", "flat vector icon, plain white background, no text")
    desc = extra or "%s, scientific illustration icon" % str(object_type).replace("_", " ")
    return "%s, %s" % (desc, suffix)


def call_http(prompt, size, out_path, model, seed):
    base = os.environ.get("IMAGE_API_BASE", "").rstrip("/")
    key = os.environ.get("IMAGE_API_KEY", "")
    if not base or not key:
        return False, "IMAGE_API_BASE / IMAGE_API_KEY not set"
    model = model or os.environ.get("IMAGE_MODEL", "")
    payload = {"model": model, "prompt": prompt, "n": 1, "size": "%dx%d" % (size, size)}
    if seed is not None:
        payload["seed"] = int(seed)
    body = json.dumps(payload).encode("utf-8")
    last = ""
    for path in ("/images/generations",):
        req = urllib.request.Request(base + path, data=body, method="POST",
                                     headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=180) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as exc:
            last = "HTTP %s: %s" % (exc.code, exc.read().decode("utf-8", "replace")[:200])
            continue
        except Exception as exc:
            last = "%s: %s" % (type(exc).__name__, exc)
            continue
        items = data.get("data") or data.get("images") or []
        if not items:
            return False, "no image in response: %s" % json.dumps(data)[:200]
        item = items[0] if isinstance(items[0], dict) else {"url": items[0]}
        if item.get("b64_json") or item.get("b64") or item.get("base64"):
            raw = base64.b64decode(item.get("b64_json") or item.get("b64") or item.get("base64"))
        elif item.get("url"):
            with urllib.request.urlopen(urllib.request.Request(item["url"]), timeout=180) as resp:
                raw = resp.read()
        else:
            return False, "response has neither b64 nor url: %s" % json.dumps(item)[:200]
        with open(out_path, "wb") as fh:
            fh.write(raw)
        return True, "model=%s" % (model or data.get("model", "?"))
    return False, last


def call_cli(prompt, size, out_path, seed):
    template = os.environ.get("IMAGE_CLI", "").strip()
    if not template:
        return False, "IMAGE_CLI not set"
    prompt_file = out_path + ".prompt.txt"
    with open(prompt_file, "w", encoding="utf-8") as fh:
        fh.write(prompt)
    cmd = template.format(prompt_file=prompt_file, out=out_path, size=size, seed="" if seed is None else seed, prompt=prompt)
    import shlex
    import subprocess
    args = shlex.split(cmd, posix=(os.name != "nt"))
    proc = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300)
    if proc.returncode != 0 or not os.path.isfile(out_path):
        return False, "exit %d" % proc.returncode
    return True, "cli"


def postprocess(path, target_size, background):
    try:
        from PIL import Image, ImageChops  # type: ignore
    except Exception:
        return "Pillow not available; image kept as generated"
    img = Image.open(path)
    img = img.convert("RGBA")
    # make near-white (or the configured background) pixels transparent so trimming works
    bg_rgb = tuple(int(background[i:i + 2], 16) for i in (1, 3, 5)) if isinstance(background, str) and len(background) == 7 else (255, 255, 255)
    px = img.load()
    width, height = img.size
    for y in range(height):
        for x in range(width):
            r, g, b, a = px[x, y]
            if abs(r - bg_rgb[0]) < 12 and abs(g - bg_rgb[1]) < 12 and abs(b - bg_rgb[2]) < 12:
                px[x, y] = (r, g, b, 0)
    bbox = img.getbbox()
    if bbox:
        img = img.crop(bbox)
    side = max(img.size)
    canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    canvas.paste(img, ((side - img.size[0]) // 2, (side - img.size[1]) // 2))
    canvas = canvas.resize((target_size, target_size), Image.LANCZOS)
    canvas.save(path, "PNG")
    return "trimmed and resized to %dpx" % target_size


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--object", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--prompt", default="")
    ap.add_argument("--style", default=None)
    ap.add_argument("--map", help="assets_map.json to update (created if missing)")
    ap.add_argument("--size", type=int, default=None, help="request size (default 1024)")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--model")
    args = ap.parse_args()

    style = load_json(args.style) if args.style and os.path.isfile(args.style) else {}
    canon = canon_object(args.object)
    req_size = args.size or 1024
    final_size = int(style.get("icon_style", {}).get("size", 512))
    prompt = build_prompt(canon, style, args.prompt)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)

    ok, info = call_http(prompt, req_size, args.out, args.model, args.seed)
    if not ok:
        ok, info = call_cli(prompt, req_size, args.out, args.seed)
    if not ok:
        print("image generation unavailable: %s" % info)
        print("set IMAGE_API_BASE/IMAGE_API_KEY/IMAGE_MODEL or IMAGE_CLI, or use the built-in SVG icons")
        return 3
    note = postprocess(args.out, final_size, style.get("icon_style", {}).get("background", "#FFFFFF"))
    entry = {"asset": os.path.relpath(args.out, os.path.dirname(os.path.abspath(args.map or args.out))).replace("\\", "/") if args.map else os.path.basename(args.out),
             "source": "generated", "prompt": prompt, "seed": args.seed, "sha256": sha256_file(args.out),
             "size": [final_size, final_size], "backend": info}
    if args.map:
        amap = load_json(args.map) if os.path.isfile(args.map) else {"version": 1, "objects": {}}
        amap.setdefault("objects", {})[canon] = entry
        amap["style_prompt_suffix"] = style.get("icon_style", {}).get("style_prompt_suffix")
        save_json(args.map, amap)
    print("generated %s for object '%s' (%s; %s)" % (args.out, canon, info, note))
    return 0


if __name__ == "__main__":
    sys.exit(main())
