"""Evaluasi 4-Fold Leave-One-Person-Out (LOPO) untuk SignCare (PRD Metrik #1 & #4).

Melatih `MobileNetV1Tiny` (`data/model_arch.py`) pada 3 subjek dan menguji pada 1 subjek
yang belum pernah dilihat model, diulang untuk keempat subjek (`P1`..`P4`). Mendukung
perbandingan langsung `--no-augment` vs `--augment` menggunakan transformasi bebas
data-leakage dari `data/augment.py`.

Contoh penggunaan:
    python data/train_lopo.py --no-augment --epochs 25
    python data/train_lopo.py --augment --epochs 25
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import sys
import time
from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import torch
import torch.nn as nn
from PIL import Image
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    precision_recall_fscore_support,
)
from torch.utils.data import DataLoader, Dataset

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from data.augment import build_eval_transform, build_train_transform
from data.model_arch import MobileNetV1Tiny, SIGNCARE_CLASSES

DEFAULT_CSV_PATH = ROOT_DIR / "dataset" / "dataset_metadata.csv"
DEFAULT_IMG_DIR = ROOT_DIR / "dataset" / "images"
DEFAULT_REPORT_DIR = ROOT_DIR / "data" / "reports"

LABEL_TO_IDX: dict[str, int] = {lbl: idx for idx, lbl in enumerate(SIGNCARE_CLASSES)}


class SignCareBedDataset(Dataset):
    """Dataset citra kasur dengan caching gambar di RAM agar training CPU cepat."""

    def __init__(
        self,
        records: list[dict[str, Any]],
        transform: Any,
    ) -> None:
        self.records = records
        self.transform = transform

    def __len__(self) -> int:
        return len(self.records)

    def __getitem__(self, idx: int) -> tuple[torch.Tensor, int]:
        rec = self.records[idx]
        tensor = self.transform(rec["image"])
        return tensor, rec["label_idx"]


def set_seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def load_records(csv_path: Path, img_dir: Path) -> list[dict[str, Any]]:
    """Muat metadata CSV dan gambar RGB ke memori."""
    with csv_path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    records: list[dict[str, Any]] = []
    for row in rows:
        label = row["label"]
        if label not in LABEL_TO_IDX:
            raise ValueError(f"Label tidak dikenal di CSV: {label!r}")
        img_path = img_dir / row["image_id"]
        if not img_path.exists():
            raise FileNotFoundError(f"Gambar tidak ditemukan: {img_path}")
        with Image.open(img_path) as im:
            rgb = im.convert("RGB").copy()
        records.append(
            {
                "image_id": row["image_id"],
                "person_id": row["person_id"],
                "label": label,
                "label_idx": LABEL_TO_IDX[label],
                "image": rgb,
            }
        )
    return records


def train_one_fold(
    train_records: list[dict[str, Any]],
    test_records: list[dict[str, Any]],
    args: argparse.Namespace,
    device: torch.device,
) -> tuple[np.ndarray, np.ndarray, float]:
    """Latih 1 fold LOPO dan kembalikan `(y_true, y_pred, train_loss)` pada test set."""
    train_tf = build_train_transform(image_size=args.image_size, augment=args.augment)
    eval_tf = build_eval_transform(image_size=args.image_size)

    train_loader = DataLoader(
        SignCareBedDataset(train_records, train_tf),
        batch_size=args.batch_size,
        shuffle=True,
        num_workers=0,
    )
    test_loader = DataLoader(
        SignCareBedDataset(test_records, eval_tf),
        batch_size=args.batch_size,
        shuffle=False,
        num_workers=0,
    )

    model = MobileNetV1Tiny(
        num_classes=len(SIGNCARE_CLASSES),
        alpha=args.alpha,
        in_channels=3,
        dropout=args.dropout,
    ).to(device)

    weights = torch.ones(len(SIGNCARE_CLASSES), dtype=torch.float32, device=device)
    weights[LABEL_TO_IDX["Tolong"]] = args.tolong_weight
    criterion = nn.CrossEntropyLoss(weight=weights)
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=1e-4)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=args.epochs)

    last_loss = 0.0
    for _epoch in range(args.epochs):
        model.train()
        running_loss = 0.0
        total_items = 0
        for x, y in train_loader:
            x, y = x.to(device), y.to(device)
            optimizer.zero_grad()
            logits = model(x)
            loss = criterion(logits, y)
            loss.backward()
            optimizer.step()
            running_loss += float(loss.item()) * x.size(0)
            total_items += x.size(0)
        scheduler.step()
        last_loss = running_loss / max(1, total_items)

    model.eval()
    y_true_list: list[int] = []
    y_pred_list: list[int] = []
    with torch.no_grad():
        for x, y in test_loader:
            x = x.to(device)
            preds = model(x).argmax(dim=1).cpu().tolist()
            y_pred_list.extend(preds)
            y_true_list.extend(y.tolist())

    return np.array(y_true_list), np.array(y_pred_list), last_loss


def compute_fold_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, Any]:
    """Hitung Accuracy, Macro P/R/F1, Recall Tolong, dan False Positive Netral->Tolong."""
    acc = float(accuracy_score(y_true, y_pred))
    macro_p, macro_r, macro_f1, _ = precision_recall_fscore_support(
        y_true, y_pred, average="macro", zero_division=0
    )
    _, per_r, _, _ = precision_recall_fscore_support(
        y_true, y_pred, labels=list(range(len(SIGNCARE_CLASSES))), zero_division=0
    )
    cm = confusion_matrix(y_true, y_pred, labels=list(range(len(SIGNCARE_CLASSES))))
    netral_idx = LABEL_TO_IDX["Netral"]
    tolong_idx = LABEL_TO_IDX["Tolong"]
    netral_total = int(cm[netral_idx].sum())
    netral_to_tolong = int(cm[netral_idx, tolong_idx])
    fpr_tolong = (netral_to_tolong / netral_total) if netral_total else 0.0

    return {
        "accuracy": acc,
        "macro_precision": float(macro_p),
        "macro_recall": float(macro_r),
        "macro_f1": float(macro_f1),
        "tolong_recall": float(per_r[tolong_idx]),
        "netral_to_tolong_count": netral_to_tolong,
        "netral_total": netral_total,
        "netral_to_tolong_rate": float(fpr_tolong),
        "confusion_matrix": cm.tolist(),
    }


def save_confusion_matrix_plot(cm: np.ndarray, out_path: Path, title: str) -> None:
    """Simpan visualisasi Confusion Matrix sebagai PNG."""
    fig, ax = plt.subplots(figsize=(6, 5))
    im = ax.imshow(cm, interpolation="nearest", cmap="Blues")
    fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
    ticks = np.arange(len(SIGNCARE_CLASSES))
    ax.set_xticks(ticks, labels=SIGNCARE_CLASSES, rotation=20)
    ax.set_yticks(ticks, labels=SIGNCARE_CLASSES)
    ax.set_xlabel("Prediksi Model")
    ax.set_ylabel("Label Sebenarnya")
    ax.set_title(title)

    thresh = cm.max() / 2.0 if cm.max() > 0 else 0.5
    for i in range(cm.shape[0]):
        for j in range(cm.shape[1]):
            color = "white" if cm[i, j] > thresh else "black"
            ax.text(j, i, str(cm[i, j]), ha="center", va="center", color=color, fontsize=11)

    fig.tight_layout()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def run_lopo(args: argparse.Namespace) -> int:
    set_seed(args.seed)
    device = torch.device("cuda" if torch.cuda.is_available() and not args.cpu else "cpu")
    records = load_records(args.csv, args.img_dir)
    persons = sorted({r["person_id"] for r in records})

    mode_tag = "aug" if args.augment else "no_aug"
    print(f"=== SignCare 4-Fold LOPO Benchmark ({'AUGMENTED' if args.augment else 'BASELINE NO-AUG'}) ===")
    print(f"Device: {device} | Alpha: {args.alpha} | Epochs: {args.epochs} | Subjek: {persons}\n")

    t_start = time.perf_counter()
    all_true: list[np.ndarray] = []
    all_pred: list[np.ndarray] = []
    fold_results: list[dict[str, Any]] = []

    for test_person in persons:
        set_seed(args.seed)
        train_recs = [r for r in records if r["person_id"] != test_person]
        test_recs = [r for r in records if r["person_id"] == test_person]

        # Verifikasi ketat: subjek uji tidak boleh ada di training
        assert all(r["person_id"] != test_person for r in train_recs)

        y_true, y_pred, train_loss = train_one_fold(train_recs, test_recs, args, device)
        metrics = compute_fold_metrics(y_true, y_pred)
        metrics["test_person"] = test_person
        metrics["train_loss"] = round(train_loss, 4)
        fold_results.append(metrics)

        all_true.append(y_true)
        all_pred.append(y_pred)

        print(
            f"Fold Test={test_person} (n={len(test_recs)}) | "
            f"Acc={metrics['accuracy']:.1%} | MacroF1={metrics['macro_f1']:.1%} | "
            f"TolongRec={metrics['tolong_recall']:.1%} | "
            f"Netral->Tolong={metrics['netral_to_tolong_count']}/{metrics['netral_total']} | "
            f"Loss={train_loss:.4f}",
            flush=True,
        )

    agg_true = np.concatenate(all_true)
    agg_pred = np.concatenate(all_pred)
    agg_metrics = compute_fold_metrics(agg_true, agg_pred)
    elapsed = time.perf_counter() - t_start

    print("\n--- Ringkasan Agregat 4-Fold LOPO (320 sampel) ---")
    print(f"Accuracy          : {agg_metrics['accuracy']:.2%}")
    print(f"Macro Precision   : {agg_metrics['macro_precision']:.2%}")
    print(f"Macro Recall      : {agg_metrics['macro_recall']:.2%}")
    print(f"Macro F1-score    : {agg_metrics['macro_f1']:.2%}")
    print(f"Recall Tolong     : {agg_metrics['tolong_recall']:.2%}")
    print(
        f"Netral -> Tolong  : {agg_metrics['netral_to_tolong_count']}/{agg_metrics['netral_total']} "
        f"({agg_metrics['netral_to_tolong_rate']:.2%})"
    )
    print(f"Durasi Total      : {elapsed:.1f} dtk\n")
    print(
        classification_report(
            agg_true,
            agg_pred,
            labels=list(range(len(SIGNCARE_CLASSES))),
            target_names=list(SIGNCARE_CLASSES),
            zero_division=0,
        )
    )
    cm = np.array(agg_metrics["confusion_matrix"])
    print("Confusion Matrix (baris=Asli, kolom=Prediksi):", list(SIGNCARE_CLASSES))
    print(cm)

    report_dir = args.report_dir
    report_dir.mkdir(parents=True, exist_ok=True)
    cm_path = report_dir / f"cm_lopo_{mode_tag}_a{args.alpha}.png"
    json_path = report_dir / f"lopo_{mode_tag}_a{args.alpha}.json"

    save_confusion_matrix_plot(
        cm,
        cm_path,
        title=f"SignCare 4-Fold LOPO ({'Augmentasi' if args.augment else 'Tanpa Augmentasi'}, Acc={agg_metrics['accuracy']:.1%})",
    )
    summary_payload = {
        "mode": mode_tag,
        "alpha": args.alpha,
        "epochs": args.epochs,
        "batch_size": args.batch_size,
        "lr": args.lr,
        "tolong_weight": args.tolong_weight,
        "seed": args.seed,
        "duration_sec": round(elapsed, 2),
        "aggregate": agg_metrics,
        "folds": fold_results,
    }
    json_path.write_text(json.dumps(summary_payload, indent=2), encoding="utf-8")
    print(f"\nLaporan tersimpan: {json_path}")
    print(f"Confusion Matrix : {cm_path}")
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="SignCare 4-Fold LOPO PyTorch Trainer & Evaluator")
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV_PATH)
    parser.add_argument("--img-dir", type=Path, default=DEFAULT_IMG_DIR)
    parser.add_argument("--report-dir", type=Path, default=DEFAULT_REPORT_DIR)
    parser.add_argument("--augment", dest="augment", action="store_true", default=True,
                        help="Aktifkan augmentasi hanya pada training fold (default)")
    parser.add_argument("--no-augment", dest="augment", action="store_false",
                        help="Matikan augmentasi untuk baseline pembanding")
    parser.add_argument("--alpha", type=float, default=0.10, help="Width multiplier MobileNetV1 (0.10 / 0.25)")
    parser.add_argument("--image-size", type=int, default=96)
    parser.add_argument("--epochs", type=int, default=25)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--lr", type=float, default=1e-3)
    parser.add_argument("--dropout", type=float, default=0.2)
    parser.add_argument("--tolong-weight", type=float, default=1.0,
                        help="Bobot loss tambahan untuk kelas Tolong (default 1.0)")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--cpu", action="store_true", help="Paksa jalankan di CPU")
    return parser.parse_args()


if __name__ == "__main__":
    raise SystemExit(run_lopo(parse_args()))
