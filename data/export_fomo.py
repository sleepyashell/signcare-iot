"""Export folder Object Detection (FOMO) siap upload ke Edge Impulse Studio.

Membaca koordinat kotak tangan dari `dataset/annotations_fomo.json` (hasil dari
`data/annotate_fomo.py`), melakukan augmentasi gambar + transformasi koordinat
kotak HANYA pada split `training/` (bebas data leakage), dan menulis manifest
resmi Edge Impulse `bounding_boxes.labels`.

Kelas `Netral` otomatis dimasukkan dengan array kosong `[]` sebagai negative/background
samples agar FOMO tidak memicu false positive saat aktivitas biasa di kasur.

Contoh penggunaan:
    # Uji 1 fold LOPO (test = P4, train = P1..P3 x 4 variasi)
    python data/export_fomo.py --test-person P4 --augment-train 3

    # Model final (semua P1..P4 masuk training)
    python data/export_fomo.py --augment-train 3
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import shutil
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw
from torchvision import transforms

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from data.augment import RandomGammaAndWarmth, RandomSensorNoiseAndBlur, seed_all

DEFAULT_CSV_PATH = ROOT_DIR / "dataset" / "dataset_metadata.csv"
DEFAULT_IMG_DIR = ROOT_DIR / "dataset" / "images"
DEFAULT_ANN_PATH = ROOT_DIR / "dataset" / "annotations_fomo.json"
DEFAULT_OUT_DIR = ROOT_DIR / "dataset" / "edge_impulse_fomo"

ACTIVE_CLASSES = ("Tolong", "Toilet", "Sakit")

_PHOTO_PIPELINE = transforms.Compose(
    [
        transforms.ColorJitter(
            brightness=0.25,
            contrast=0.25,
            saturation=0.20,
            hue=0.03,
        ),
        RandomGammaAndWarmth(gamma_range=(0.75, 1.45), warm_prob=0.25),
        RandomSensorNoiseAndBlur(noise_prob=0.40, blur_prob=0.25),
    ]
)


def _apply_affine_with_boxes(
    img: Image.Image,
    boxes: list[dict[str, Any]],
    flip_h: bool,
    scale: float,
    tx: float,
    ty: float,
) -> tuple[Image.Image, list[dict[str, Any]], bool]:
    """Terapkan flip horizontal + skala + translasi ke gambar dan bounding boxes.

    Mengembalikan `(img_out, new_boxes, is_valid)` di mana `is_valid=False` jika
    kotak aktif terpotong >20% keluar frame.
    """
    w, h = img.size
    out = img.convert("RGB")
    cur_boxes = [dict(b) for b in boxes]

    if flip_h:
        out = out.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        for b in cur_boxes:
            b["x"] = w - (b["x"] + b["width"])

    # Transformasi affine di sekitar pusat gambar: p' = scale * (p - c) + c + (tx, ty)
    cx, cy = w / 2.0, h / 2.0
    inv_s = 1.0 / scale
    # PIL transform AFFINE memetakan koordinat output (x', y') -> input (x, y)
    # x = inv_s * (x' - cx - tx) + cx
    a = inv_s
    b_coef = 0.0
    c = cx - inv_s * (cx + tx)
    d = 0.0
    e = inv_s
    f = cy - inv_s * (cy + ty)

    out = out.transform(
        (w, h),
        Image.Transform.AFFINE,
        (a, b_coef, c, d, e, f),
        resample=Image.Resampling.BILINEAR,
        fillcolor=(110, 110, 110),
    )

    transformed_boxes: list[dict[str, Any]] = []
    for box in cur_boxes:
        orig_area = max(1, box["width"] * box["height"])
        x1 = scale * (box["x"] - cx) + cx + tx
        y1 = scale * (box["y"] - cy) + cy + ty
        x2 = scale * (box["x"] + box["width"] - cx) + cx + tx
        y2 = scale * (box["y"] + box["height"] - cy) + cy + ty

        cx1 = max(0, min(w - 1, int(round(x1))))
        cy1 = max(0, min(h - 1, int(round(y1))))
        cx2 = max(0, min(w, int(round(x2))))
        cy2 = max(0, min(h, int(round(y2))))

        nw = cx2 - cx1
        nh = cy2 - cy1
        if nw < 12 or nh < 12 or (nw * nh) < 0.80 * orig_area:
            return out, [], False

        transformed_boxes.append(
            {
                "label": box["label"],
                "x": cx1,
                "y": cy1,
                "width": nw,
                "height": nh,
            }
        )

    return out, transformed_boxes, True


def augment_image_and_boxes(
    img: Image.Image,
    boxes: list[dict[str, Any]],
) -> tuple[Image.Image, list[dict[str, Any]]]:
    """Augmentasi satu foto beserta koordinat bounding box agar tangan tetap utuh."""
    flip_h = random.random() < 0.5
    w, h = img.size

    # Coba beberapa parameter translasi/skala aman; fallback ke flip saja jika rawan terpotong
    geom_img, geom_boxes = img, boxes
    for _ in range(5):
        scale = random.uniform(0.92, 1.06)
        tx = random.uniform(-0.08 * w, 0.08 * w)
        ty = random.uniform(-0.08 * h, 0.08 * h)
        cand_img, cand_boxes, ok = _apply_affine_with_boxes(img, boxes, flip_h, scale, tx, ty)
        if ok:
            geom_img, geom_boxes = cand_img, cand_boxes
            break
    else:
        geom_img, geom_boxes, _ = _apply_affine_with_boxes(img, boxes, flip_h, 1.0, 0.0, 0.0)

    final_img = _PHOTO_PIPELINE(geom_img)
    return final_img, geom_boxes


def render_fomo_preview(
    out_dir: Path,
    preview_path: Path = ROOT_DIR / "data" / "fomo_aug_preview.png",
) -> Path:
    """Buat preview grid dari hasil export FOMO (asli + kotak augmentasi)."""
    manifest = json.loads((out_dir / "training" / "bounding_boxes.labels").read_text(encoding="utf-8"))
    bb_map: dict[str, list[dict[str, Any]]] = manifest["boundingBoxes"]

    # Ambil 1 foto asli per kelas aktif beserta versi augmentasinya
    by_class: dict[str, list[str]] = {}
    for fname, boxes in bb_map.items():
        if not boxes or "_aug" in fname:
            continue
        lbl = boxes[0]["label"]
        if lbl not in by_class:
            stem = Path(fname).stem
            aug_names = sorted(k for k in bb_map if k.startswith(f"{stem}_aug"))
            by_class[lbl] = [fname] + aug_names[:3]

    if not by_class:
        raise ValueError("Tidak ditemukan bounding box di manifest training untuk preview.")

    tw, th = 240, 180
    pad = 8
    header_h = 22
    cols = max(len(v) for v in by_class.values())
    rows = list(by_class.items())
    canvas = Image.new("RGB", (pad + cols * (tw + pad), pad + len(rows) * (th + header_h + pad)), (20, 24, 32))
    draw = ImageDraw.Draw(canvas)

    for r_idx, (lbl, fnames) in enumerate(rows):
        y0 = pad + r_idx * (th + header_h + pad)
        for c_idx, fname in enumerate(fnames):
            x0 = pad + c_idx * (tw + pad)
            with Image.open(out_dir / "training" / fname) as im:
                vis = im.convert("RGB").copy()
            d_vis = ImageDraw.Draw(vis)
            for b in bb_map[fname]:
                d_vis.rectangle(
                    [b["x"], b["y"], b["x"] + b["width"], b["y"] + b["height"]],
                    outline=(56, 189, 248),
                    width=3,
                )
            tile = vis.resize((tw, th), Image.Resampling.BILINEAR)
            draw.text((x0 + 2, y0 + 4), f"{lbl}: {fname}", fill=(235, 240, 248))
            canvas.paste(tile, (x0, y0 + header_h))

    preview_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(preview_path, quality=92)
    return preview_path


def main() -> int:
    parser = argparse.ArgumentParser(description="SignCare Edge Impulse FOMO Exporter")
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV_PATH)
    parser.add_argument("--img-dir", type=Path, default=DEFAULT_IMG_DIR)
    parser.add_argument("--annotations", type=Path, default=DEFAULT_ANN_PATH)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--test-person", choices=["P1", "P2", "P3", "P4"],
                        help="Subjek yang ditahan sebagai test set (LOPO)")
    parser.add_argument("--augment-train", type=int, default=3,
                        help="Jumlah variasi augmentasi per foto di training (default 3)")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--allow-unannotated", action="store_true",
                        help="Lewati foto aktif yang belum punya kotak (untuk uji parsial)")
    parser.add_argument("--preview", action="store_true",
                        help="Buat gambar preview kotak augmentasi setelah export")
    args = parser.parse_args()

    if args.augment_train < 0:
        parser.error("--augment-train tidak boleh negatif")
    if not args.annotations.exists():
        print(f"File anotasi tidak ditemukan: {args.annotations}")
        print("Jalankan dulu: python data/annotate_fomo.py")
        return 1

    seed_all(args.seed)
    ann_data = json.loads(args.annotations.read_text(encoding="utf-8"))
    box_db: dict[str, list[dict[str, Any]]] = ann_data.get("boxes", {})

    with args.csv.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    missing_boxes = [
        r["image_id"] for r in rows
        if r["label"] in ACTIVE_CLASSES and not box_db.get(r["image_id"])
    ]
    if missing_boxes and not args.allow_unannotated:
        print(f"Masih ada {len(missing_boxes)} foto aktif belum dianotasi (contoh: {missing_boxes[:5]}).")
        print("Selesaikan di `python data/annotate_fomo.py` atau pakai `--allow-unannotated` untuk tes parsial.")
        return 1

    if args.out.exists():
        shutil.rmtree(args.out)
    args.out.mkdir(parents=True)

    manifests: dict[str, dict[str, list[dict[str, Any]]]] = {"training": {}, "testing": {}}
    person_by_file: dict[str, dict[str, str]] = {"training": {}, "testing": {}}
    counts: Counter = Counter()

    for r in rows:
        img_id = r["image_id"]
        label = r["label"]
        if label in ACTIVE_CLASSES and not box_db.get(img_id):
            continue

        src = args.img_dir / img_id
        if not src.exists():
            continue

        is_test = args.test_person is not None and r["person_id"] == args.test_person
        cat = "testing" if is_test else "training"
        (args.out / cat).mkdir(exist_ok=True)

        boxes = [] if label == "Netral" else [dict(b) for b in box_db[img_id]]
        shutil.copy2(src, args.out / cat / img_id)
        manifests[cat][img_id] = boxes
        person_by_file[cat][img_id] = r["person_id"]
        counts[(cat, label)] += 1

        if not is_test and args.augment_train > 0:
            stem = Path(img_id).stem
            with Image.open(src) as im:
                rgb = im.convert("RGB")
                for aug_idx in range(1, args.augment_train + 1):
                    aug_name = f"{stem}_aug{aug_idx:02d}.jpg"
                    aug_img, aug_boxes = augment_image_and_boxes(rgb, boxes)
                    aug_img.save(args.out / "training" / aug_name, quality=92)
                    manifests["training"][aug_name] = aug_boxes
                    person_by_file["training"][aug_name] = r["person_id"]
                    counts[("training", label)] += 1

    # Verifikasi anti-leakage ketat
    if args.test_person is not None:
        assert all(p != args.test_person for p in person_by_file["training"].values()), "Data leakage di training!"
        assert all(p == args.test_person for p in person_by_file["testing"].values()), "Person salah di testing!"
        assert all("_aug" not in fn for fn in manifests["testing"]), "File augmentasi masuk ke testing!"

    for cat, bb_map in manifests.items():
        if not bb_map:
            continue
        payload = {
            "version": 1,
            "type": "bounding-box-labels",
            "boundingBoxes": bb_map,
        }
        (args.out / cat / "bounding_boxes.labels").write_text(
            json.dumps(payload, indent=2),
            encoding="utf-8",
        )

    total = sum(len(v) for v in manifests.values())
    print(f"FOMO Export selesai: {total} foto -> {args.out}")
    for cat in ("training", "testing"):
        sub = {lb: n for (ct, lb), n in sorted(counts.items()) if ct == cat}
        if sub:
            print(f"  {cat:8s} ({sum(sub.values()):4d} foto): {sub}")

    if args.preview and manifests["training"]:
        prev = render_fomo_preview(args.out)
        print(f"Preview kotak FOMO tersimpan ke: {prev}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
