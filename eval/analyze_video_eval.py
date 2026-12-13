"""Score and compare rendered eval sets (docs/VIDEO_LORA_PLAN.md, phase 5). Needs only ffmpeg; OCR needs `tesseract` on PATH.

  python eval/analyze_video_eval.py baseline                 # report + contact sheet for one set
  python eval/analyze_video_eval.py baseline lora_v1         # also a side-by-side sheet and a comparison table

Reads output/eval/<label>/*.mp4|webm|gif and writes, next to them:
  report.csv      per clip: motion (mean YDIF), flicker (brightness pulsing between neighbouring frames, lower = steadier),
                  text_words (words of 3+ letters OCR finds in 3 frames; lower = fewer drawn words; blank = no tesseract)
  summary.md      averages per prompt group (doc/ppl/obj/env/abs) and overall
  contact_<label>.png                 one frame per clip, 6 per row, in report.csv order
  compare_<a>_vs_<b>.png + compare_<a>_vs_<b>.md   same clip from both sets side by side (left = a), plus deltas
Numbers are a screen, not a verdict: a person still watches the clips.
"""
from __future__ import annotations

import argparse
import csv
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
VIDEO_EXTS = {".mp4", ".webm", ".gif", ".mov", ".mkv"}
CELL = 256
OCR_FRAMES = 3


def find_ffmpeg() -> str:
    try:
        from core.binaries import resolve_ffmpeg

        found = resolve_ffmpeg()
        path = getattr(found, "path", None)
        if path:
            return str(path)
    except Exception:  # noqa: BLE001 - fall back to PATH
        pass
    path = shutil.which("ffmpeg")
    if not path:
        raise SystemExit("ffmpeg not found (install it or set it in OpenAuteur settings).")
    return path


def run(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=check)


def motion_stats(ffmpeg: str, clip: Path) -> tuple[float, float]:
    """(motion, flicker) from ffmpeg's signalstats.

    motion = mean YDIF (mean luma change from the previous frame).
    flicker = mean |YAVG[i] - (YAVG[i-1] + YAVG[i+1]) / 2|: how much the frame's average brightness jumps against its
    neighbours. Smooth fades and camera moves score low; frame-to-frame brightness pulsing scores high."""
    out = run([ffmpeg, "-v", "error", "-i", str(clip), "-vf", "signalstats,metadata=mode=print:file=-", "-an", "-f", "null", "-"],
             check=False).stdout
    ydif = [float(m) for m in re.findall(r"lavfi\.signalstats\.YDIF=([0-9.eE+-]+)", out)][1:]
    yavg = [float(m) for m in re.findall(r"lavfi\.signalstats\.YAVG=([0-9.eE+-]+)", out)]
    if len(ydif) < 2 or len(yavg) < 3:
        return 0.0, 0.0
    flicker = sum(abs(yavg[i] - (yavg[i - 1] + yavg[i + 1]) / 2) for i in range(1, len(yavg) - 1)) / (len(yavg) - 2)
    return sum(ydif) / len(ydif), flicker


def extract_frame(ffmpeg: str, clip: Path, out: Path, at: float | None = None, size: int | None = None) -> bool:
    cmd = [ffmpeg, "-v", "error", "-y"]
    if at:
        cmd += ["-ss", f"{at:.2f}"]
    cmd += ["-i", str(clip), "-frames:v", "1"]
    if size:
        cmd += ["-vf", f"scale={size}:{size}:force_original_aspect_ratio=decrease,pad={size}:{size}:(ow-iw)/2:(oh-ih)/2:black"]
    run(cmd + [str(out)], check=False)
    return out.exists()


def duration(ffmpeg: str, clip: Path) -> float:
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", run([ffmpeg, "-i", str(clip)], check=False).stderr)
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0.0


def ocr_words(ffmpeg: str, tesseract: str | None, clip: Path, tmp: Path) -> int | None:
    if not tesseract:
        return None
    length = duration(ffmpeg, clip)
    words: set[str] = set()
    for i in range(OCR_FRAMES):
        frame = tmp / f"ocr_{i}.png"
        frame.unlink(missing_ok=True)
        if extract_frame(ffmpeg, clip, frame, at=length * (i + 0.5) / OCR_FRAMES if length else None):
            text = run([tesseract, str(frame), "stdout", "--psm", "11"], check=False).stdout
            words |= {w.lower() for w in re.findall(r"[A-Za-z]{3,}", text)}
    return len(words)


def tile(ffmpeg: str, images: list[Path], columns: int, out: Path) -> None:
    if not images:
        return
    with tempfile.TemporaryDirectory() as d:
        for i, img in enumerate(images):
            shutil.copy(img, Path(d) / f"t_{i:04d}.png")
        rows = -(-len(images) // columns)
        run([ffmpeg, "-v", "error", "-y", "-framerate", "1", "-i", str(Path(d) / "t_%04d.png"),
             "-vf", f"tile={columns}x{rows}", "-frames:v", "1", str(out)])


def clips_of(label_dir: Path) -> list[Path]:
    return sorted(p for p in label_dir.iterdir() if p.suffix.lower() in VIDEO_EXTS)


def analyse(label: str, ffmpeg: str, tesseract: str | None) -> list[dict]:
    label_dir = ROOT / "output" / "eval" / label
    if not label_dir.is_dir():
        raise SystemExit(f"No clips in {label_dir}")
    rows = []
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        thumbs = []
        for clip in clips_of(label_dir):
            motion, flicker = motion_stats(ffmpeg, clip)
            words = ocr_words(ffmpeg, tesseract, clip, tmp)
            thumb = tmp / f"thumb_{clip.stem}.png"
            if extract_frame(ffmpeg, clip, thumb, at=duration(ffmpeg, clip) / 2 or None, size=CELL):
                thumbs.append(thumb)
            rows.append({"clip": clip.stem, "group": clip.stem.split("_")[0], "motion": round(motion, 3),
                         "flicker": round(flicker, 3), "text_words": "" if words is None else words})
            print(f'{label}: {clip.stem} motion={motion:.2f} flicker={flicker:.2f} text={words}', flush=True)
        tile(ffmpeg, thumbs, 6, label_dir / f"contact_{label}.png")
    with open(label_dir / "report.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["clip", "group", "motion", "flicker", "text_words"])
        w.writeheader()
        w.writerows(rows)
    (label_dir / "summary.md").write_text(summary_md(label, rows), encoding="utf-8")
    return rows


def mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 3) if values else None


def group_means(rows: list[dict]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for key in sorted({r["group"] for r in rows}) + ["all"]:
        sel = [r for r in rows if key == "all" or r["group"] == key]
        out[key] = {"n": len(sel), "motion": mean([r["motion"] for r in sel]), "flicker": mean([r["flicker"] for r in sel]),
                    "text_words": mean([r["text_words"] for r in sel if r["text_words"] != ""])}
    return out


def summary_md(label: str, rows: list[dict]) -> str:
    lines = [f"# {label}", "", "| group | clips | motion | flicker | text words |", "|---|---|---|---|---|"]
    for key, g in group_means(rows).items():
        lines.append(f'| {key} | {g["n"]} | {g["motion"]} | {g["flicker"]} | {"n/a" if g["text_words"] is None else g["text_words"]} |')
    return "\n".join(lines) + "\n"


def compare(a: str, b: str, rows_a: list[dict], rows_b: list[dict], ffmpeg: str) -> None:
    dir_a, dir_b = (ROOT / "output" / "eval" / x for x in (a, b))
    ga, gb = group_means(rows_a), group_means(rows_b)
    lines = [f"# {a} (left) vs {b} (right)", "", "Lower is better for flicker and text words. Motion should stay similar.", "",
             f"| group | motion {a} | motion {b} | flicker {a} | flicker {b} | text {a} | text {b} |", "|---|---|---|---|---|---|---|"]
    for key in ga:
        if key in gb:
            lines.append(f'| {key} | {ga[key]["motion"]} | {gb[key]["motion"]} | {ga[key]["flicker"]} | {gb[key]["flicker"]} | '
                         f'{ga[key]["text_words"] or "n/a"} | {gb[key]["text_words"] or "n/a"} |')
    common = sorted({r["clip"] for r in rows_a} & {r["clip"] for r in rows_b})
    by_a = {r["clip"]: r for r in rows_a}
    by_b = {r["clip"]: r for r in rows_b}
    lines += ["", "Sheet order (left to right, 3 pairs per row):", ""]
    pairs = []
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        for stem in common:
            clips = {}
            for tag, folder in (("a", dir_a), ("b", dir_b)):
                clips[tag] = next((p for p in clips_of(folder) if p.stem == stem), None)
            if not all(clips.values()):
                continue
            imgs = []
            for tag in ("a", "b"):
                img = tmp / f"{stem}_{tag}.png"
                if not extract_frame(ffmpeg, clips[tag], img, at=duration(ffmpeg, clips[tag]) / 2 or None, size=CELL):
                    break
                imgs.append(img)
            if len(imgs) == 2:
                pair = tmp / f"{stem}_pair.png"
                run([ffmpeg, "-v", "error", "-y", "-i", str(imgs[0]), "-i", str(imgs[1]), "-filter_complex", "hstack", str(pair)])
                pairs.append(pair)
                ra, rb = by_a[stem], by_b[stem]
                lines.append(f'- {stem}: flicker {ra["flicker"]} -> {rb["flicker"]}, text {ra["text_words"]} -> {rb["text_words"]}')
        out_dir = dir_b
        tile(ffmpeg, pairs, 3, out_dir / f"compare_{a}_vs_{b}.png")
    (out_dir / f"compare_{a}_vs_{b}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {out_dir / f'compare_{a}_vs_{b}.png'} and .md")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("labels", nargs="+", help="one label, or two to compare (first = baseline)")
    args = ap.parse_args()
    if len(args.labels) > 2:
        ap.error("give one or two labels")
    ffmpeg = find_ffmpeg()
    tesseract = shutil.which("tesseract")
    if not tesseract:
        print("tesseract not found: the text_words column stays empty (text must be judged by eye). "
              "Installing it is optional and needs your OK.", file=sys.stderr)
    results = [analyse(label, ffmpeg, tesseract) for label in args.labels]
    if len(args.labels) == 2:
        compare(args.labels[0], args.labels[1], results[0], results[1], ffmpeg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
