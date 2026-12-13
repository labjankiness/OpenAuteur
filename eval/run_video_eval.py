"""Render the fixed video evaluation set (docs/VIDEO_LORA_PLAN.md, phase 1/5).

Needs a running ComfyUI (default http://127.0.0.1:8188) with the chosen model installed.
Usage (from the repo root):
  python eval/run_video_eval.py --label baseline --model wan22_5b
  python eval/run_video_eval.py --list            # no GPU needed: prints the prompt set
Output: output/eval/<label>/<prompt id>_s<seed>.<ext> + manifest.json (time per clip). Existing clips are skipped, so it resumes.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))


async def missing_files(model: dict, comfyui: str) -> list[dict]:
    """Catalog files ComfyUI does not list (skips a folder ComfyUI cannot list)."""
    from workers.visual_worker import ComfyUIClient

    missing = []
    async with ComfyUIClient(comfyui) as comfy:
        for f in model.get("files") or []:
            listed = await comfy.list_models(f["folder"])
            if listed is not None and f["file"] not in [x.replace("\\", "/") for x in listed]:
                missing.append(f)
    return missing


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="baseline")
    ap.add_argument("--model", default="wan22_5b", help="catalog model id")
    ap.add_argument("--preset", default="quality", choices=["fast", "quality"])
    ap.add_argument("--resolution", default="480p")
    ap.add_argument("--comfyui", default="http://127.0.0.1:8188")
    ap.add_argument("--only", help="comma-separated prompt ids")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()

    spec = json.loads((ROOT / "eval" / "video_prompts.json").read_text(encoding="utf-8"))
    items = spec["prompts"]
    if args.only:
        wanted = set(args.only.split(","))
        items = [p for p in items if p["id"] in wanted]
    if args.list:
        for p in items:
            print(f'{p["id"]:8} {p["aspect_ratio"]:5} {p["prompt"]}')
        print(f"{len(items)} prompts x {len(spec['seeds'])} seeds")
        return 0

    from core.model_catalog import get_model
    from workers.visual_worker import VideoOptions, generate_video

    model = get_model(args.model)
    if model is None:
        print(f"Unknown catalog model id: {args.model}", file=sys.stderr)
        return 2
    missing = await missing_files(model, args.comfyui)
    if missing:
        print(f"Model {args.model} is not fully installed in ComfyUI. Missing (ComfyUI models/<folder>/<file>, size):", file=sys.stderr)
        for f in missing:
            print(f'  {f["folder"]}/{f["file"]}  {f.get("size_gb", "?")} GB  {f.get("url", "")}', file=sys.stderr)
        print("Install them from OpenAuteur (Models page) or download them into those folders, then rerun.", file=sys.stderr)
        return 3
    options = VideoOptions(preset=args.preset, resolution=args.resolution, model=model)
    out_dir = ROOT / "output" / "eval" / args.label
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = out_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    for p in items:
        for seed in spec["seeds"]:
            key = f'{p["id"]}_s{seed}'
            if key in manifest and Path(manifest[key]["file"]).exists():
                continue
            start = time.monotonic()
            media = await generate_video(p["prompt"], spec["duration_sec"], p["aspect_ratio"], out_dir / key,
                                         args.comfyui, seed=seed, options=options)
            manifest[key] = {"file": str(media.path), "seconds": round(time.monotonic() - start, 1),
                             "model": args.model, "preset": args.preset, "resolution": args.resolution}
            manifest_path.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
            print(key, manifest[key]["seconds"], "s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
