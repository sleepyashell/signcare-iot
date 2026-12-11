"""Alat anotasi bounding box lokal cepat untuk Edge Impulse FOMO (SignCare).

Membaca `dataset/dataset_metadata.csv`, melewati kelas `Netral` secara otomatis
(karena di FOMO `Netral` menjadi background negatif tanpa kotak), dan menyimpan
koordinat kotak tangan ke `dataset/annotations_fomo.json`.

Shortcut keyboard:
  - Drag mouse kiri : Gambar kotak tangan
  - Space / Enter / D / Panah Kanan : Simpan & lanjut
  - A / Panah Kiri  : Kembali ke foto sebelumnya
  - R               : Pakai ulang kotak dari foto sebelumnya (hemat waktu burst)
  - C / Delete      : Hapus kotak di foto ini
  - Esc / Q         : Simpan & keluar

Jalankan:
    python data/annotate_fomo.py
"""

from __future__ import annotations

import argparse
import csv
import json
import tkinter as tk
from pathlib import Path
from tkinter import messagebox
from typing import Any

from PIL import Image, ImageTk

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CSV_PATH = ROOT_DIR / "dataset" / "dataset_metadata.csv"
DEFAULT_IMG_DIR = ROOT_DIR / "dataset" / "images"
DEFAULT_ANN_PATH = ROOT_DIR / "dataset" / "annotations_fomo.json"

ACTIVE_CLASSES = ("Tolong", "Toilet", "Sakit")
CLASS_COLORS = {
    "Tolong": "#ef4444",
    "Toilet": "#38bdf8",
    "Sakit": "#f59e0b",
}
DISPLAY_SCALE = 2  # 320x240 -> 640x480 di layar agar mudah menggambar kotak


def load_annotations(ann_path: Path) -> dict[str, list[dict[str, Any]]]:
    if not ann_path.exists():
        return {}
    data = json.loads(ann_path.read_text(encoding="utf-8"))
    return dict(data.get("boxes", {}))


def save_annotations(ann_path: Path, boxes: dict[str, list[dict[str, Any]]]) -> None:
    ann_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": 1,
        "image_width": 320,
        "image_height": 240,
        "boxes": boxes,
    }
    ann_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def load_active_rows(csv_path: Path) -> list[dict[str, str]]:
    with csv_path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    return [r for r in rows if r["label"] in ACTIVE_CLASSES]


class FomoAnnotatorApp:
    """GUI Tkinter ringan untuk menggambar bounding box tangan di 240 foto aktif."""

    def __init__(
        self,
        root: tk.Tk,
        rows: list[dict[str, str]],
        img_dir: Path,
        ann_path: Path,
    ) -> None:
        self.root = root
        self.rows = rows
        self.img_dir = img_dir
        self.ann_path = ann_path
        self.boxes = load_annotations(ann_path)

        # Mulai dari foto pertama yang belum punya kotak
        self.index = 0
        for i, r in enumerate(self.rows):
            if not self.boxes.get(r["image_id"]):
                self.index = i
                break

        self.last_box: dict[str, Any] | None = None
        self.drag_start: tuple[int, int] | None = None
        self.rect_id: int | None = None
        self.photo_ref: ImageTk.PhotoImage | None = None

        self.root.title("SignCare FOMO Hand Annotator (320x240 @ 2x)")
        self.root.configure(bg="#0f172a")

        self.header_var = tk.StringVar()
        self.status_var = tk.StringVar()

        tk.Label(
            root,
            textvariable=self.header_var,
            font=("Segoe UI", 12, "bold"),
            fg="#f8fafc",
            bg="#0f172a",
            pady=8,
        ).pack(fill="x")

        self.canvas = tk.Canvas(
            root,
            width=320 * DISPLAY_SCALE,
            height=240 * DISPLAY_SCALE,
            bg="#020617",
            highlightthickness=2,
            highlightbackground="#334155",
            cursor="crosshair",
        )
        self.canvas.pack(padx=12, pady=4)

        tk.Label(
            root,
            textvariable=self.status_var,
            font=("Consolas", 10),
            fg="#cbd5e1",
            bg="#0f172a",
            pady=6,
        ).pack(fill="x")

        help_txt = (
            "Drag Mouse: Gambar Kotak  |  Space/Enter/D: Lanjut  |  "
            "A: Sebelumnya  |  R: Pakai Kotak Sebelumnya  |  C: Hapus  |  Q: Keluar"
        )
        tk.Label(
            root,
            text=help_txt,
            font=("Segoe UI", 9),
            fg="#94a3b8",
            bg="#0f172a",
            pady=6,
        ).pack(fill="x")

        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)

        for key in ("<space>", "<Return>", "<Right>", "d", "D"):
            self.root.bind(key, lambda _e: self._next())
        for key in ("<Left>", "a", "A"):
            self.root.bind(key, lambda _e: self._prev())
        for key in ("r", "R"):
            self.root.bind(key, lambda _e: self._reuse_last())
        for key in ("c", "C", "<Delete>"):
            self.root.bind(key, lambda _e: self._clear_current())
        for key in ("q", "Q", "<Escape>"):
            self.root.bind(key, lambda _e: self._quit())

        self._render_current()

    def _current_row(self) -> dict[str, str]:
        return self.rows[self.index]

    def _render_current(self) -> None:
        row = self._current_row()
        img_id = row["image_id"]
        label = row["label"]
        person = row["person_id"]
        done_count = sum(1 for r in self.rows if self.boxes.get(r["image_id"]))

        self.header_var.set(
            f"[{self.index + 1}/{len(self.rows)}]  {img_id}  |  Subjek: {person}  |  "
            f"Kelas: {label}  |  Teranotasi: {done_count}/{len(self.rows)}"
        )

        img_path = self.img_dir / img_id
        with Image.open(img_path) as im:
            disp = im.convert("RGB").resize(
                (320 * DISPLAY_SCALE, 240 * DISPLAY_SCALE),
                Image.Resampling.NEAREST,
            )
        self.photo_ref = ImageTk.PhotoImage(disp)
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, anchor="nw", image=self.photo_ref)
        self.rect_id = None

        existing = self.boxes.get(img_id, [])
        if existing:
            b = existing[0]
            self._draw_box(b["x"], b["y"], b["width"], b["height"], label)
            self._update_box_status(b)
        else:
            self.status_var.set("Belum ada kotak. Drag mouse mengelilingi pose tangan (atau tekan R untuk salin kotak sebelumnya).")

    def _draw_box(self, x: int, y: int, w: int, h: int, label: str) -> None:
        if self.rect_id is not None:
            self.canvas.delete(self.rect_id)
        color = CLASS_COLORS.get(label, "#22c55e")
        self.rect_id = self.canvas.create_rectangle(
            x * DISPLAY_SCALE,
            y * DISPLAY_SCALE,
            (x + w) * DISPLAY_SCALE,
            (y + h) * DISPLAY_SCALE,
            outline=color,
            width=3,
        )

    def _update_box_status(self, box: dict[str, Any]) -> None:
        w, h = box["width"], box["height"]
        area_ratio = (w * h) / (320.0 * 240.0)
        warn = ""
        if w < 35 or h < 35:
            warn = "  [PERINGATAN: Kotak terlalu kecil untuk FOMO 96x96!]"
        elif area_ratio > 0.60:
            warn = "  [PERINGATAN: Kotak >60% frame, persempit ke area tangan!]"
        self.status_var.set(
            f"Kotak: x={box['x']}, y={box['y']}, w={w}, h={h} ({area_ratio:.0%} frame){warn}"
        )

    def _on_press(self, event: tk.Event) -> None:
        cx = max(0, min(320 * DISPLAY_SCALE, event.x))
        cy = max(0, min(240 * DISPLAY_SCALE, event.y))
        self.drag_start = (cx, cy)
        if self.rect_id is not None:
            self.canvas.delete(self.rect_id)
        color = CLASS_COLORS.get(self._current_row()["label"], "#22c55e")
        self.rect_id = self.canvas.create_rectangle(cx, cy, cx, cy, outline=color, width=3)

    def _on_drag(self, event: tk.Event) -> None:
        if self.drag_start is None or self.rect_id is None:
            return
        cx = max(0, min(320 * DISPLAY_SCALE, event.x))
        cy = max(0, min(240 * DISPLAY_SCALE, event.y))
        self.canvas.coords(self.rect_id, self.drag_start[0], self.drag_start[1], cx, cy)

    def _on_release(self, event: tk.Event) -> None:
        if self.drag_start is None:
            return
        cx = max(0, min(320 * DISPLAY_SCALE, event.x))
        cy = max(0, min(240 * DISPLAY_SCALE, event.y))
        x1 = int(round(min(self.drag_start[0], cx) / DISPLAY_SCALE))
        y1 = int(round(min(self.drag_start[1], cy) / DISPLAY_SCALE))
        x2 = int(round(max(self.drag_start[0], cx) / DISPLAY_SCALE))
        y2 = int(round(max(self.drag_start[1], cy) / DISPLAY_SCALE))
        self.drag_start = None

        w = max(1, x2 - x1)
        h = max(1, y2 - y1)
        if w < 12 or h < 12:
            self._clear_current()
            return

        row = self._current_row()
        box = {"label": row["label"], "x": x1, "y": y1, "width": w, "height": h}
        self.boxes[row["image_id"]] = [box]
        self.last_box = dict(box)
        save_annotations(self.ann_path, self.boxes)
        self._draw_box(x1, y1, w, h, row["label"])
        self._update_box_status(box)

    def _reuse_last(self) -> None:
        if self.last_box is None:
            return
        row = self._current_row()
        box = {
            "label": row["label"],
            "x": self.last_box["x"],
            "y": self.last_box["y"],
            "width": self.last_box["width"],
            "height": self.last_box["height"],
        }
        self.boxes[row["image_id"]] = [box]
        save_annotations(self.ann_path, self.boxes)
        self._draw_box(box["x"], box["y"], box["width"], box["height"], row["label"])
        self._update_box_status(box)

    def _clear_current(self) -> None:
        row = self._current_row()
        self.boxes.pop(row["image_id"], None)
        save_annotations(self.ann_path, self.boxes)
        if self.rect_id is not None:
            self.canvas.delete(self.rect_id)
            self.rect_id = None
        self.status_var.set("Kotak dihapus.")

    def _next(self) -> None:
        if self.index < len(self.rows) - 1:
            self.index += 1
            self._render_current()
        else:
            done_count = sum(1 for r in self.rows if self.boxes.get(r["image_id"]))
            messagebox.showinfo(
                "Selesai",
                f"Mencapai foto terakhir!\nTeranotasi: {done_count}/{len(self.rows)} foto aktif.\n"
                f"Tersimpan di: {self.ann_path}",
            )

    def _prev(self) -> None:
        if self.index > 0:
            self.index -= 1
            self._render_current()

    def _quit(self) -> None:
        save_annotations(self.ann_path, self.boxes)
        self.root.destroy()


def main() -> int:
    parser = argparse.ArgumentParser(description="SignCare FOMO Bounding-Box Annotator")
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV_PATH)
    parser.add_argument("--img-dir", type=Path, default=DEFAULT_IMG_DIR)
    parser.add_argument("--out", type=Path, default=DEFAULT_ANN_PATH)
    args = parser.parse_args()

    rows = load_active_rows(args.csv)
    if not rows:
        print("Tidak ada foto kelas aktif (Tolong/Toilet/Sakit) di CSV.")
        return 1

    root = tk.Tk()
    FomoAnnotatorApp(root, rows, args.img_dir, args.out)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
