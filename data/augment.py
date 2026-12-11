"""Modul augmentasi citra bebas data-leakage untuk dataset SignCare.

Mendukung dua jalur dari satu sumber transformasi yang konsisten:
1. On-the-fly PyTorch transform (`build_train_transform`, `build_eval_transform`)
   untuk training & evaluasi 4-fold LOPO di `data/train_lopo.py`.
2. Offline PIL augmentation (`augment_pil_image`) untuk export folder Edge Impulse
   di `dataset/tools/export_ei.py` (hanya split training).

Contoh penggunaan:
    python data/augment.py --preview --out data/aug_preview.png
"""

from __future__ import annotations

import argparse
import csv
import random
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from torchvision import transforms
from torchvision.transforms import InterpolationMode

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CSV_PATH = ROOT_DIR / "dataset" / "dataset_metadata.csv"
DEFAULT_IMG_DIR = ROOT_DIR / "dataset" / "images"


class RandomGammaAndWarmth:
    """Simulasi variasi pencahayaan ruangan & bias cahaya hangat LED redup."""

    def __init__(
        self,
        gamma_range: tuple[float, float] = (0.75, 1.45),
        warm_prob: float = 0.25,
    ) -> None:
        self.gamma_range = gamma_range
        self.warm_prob = warm_prob

    def __call__(self, img: Image.Image) -> Image.Image:
        arr = np.asarray(img, dtype=np.float32) / 255.0
        gamma = random.uniform(*self.gamma_range)
        arr = np.power(np.clip(arr, 0.0, 1.0), gamma)

        if random.random() < self.warm_prob:
            # Sedikit penguatan kanal merah/hijau untuk meniru LED redup hangat
            tint = np.array([1.06, 1.01, 0.90], dtype=np.float32)
            arr = np.clip(arr * tint, 0.0, 1.0)

        return Image.fromarray((arr * 255.0).astype(np.uint8), mode="RGB")


class RandomSensorNoiseAndBlur:
    """Simulasi grain sensor OV2640 dan motion blur halus tanpa sharpening."""

    def __init__(
        self,
        noise_prob: float = 0.40,
        noise_std_range: tuple[float, float] = (0.01, 0.025),
        blur_prob: float = 0.25,
        blur_radius_range: tuple[float, float] = (0.3, 0.8),
    ) -> None:
        self.noise_prob = noise_prob
        self.noise_std_range = noise_std_range
        self.blur_prob = blur_prob
        self.blur_radius_range = blur_radius_range

    def __call__(self, img: Image.Image) -> Image.Image:
        out = img
        if random.random() < self.blur_prob:
            radius = random.uniform(*self.blur_radius_range)
            out = out.filter(ImageFilter.GaussianBlur(radius=radius))

        if random.random() < self.noise_prob:
            arr = np.asarray(out, dtype=np.float32) / 255.0
            sigma = random.uniform(*self.noise_std_range)
            noise = np.random.normal(0.0, sigma, size=arr.shape).astype(np.float32)
            arr = np.clip(arr + noise, 0.0, 1.0)
            out = Image.fromarray((arr * 255.0).astype(np.uint8), mode="RGB")

        return out


def build_pil_augment_pipeline(
    target_size: tuple[int, int] | None = None,
) -> transforms.Compose:
    """Bangun pipeline augmentasi PIL yang menjaga siluet tangan tetap utuh.

    Args:
        target_size: Opsional `(height, width)` untuk resize akhir. Jika `None`,
            ukuran gambar asli (mis. 320x240) dipertahankan.
    """
    ops: list[Callable] = [
        transforms.RandomHorizontalFlip(p=0.5),
        transforms.RandomAffine(
            degrees=10,
            translate=(0.08, 0.08),
            scale=(0.90, 1.08),
            interpolation=InterpolationMode.BILINEAR,
            fill=(110, 110, 110),
        ),
        transforms.ColorJitter(
            brightness=0.25,
            contrast=0.25,
            saturation=0.20,
            hue=0.03,
        ),
        RandomGammaAndWarmth(gamma_range=(0.75, 1.45), warm_prob=0.25),
        RandomSensorNoiseAndBlur(noise_prob=0.40, blur_prob=0.25),
    ]
    if target_size is not None:
        ops.append(transforms.Resize(target_size, interpolation=InterpolationMode.BILINEAR))
    return transforms.Compose(ops)


def build_train_transform(
    image_size: int = 96,
    augment: bool = True,
) -> transforms.Compose:
    """Transformasi PyTorch untuk split training (resize lebih dulu agar CPU cepat)."""
    ops: list[Callable] = [
        transforms.Resize((image_size, image_size), interpolation=InterpolationMode.BILINEAR),
    ]
    if augment:
        ops.append(build_pil_augment_pipeline(target_size=None))
    ops.extend(
        [
            transforms.ToTensor(),
            transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225]),
        ]
    )
    return transforms.Compose(ops)


def build_eval_transform(image_size: int = 96) -> transforms.Compose:
    """Transformasi PyTorch deterministik untuk validation/testing tanpa augmentasi."""
    return transforms.Compose(
        [
            transforms.Resize((image_size, image_size), interpolation=InterpolationMode.BILINEAR),
            transforms.ToTensor(),
            transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225]),
        ]
    )


def augment_pil_image(
    img: Image.Image,
    pipeline: transforms.Compose | None = None,
) -> Image.Image:
    """Terapkan satu kali augmentasi acak pada gambar PIL RGB."""
    rgb = img.convert("RGB")
    aug = pipeline if pipeline is not None else build_pil_augment_pipeline()
    return aug(rgb)


def seed_all(seed: int) -> None:
    """Atur seed acak Python & NumPy agar hasil augmentasi dapat direproduksi."""
    random.seed(seed)
    np.random.seed(seed)


def generate_preview_grid(
    csv_path: Path = DEFAULT_CSV_PATH,
    img_dir: Path = DEFAULT_IMG_DIR,
    out_path: Path = ROOT_DIR / "data" / "aug_preview.png",
    variants_per_class: int = 4,
    tile_size: tuple[int, int] = (192, 144),
    seed: int = 42,
) -> Path:
    """Buat grid visual membandingkan gambar asli vs variasi augmentasi per kelas."""
    seed_all(seed)
    with csv_path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    # Ambil 1 sampel awal per kelas agar seluruh 4 kelas terwakili
    samples: dict[str, dict[str, str]] = {}
    for row in rows:
        lbl = row["label"]
        if lbl not in samples:
            samples[lbl] = row

    ordered_labels = [lb for lb in ("Netral", "Tolong", "Toilet", "Sakit") if lb in samples]
    if not ordered_labels:
        raise ValueError("Tidak ada data sampel yang ditemukan di CSV.")

    pipeline = build_pil_augment_pipeline(target_size=None)
    cols = 1 + variants_per_class
    pad = 8
    header_h = 26
    tw, th = tile_size
    canvas_w = pad + cols * (tw + pad)
    canvas_h = pad + len(ordered_labels) * (th + header_h + pad)
    canvas = Image.new("RGB", (canvas_w, canvas_h), color=(24, 28, 36))
    draw = ImageDraw.Draw(canvas)

    for r_idx, lbl in enumerate(ordered_labels):
        row = samples[lbl]
        src = Image.open(img_dir / row["image_id"]).convert("RGB")
        y0 = pad + r_idx * (th + header_h + pad)

        for c_idx in range(cols):
            x0 = pad + c_idx * (tw + pad)
            if c_idx == 0:
                tile = src.resize((tw, th), Image.Resampling.BILINEAR)
                title = f"{lbl} | ASLI ({row['image_id']})"
            else:
                aug_img = augment_pil_image(src, pipeline)
                tile = aug_img.resize((tw, th), Image.Resampling.BILINEAR)
                title = f"{lbl} | Aug #{c_idx}"
            draw.text((x0 + 2, y0 + 4), title, fill=(235, 240, 248))
            canvas.paste(tile, (x0, y0 + header_h))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, quality=92)
    return out_path


def main() -> int:
    parser = argparse.ArgumentParser(description="SignCare Data Augmentation & Preview Tool")
    parser.add_argument("--preview", action="store_true", help="Generate grid preview asli vs augmentasi")
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV_PATH, help="Path dataset_metadata.csv")
    parser.add_argument("--img-dir", type=Path, default=DEFAULT_IMG_DIR, help="Folder foto asli")
    parser.add_argument("--out", type=Path, default=ROOT_DIR / "data" / "aug_preview.png", help="Output preview PNG")
    parser.add_argument("--variants", type=int, default=4, help="Jumlah variasi augmentasi per kelas di preview")
    parser.add_argument("--seed", type=int, default=42, help="Random seed")
    args = parser.parse_args()

    if args.preview:
        saved = generate_preview_grid(
            csv_path=args.csv,
            img_dir=args.img_dir,
            out_path=args.out,
            variants_per_class=args.variants,
            seed=args.seed,
        )
        print(f"Preview augmentasi tersimpan ke: {saved}")
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
