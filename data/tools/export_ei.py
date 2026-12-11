"""Siapkan folder upload Edge Impulse dari data/images + dataset_metadata.csv.

Hasil: data/edge_impulse/training/ dan data/edge_impulse/testing/, masing-masing berisi
salinan foto bernama "<Label>.<image_id>" plus `info.labels` (label + metadata
person_id/posture/lighting). Di Edge Impulse Studio (Data acquisition -> Add data ->
Upload data), upload tiap folder terpisah: mode "Select a folder", label "Infer from
filename", kategori "Training" untuk folder training/ dan "Test" untuk folder testing/.

LOPO (PRD metrik #1): satu orang jadi test set, sisanya training.
    python data/tools/export_ei.py --test-person P4
Tanpa --test-person: semua jadi training (untuk model final).
Hanya library bawaan Python.
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import sys
from collections import Counter
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent
CSV_PATH = DATA_DIR / "dataset_metadata.csv"
IMG_DIR = DATA_DIR / "images"
OUT_DIR = DATA_DIR / "edge_impulse"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--test-person", choices=["P1", "P2", "P3", "P4"],
                    help="orang yang dipakai sebagai test set (LOPO)")
    ap.add_argument("--out", type=Path, default=OUT_DIR)
    a = ap.parse_args()

    rows = list(csv.DictReader(CSV_PATH.open(encoding="utf-8")))
    if not rows:
        print("dataset_metadata.csv kosong")
        return 1
    if a.out.exists():
        shutil.rmtree(a.out)
    a.out.mkdir(parents=True)

    files: dict[str, list] = {"training": [], "testing": []}
    split, missing = Counter(), []
    for r in rows:
        src = IMG_DIR / r["image_id"]
        if not src.exists():
            missing.append(r["image_id"])
            continue
        name = f"{r['label']}.{r['image_id']}"
        cat = "testing" if r["person_id"] == a.test_person else "training"
        (a.out / cat).mkdir(exist_ok=True)
        shutil.copy2(src, a.out / cat / name)
        split[(cat, r["label"])] += 1
        files[cat].append({
            "path": name,
            "name": Path(name).stem,
            "category": cat,
            "label": {"type": "label", "label": r["label"]},
            "metadata": {k: r.get(k, "") for k in
                         ("person_id", "posture_bed", "lighting", "distance_cm", "led_assist")},
        })

    for cat, fl in files.items():
        if fl:
            (a.out / cat / "info.labels").write_text(
                json.dumps({"version": 1, "files": fl}, indent=1), encoding="utf-8")
    print(f"{sum(len(v) for v in files.values())} foto -> {a.out}")
    for cat in ("training", "testing"):
        c = {lb: n for (ct, lb), n in sorted(split.items()) if ct == cat}
        if c:
            print(f"  {cat:8s} {sum(c.values()):4d}  {c}")
    if missing:
        print(f"PERINGATAN: {len(missing)} foto di CSV tidak ditemukan, contoh {missing[:3]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
